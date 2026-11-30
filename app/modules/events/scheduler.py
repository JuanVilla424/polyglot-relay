from datetime import datetime, timedelta, timezone

import discord
from discord.ext import tasks

from app.discord_utils import resolve_text_channel
from app.logger import logger
from app.modules.events import storage
from app.modules.events.logic import (
    EVERYONE_REMINDER_OFFSET_MINUTES,
    REALM_BUFF_GRACE_SECONDS,
    REALM_BUFF_REMINDED_DATES_KEPT_DAYS,
    REMINDER_OFFSETS_MINUTES,
    build_realm_buff_reminder_text,
    build_reminder_text,
    realm_buff_slot,
    send_to_announcements_channel,
)


async def _send_reminder(channel: discord.abc.Messageable, event: dict, offset: int) -> None:
    """Post one reminder, mentioning only the members who RSVP'd going --
    except the single EVERYONE_REMINDER_OFFSET_MINUTES mark, which pings
    @everyone instead (no individual mentions on top: the ping covers them).
    """
    if offset == EVERYONE_REMINDER_OFFSET_MINUTES:
        text = f"@everyone ⏰ **{event['title']}** starts <t:{event['timestamp']}:R>!"
        allowed_mentions = discord.AllowedMentions(everyone=True)
    else:
        going = [user_id for user_id, status in event["rsvps"].items() if status == "going"]
        mentions = " ".join(f"<@{user_id}>" for user_id in going)
        if offset == 0:
            text = f"🔥 **{event['title']}** is starting now! {mentions}".strip()
        else:
            text = f"⏰ **{event['title']}** starts <t:{event['timestamp']}:R> {mentions}".strip()
        allowed_mentions = None
    try:
        if allowed_mentions is not None:
            await channel.send(text, allowed_mentions=allowed_mentions)
        else:
            await channel.send(text)
        logger.info("sent the %s-minute reminder for event %r", offset, event["title"])
    except discord.HTTPException:
        logger.warning("could not send a reminder for event %s", event["title"])


async def _process_event_reminders(
    client: discord.Client, message_id: int, event: dict, now: int
) -> None:
    """Send every reminder offset that's now due for this event, and mark it sent."""
    already_sent = set(event.get("reminders_sent", []))
    due_offsets = [
        offset
        for offset in REMINDER_OFFSETS_MINUTES
        if offset not in already_sent and now >= event["timestamp"] - offset * 60
    ]
    if not due_offsets:
        return

    channel = await resolve_text_channel(client, event["channel_id"])
    for offset in due_offsets:
        if channel is not None:
            await _send_reminder(channel, event, offset)
        event.setdefault("reminders_sent", []).append(offset)
    storage.save_event(message_id, event)


async def _process_announcement_reminder(
    client: discord.Client, message_id: int, announcement: dict, now: int
) -> None:
    """Post the single reminder for one game-event announcement, if it's now due."""
    if announcement.get("reminded"):
        return
    reminder_at = announcement["timestamp"] - announcement["reminder_minutes_before"] * 60
    if now < reminder_at:
        return

    await send_to_announcements_channel(
        client,
        announcement["guild_id"],
        build_reminder_text(announcement["title"], announcement["timestamp"]),
    )
    announcement["reminded"] = True
    storage.save_announcement(message_id, announcement)


async def _process_realm_buff_reminder(
    client: discord.Client, guild_id: int, config: dict, now: int
) -> None:
    """Post this guild's daily realm-buff reminder once its slot arrives, once.

    Checks yesterday's slot too, so a slot late in the UTC day whose grace
    window crosses midnight is still caught. A slot missed by more than the
    grace window (bot down) is skipped, not posted late. Like event
    reminders, an unresolvable channel still marks the day as done rather
    than retrying every minute.
    """
    today = datetime.fromtimestamp(now, tz=timezone.utc).date()
    reminded = config.get("reminded_dates", [])
    for day in (today - timedelta(days=1), today):
        slot = realm_buff_slot(day, config["time_utc"])
        if not slot <= now < slot + REALM_BUFF_GRACE_SECONDS or day.isoformat() in reminded:
            continue

        guild = client.get_guild(guild_id)
        channel = await resolve_text_channel(client, config["channel_id"])
        if guild is None or channel is None:
            logger.warning(
                "realm buff reminder for guild %s skipped: guild or channel unavailable", guild_id
            )
        else:
            text = build_realm_buff_reminder_text(config, guild, day)
            try:
                await channel.send(
                    text,
                    allowed_mentions=discord.AllowedMentions(
                        users=True, roles=False, everyone=False
                    ),
                )
                logger.info("sent the realm buff reminder for %s in guild %s", day, guild_id)
            except discord.HTTPException:
                logger.warning("could not send the realm buff reminder for guild %s", guild_id)

        oldest_kept = (today - timedelta(days=REALM_BUFF_REMINDED_DATES_KEPT_DAYS)).isoformat()
        config["reminded_dates"] = [d for d in reminded if d >= oldest_kept] + [day.isoformat()]
        storage.save_realm_buff(guild_id, config)


@tasks.loop(minutes=1)
async def reminder_loop(client: discord.Client) -> None:
    """Check every tracked event, game-event announcement and realm-buff
    setup for what's now due."""
    now = int(discord.utils.utcnow().timestamp())
    for message_id_str, event in list(storage.all_events().items()):
        await _process_event_reminders(client, int(message_id_str), event, now)
    for message_id_str, announcement in list(storage.all_announcements().items()):
        await _process_announcement_reminder(client, int(message_id_str), announcement, now)
    for guild_id_str, config in list(storage.all_realm_buffs().items()):
        await _process_realm_buff_reminder(client, int(guild_id_str), config, now)
