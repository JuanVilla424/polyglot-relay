import re
from datetime import date as calendar_date
from datetime import datetime, timedelta, timezone

import discord

from app import storage as core_storage
from app.discord_utils import report_to_guild_log, resolve_text_channel
from app.logger import logger
from app.modules.events import storage

RSVP_EMOJIS = {"✅": "going", "❓": "maybe", "❌": "not_going"}
RSVP_LABELS = {"going": "✅ Going", "maybe": "❓ Maybe", "not_going": "❌ Not going"}

# Reminders fire this many minutes before the event (0 = at the event itself).
REMINDER_OFFSETS_MINUTES = [60, 30, 15, 10, 0]

# The ONE offset that pings @everyone -- every other reminder mentions only the
# members who RSVP'd going.
EVERYONE_REMINDER_OFFSET_MINUTES = 15

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")

EVENT_COLOR = 0x5865F2

# Native Discord Scheduled Events (the server's own "Events" tab) require an
# entity_type; these events aren't tied to a voice/stage channel, so
# "external" is the right fit, and that entity type requires a location
# string plus an end_time -- there's no in-game channel to point at.
EVENT_LOCATION = "In-game"
DEFAULT_EVENT_DURATION_MINUTES = 60
DEFAULT_ANNOUNCEMENT_REMINDER_MINUTES = 30

# Re-creating a title cancelled within this window announces as "was rescheduled"
# instead of a brand-new event. 48h covers cancelling today and re-scheduling
# tomorrow, without a genuinely new event months later matching a stale title.
RESCHEDULE_WINDOW_SECONDS = 48 * 3600

# Daily realm buff: one buff per day at a fixed UTC time, cycling in this
# order. An "anchor" pins one date to one buff, and every other day derives
# from the closest earlier anchor -- so a sync (one day runs a different buff,
# e.g. to match a Strongest Lord phase) is just one more anchor, and the cycle
# carries on in order from THAT buff afterward instead of restarting.
REALM_BUFF_CYCLE = ("research", "gather", "build", "train")
REALM_BUFF_LABELS = {
    "research": "Research 🔬",
    "gather": "Gather 🌾",
    "build": "Build 🏗️",
    "train": "Train ⚔️",
}
# A reminder more than this late (the bot was down through the slot) is
# skipped rather than posted hours after the fact as if it were on time.
REALM_BUFF_GRACE_SECONDS = 3600
# reminded_dates only needs to cover the grace window; keep a few days so the
# store never grows a line per day forever.
REALM_BUFF_REMINDED_DATES_KEPT_DAYS = 3


def parse_event_timestamp(date: str, time: str, utc_offset: str) -> int:
    """Parse date/time/utc_offset into a unix timestamp.

    Raises ValueError with a user-facing message on any invalid input,
    including a date/time that's already in the past.
    """
    if not _DATE_RE.match(date):
        raise ValueError(f"`{date}` isn't a valid date (expected YYYY-MM-DD).")
    if not _TIME_RE.match(time):
        raise ValueError(f"`{time}` isn't a valid time (expected HH:MM, 24h).")
    try:
        offset_hours = float(utc_offset)
    except ValueError as exc:
        raise ValueError(f"`{utc_offset}` isn't a valid UTC offset (e.g. -5, 0, +2).") from exc
    if not -12 <= offset_hours <= 14:
        raise ValueError(f"`{utc_offset}` is out of range for a UTC offset (-12 to +14).")

    try:
        naive = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise ValueError(f"`{date} {time}` isn't a valid date/time.") from exc

    aware = naive.replace(tzinfo=timezone(timedelta(hours=offset_hours)))
    event_timestamp = int(aware.timestamp())

    if event_timestamp <= int(datetime.now(timezone.utc).timestamp()):
        raise ValueError("That date/time is already in the past.")

    return event_timestamp


def pending_reminder_offsets(created_at: int, event_timestamp: int) -> list[int]:
    """Offsets still in the future as of `created_at` -- the rest get pre-marked as sent
    so creating an event with less than an hour's notice doesn't spam past reminders.
    """
    return [
        offset for offset in REMINDER_OFFSETS_MINUTES if event_timestamp - offset * 60 > created_at
    ]


def make_event_embed(event: dict, include_image: bool = True) -> discord.Embed:
    """Build the event embed: title, description, time, image, and RSVP counts.

    include_image=False skips the image field on re-renders (RSVP updates):
    the original upload stays visible as the message's own attachment, and
    setting the same image on the embed too made Discord display it twice.
    """
    embed = discord.Embed(
        title=event["title"], description=event.get("description") or None, color=EVENT_COLOR
    )
    timestamp = event["timestamp"]
    embed.add_field(name="When", value=f"<t:{timestamp}:F> (<t:{timestamp}:R>)", inline=False)
    for status, label in RSVP_LABELS.items():
        user_ids = [user_id for user_id, s in event["rsvps"].items() if s == status]
        mentions = " ".join(f"<@{user_id}>" for user_id in user_ids) or "—"
        embed.add_field(name=f"{label} ({len(user_ids)})", value=mentions, inline=True)
    if include_image and event.get("image_url"):
        embed.set_image(url=event["image_url"])
    return embed


async def create_scheduled_event(
    guild: discord.Guild, event: dict, image_bytes: bytes | None
) -> discord.ScheduledEvent | None:
    """Best-effort: also create a native Discord Scheduled Event so this shows
    up in the server's own Events tab, not just as a channel message.

    Needs the bot's Manage Events permission -- if missing, this quietly
    skips instead of blocking the rest of event creation (the embed/RSVP
    flow this bot already has works independently of this).
    """
    start_time = datetime.fromtimestamp(event["timestamp"], tz=timezone.utc)
    duration_minutes = event.get("duration_minutes", DEFAULT_EVENT_DURATION_MINUTES)
    end_time = start_time + timedelta(minutes=duration_minutes)
    kwargs = {
        "name": event["title"],
        "description": event.get("description") or None,
        "start_time": start_time,
        "end_time": end_time,
        "entity_type": discord.EntityType.external,
        "location": EVENT_LOCATION,
        # Discord's API rejects the request without this -- guild_only is the
        # only value it currently accepts, but it's still mandatory to send.
        "privacy_level": discord.PrivacyLevel.guild_only,
    }
    # discord.py tries to base64-encode `image` unconditionally, even when
    # it's None, and crashes -- only pass it at all when there's a real image.
    if image_bytes is not None:
        kwargs["image"] = image_bytes
    try:
        return await guild.create_scheduled_event(**kwargs)
    except discord.Forbidden:
        logger.warning("missing Manage Events permission, skipping the native Discord event")
        return None


async def cancel_scheduled_event(guild: discord.Guild, discord_event_id: int) -> None:
    """Best-effort: cancel the native Discord event tied to this event, if any."""
    try:
        scheduled_event = await guild.fetch_scheduled_event(discord_event_id)
        await scheduled_event.cancel()
    except discord.HTTPException:
        logger.warning("could not cancel the native Discord event %s", discord_event_id)


async def cancel_event_and_notify(
    client: discord.Client, message: discord.Message, actor_id: int
) -> str:
    """Stop tracking an event, notify its origin channel, and announce it if configured.

    Shared by the "Cancel Event" context-menu command and the on-message
    button so both stay in sync instead of duplicating this logic.
    """
    event = storage.get_event(message.id)
    if event is None:
        return "That message isn't a tracked event."

    storage.delete_event(message.id)
    storage.record_cancellation(
        event["guild_id"],
        event["title"],
        int(datetime.now(timezone.utc).timestamp()),
        RESCHEDULE_WINDOW_SECONDS,
    )
    if event.get("discord_event_id"):
        await cancel_scheduled_event(message.guild, event["discord_event_id"])
    try:
        await message.reply("🚫 This event was cancelled.", mention_author=False)
    except discord.HTTPException:
        logger.warning("could not post the cancellation notice for event %s", message.id)

    await _announce_cancellation(client, event)
    await report_to_guild_log(
        client, event["guild_id"], f"🚫 <@{actor_id}> cancelled the event **{event['title']}**"
    )

    logger.info("event %s cancelled by %s", message.id, actor_id)
    return "Event cancelled."


async def _announce_cancellation(client: discord.Client, event: dict) -> None:
    """Best-effort informational post in the announcements channel, if one is
    configured -- no @everyone: only reminders are urgent enough to ping everyone."""
    await send_to_announcements_channel(
        client, event["guild_id"], f"🚫 **{event['title']}** was cancelled."
    )


async def send_to_announcements_channel(
    client: discord.Client, guild_id: int, text: str
) -> discord.Message | None:
    """Best-effort post to this guild's announcements channel, if configured.
    Returns the sent message (so callers can key storage off its id), or None
    if nothing was sent.
    """
    channel_id = core_storage.get_announcements_channel(guild_id)
    if channel_id is None:
        return None
    channel = await resolve_text_channel(client, channel_id)
    if channel is None:
        return None
    try:
        return await channel.send(text, allowed_mentions=discord.AllowedMentions(everyone=True))
    except discord.HTTPException:
        logger.warning("could not post to the announcements channel")
        return None


def build_announcement_text(title: str, timestamp: int) -> str:
    """The initial, immediate announcement text for a real-world game event.

    Informational, not urgent -- no @everyone here. Only the reminder
    (build_reminder_text), sent right before the event starts, pings everyone.
    """
    return f"📅 **{title}** — <t:{timestamp}:F> (<t:{timestamp}:R>)"


def build_reminder_text(title: str, timestamp: int) -> str:
    """The single reminder text posted reminder_minutes_before an announced event."""
    return f"@everyone ⏰ **{title}** starts <t:{timestamp}:R>!"


def build_reschedule_text(title: str, timestamp: int) -> str:
    """The announcement for an event re-created right after being cancelled --
    same informational tone as build_announcement_text, no @everyone."""
    return f"🔁 **{title}** was rescheduled — <t:{timestamp}:F> (<t:{timestamp}:R>)"


def realm_buff_slot(day: calendar_date, time_utc: str) -> int:
    """Unix timestamp of this day's buff slot; `time_utc` is "HH:MM" (24h, UTC)."""
    hour, minute = (int(part) for part in time_utc.split(":"))
    return int(
        datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc).timestamp()
    )


def realm_buff_anchor_for_date(anchors: list[dict], day: calendar_date) -> dict:
    """The anchor that governs this day: the latest one dated on or before it,
    or the earliest anchor of all for a day before any anchor exists.
    Anchor dates are ISO "YYYY-MM-DD" strings, which sort chronologically as-is."""
    ordered = sorted(anchors, key=lambda anchor: anchor["date"])
    governing = [anchor for anchor in ordered if anchor["date"] <= day.isoformat()]
    return governing[-1] if governing else ordered[0]


def realm_buff_for_date(anchors: list[dict], day: calendar_date) -> str:
    """Which buff runs on this day: step through the cycle from the governing
    anchor, one step per day (Python's modulo keeps days before the anchor in
    range too)."""
    anchor = realm_buff_anchor_for_date(anchors, day)
    offset_days = (day - calendar_date.fromisoformat(anchor["date"])).days
    index = (REALM_BUFF_CYCLE.index(anchor["buff"]) + offset_days) % len(REALM_BUFF_CYCLE)
    return REALM_BUFF_CYCLE[index]


def realm_buff_sync_for_date(anchors: list[dict], day: calendar_date) -> dict | None:
    """The sync anchor dated exactly this day, if any. The earliest anchor is
    the baseline the cycle was seeded from, never a sync."""
    ordered = sorted(anchors, key=lambda anchor: anchor["date"])
    for anchor in ordered[1:]:
        if anchor["date"] == day.isoformat():
            return anchor
    return None


def build_realm_buff_reminder_text(config: dict, guild: discord.Guild, day: calendar_date) -> str:
    """The single daily reminder, posted at the slot itself, naming who has to
    launch the buff.

    Mentions the MEMBERS holding each configured title role, not the roles:
    the title roles aren't mentionable and the bot has no mention-everyone
    permission in the buff channel, so a role mention there would ping nobody.
    Reading membership live also means a title handed to someone else needs
    no config change. Plain text, no embed, so flag reactions can translate it.
    """
    time_utc = config["time_utc"]
    anchors = config["anchors"]
    next_day = day + timedelta(days=1)
    today_label = REALM_BUFF_LABELS[realm_buff_for_date(anchors, day)]
    next_label = REALM_BUFF_LABELS[realm_buff_for_date(anchors, next_day)]

    sync = realm_buff_sync_for_date(anchors, day)
    synced = ""
    if sync is not None:
        synced = " 🔁 synced"
        if sync.get("reason"):
            synced += f" — {sync['reason']}"

    holders = []
    for role_id in config["ping_role_ids"]:
        role = guild.get_role(role_id)
        if role is None or not role.members:
            logger.warning("realm buff role %s in guild %s has nobody to ping", role_id, guild.id)
            continue
        mentions = " ".join(f"<@{member.id}>" for member in role.members)
        holders.append(f"{role.name} {mentions}")

    launch_line = f"{' · '.join(holders)} — launch it now." if holders else "Launch it now."
    return "\n".join(
        [
            f"👑 Realm buff time — <t:{realm_buff_slot(day, time_utc)}:t> · "
            f"today's buff: **{today_label}**{synced}",
            launch_line,
            f"Next: **{next_label}** <t:{realm_buff_slot(next_day, time_utc)}:R>",
        ]
    )
