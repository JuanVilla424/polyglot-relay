"""Per-guild settings screen: everything /polyglot-modules and the translation
admin commands already do, as web forms instead of slash commands. Every
write reuses the exact same storage functions the bot's own commands call,
and reports to this guild's own log channel the same way, so dashboard
changes show up identically to changes made in Discord.
"""

import time
from datetime import datetime, timezone

import discord
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import discord_utils, storage
from app.logger import logger
from app.modules import MODULES
from app.modules.activity import storage as activity_storage
from app.modules.events import storage as events_storage
from app.modules.translation import storage as translation_storage
from app.web import auth
from app.web.templating import templates
from core.lang_codes import ISO_TO_NAME

router = APIRouter()

INACTIVE_DAYS_SHOWN = 7
ACTIVITY_ROWS_LIMIT = 25

# One-liners sourced straight from the README's own Features section / the
# bot's /help text -- not new marketing copy, just surfaced next to the switch.
MODULE_DESCRIPTIONS = {
    "translation": "Flag-reaction delivery by default; on by every server unless disabled.",
    "events": "Alliance event planning with RSVP flags and automatic reminders.",
    "verification": "Approve a posted photo to grant the verified + member roles.",
    "polls": "Native Discord polls from a simple ; separated options syntax.",
    "activity": "On-demand and weekly view of who's gone quiet.",
}


async def _authorized_guild(
    request: Request, guild_id: int
) -> tuple[dict, discord.Guild] | HTMLResponse:
    """Re-verify (fresh, not from the login-time session) that this user can
    still manage this guild, and that the bot is actually in it. Permissions
    can change after login, so the session's own guild list is not trusted
    for anything beyond "who is this person"."""
    session = auth.read_session(request)
    if session is None:
        return RedirectResponse("/auth/login")
    guilds = await auth.fetch_manageable_guilds(session["access_token"])
    match = next((g for g in guilds if int(g["id"]) == guild_id and auth.can_manage(g)), None)
    if match is None:
        return HTMLResponse("You don't have Manage Server on this server.", status_code=403)
    guild = request.app.state.discord_client.get_guild(guild_id)
    if guild is None:
        return HTMLResponse("The bot isn't in this server (anymore).", status_code=404)
    return session, guild


async def _log(request: Request, guild_id: int, session: dict, message: str) -> None:
    await discord_utils.report_to_guild_log(
        request.app.state.discord_client,
        guild_id,
        f"🌐 {session['username']} (dashboard) {message}",
    )


def _build_context(guild: discord.Guild) -> dict:
    modules = [
        {
            "name": name,
            "enabled": storage.is_module_enabled(guild.id, name),
            "description": MODULE_DESCRIPTIONS.get(name, ""),
        }
        for name in MODULES
    ]

    role_languages = translation_storage.guild_role_languages(guild.id)
    role_rows = [
        {
            "role": role,
            "language_code": code,
            "language_name": ISO_TO_NAME.get(code, code),
        }
        for role_id, code in role_languages.items()
        if (role := guild.get_role(role_id)) is not None
    ]

    excluded_ids = {
        channel.id
        for channel in guild.text_channels
        if translation_storage.is_channel_excluded(guild.id, channel.id)
    }

    now = int(time.time())
    upcoming_events = sorted(
        (
            {
                **event,
                "when": datetime.fromtimestamp(event["timestamp"], tz=timezone.utc).strftime(
                    "%Y-%m-%d %H:%M UTC"
                ),
            }
            for event in events_storage.all_events().values()
            if event["guild_id"] == guild.id and event["timestamp"] > now
        ),
        key=lambda event: event["timestamp"],
    )

    last_active = activity_storage.get_last_active(guild.id)
    activity_rows = []
    for member in guild.members:
        if member.bot:
            continue
        last_seen = last_active.get(member.id)
        days_inactive = None if last_seen is None else (now - last_seen) // 86400
        activity_rows.append((days_inactive, member))
    activity_rows.sort(key=lambda pair: (pair[0] is not None, -(pair[0] or 0)))
    activity_rows = activity_rows[:ACTIVITY_ROWS_LIMIT]

    verify_config = storage.get_verification_config(guild.id)
    honeypot_config = storage.get_honeypot_config(guild.id)
    log_channel_id = storage.get_guild_log_channel(guild.id)
    announcements_channel_id = storage.get_announcements_channel(guild.id)

    return {
        "guild": guild,
        "modules": modules,
        "languages": sorted(ISO_TO_NAME.items(), key=lambda pair: pair[1]),
        "server_language": translation_storage.get_server_language(guild.id),
        "delivery_mode": translation_storage.get_delivery_mode(guild.id) or "reactions",
        "role_rows": role_rows,
        "roles": [r for r in guild.roles if not r.is_default() and not r.managed],
        "text_channels": guild.text_channels,
        "excluded_ids": excluded_ids,
        "verification": {
            "configured": verify_config is not None,
            "channel_id": verify_config["channel_id"] if verify_config else None,
            "verified_role_id": verify_config["verified_role_id"] if verify_config else None,
            "member_role_id": verify_config["member_role_id"] if verify_config else None,
            "guest_role_id": verify_config.get("guest_role_id") if verify_config else None,
            "approver_role_ids": (
                set(verify_config["approver_role_ids"]) if verify_config else set()
            ),
        },
        "honeypot": {
            "configured": honeypot_config is not None,
            "channel_id": honeypot_config["channel_id"] if honeypot_config else None,
            "subject_role_id": honeypot_config.get("subject_role_id") if honeypot_config else None,
        },
        "log_channel_id": log_channel_id,
        "announcements_channel_id": announcements_channel_id,
        "upcoming_events": upcoming_events,
        "activity_rows": activity_rows,
        "inactive_days_shown": INACTIVE_DAYS_SHOWN,
    }


@router.get("/guilds/{guild_id}", response_class=HTMLResponse)
async def guild_settings(request: Request, guild_id: int):
    """Render the whole settings page for one server."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    context = _build_context(guild)
    context.update({"request": request, "user": session})
    return templates.TemplateResponse("guild_settings.html", context)


@router.post("/guilds/{guild_id}/modules/{module_name}")
async def toggle_module(
    request: Request, guild_id: int, module_name: str, enabled: bool = Form(...)
):
    """Enable or disable one module for this server -- the web twin of /polyglot-modules."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if module_name not in MODULES:
        return HTMLResponse("Unknown module.", status_code=404)
    storage.set_module_enabled(guild.id, module_name, enabled)
    await _log(
        request,
        guild_id,
        session,
        f"{'enabled' if enabled else 'disabled'} the `{module_name}` module",
    )
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/translation/server-language")
async def set_server_language(request: Request, guild_id: int, language_code: str = Form("")):
    """Set (or, with an empty code, clear) the server's fallback translation language."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if language_code and language_code not in ISO_TO_NAME:
        return HTMLResponse("Unsupported language code.", status_code=400)
    if language_code:
        translation_storage.set_server_language(guild.id, language_code)
    else:
        translation_storage.clear_server_language(guild.id)
    await _log(
        request,
        guild_id,
        session,
        f"set the server fallback language to `{language_code or '(default)'}`",
    )
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/translation/delivery-mode")
async def set_delivery_mode(request: Request, guild_id: int, mode: str = Form(...)):
    """Choose how translations are delivered in this server (reply/thread/dm/reactions)."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if mode not in {"reply", "thread", "dm", "reactions"}:
        return HTMLResponse("Unknown delivery mode.", status_code=400)
    translation_storage.set_delivery_mode(guild.id, mode)
    await _log(request, guild_id, session, f"set the translation delivery mode to `{mode}`")
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/translation/role-language")
async def set_role_language(
    request: Request, guild_id: int, role_id: int = Form(...), language_code: str = Form("")
):
    """Map a role to a default language, or clear the mapping with an empty code."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if guild.get_role(role_id) is None:
        return HTMLResponse("Unknown role.", status_code=404)
    if language_code:
        if language_code not in ISO_TO_NAME:
            return HTMLResponse("Unsupported language code.", status_code=400)
        translation_storage.set_role_language(guild.id, role_id, language_code)
        verb = f"set role <@&{role_id}> to `{language_code}`"
    else:
        translation_storage.clear_role_language(guild.id, role_id)
        verb = f"cleared role <@&{role_id}>'s language"
    await _log(request, guild_id, session, verb)
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/translation/channel-exclusion")
async def set_channel_exclusion(
    request: Request, guild_id: int, channel_id: int = Form(...), excluded: bool = Form(...)
):
    """Opt a channel out of (or back into) automatic translation."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if guild.get_channel(channel_id) is None:
        return HTMLResponse("Unknown channel.", status_code=404)
    translation_storage.set_channel_excluded(guild.id, channel_id, excluded)
    await _log(
        request,
        guild_id,
        session,
        f"{'excluded' if excluded else 're-included'} <#{channel_id}> from translation",
    )
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/logging")
async def set_logging_channel(request: Request, guild_id: int, channel_id: int = Form(...)):
    """Pick the channel this server's admin-action log posts to."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if guild.get_channel(channel_id) is None:
        return HTMLResponse("Unknown channel.", status_code=404)
    storage.set_guild_log_channel(guild.id, channel_id)
    # Not routed through _log/report_to_guild_log: it would try to post to
    # the OLD log channel one last time instead of the new one.
    logger.info(
        "[guild %s] %s set the admin log channel to #%s", guild.id, session["username"], channel_id
    )
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/announcements")
async def set_announcements(request: Request, guild_id: int, channel_id: int = Form(...)):
    """Pick the channel game-event announcements and their reminders post to."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if guild.get_channel(channel_id) is None:
        return HTMLResponse("Unknown channel.", status_code=404)
    storage.set_announcements_channel(guild.id, channel_id)
    await _log(request, guild_id, session, f"set the announcements channel to <#{channel_id}>")
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/verification")
async def set_verification(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    request: Request,
    guild_id: int,
    channel_id: int = Form(...),
    verified_role_id: int = Form(...),
    member_role_id: int = Form(...),
    guest_role_id: str = Form(""),
    approver_role_ids: list[int] = Form(...),
):
    """Save the verification setup (channel, roles granted, optional guest role, approvers)."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    ids_to_check = [channel_id, verified_role_id, member_role_id, *approver_role_ids]
    if guild.get_channel(channel_id) is None or any(
        guild.get_role(r) is None for r in ids_to_check[1:]
    ):
        return HTMLResponse("Unknown channel or role.", status_code=400)
    storage.set_verification_config(
        guild.id,
        channel_id=channel_id,
        verified_role_id=verified_role_id,
        member_role_id=member_role_id,
        approver_role_ids=approver_role_ids,
        guest_role_id=int(guest_role_id) if guest_role_id else None,
    )
    await _log(request, guild_id, session, "updated the verification setup")
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)


@router.post("/guilds/{guild_id}/honeypot")
async def set_honeypot(
    request: Request, guild_id: int, channel_id: int = Form(...), subject_role_id: str = Form("")
):
    """Save the honeypot setup (trap channel and optional quarantine role)."""
    result = await _authorized_guild(request, guild_id)
    if isinstance(result, (RedirectResponse, HTMLResponse)):
        return result
    session, guild = result
    if guild.get_channel(channel_id) is None:
        return HTMLResponse("Unknown channel.", status_code=404)
    storage.set_honeypot_config(
        guild.id,
        channel_id=channel_id,
        subject_role_id=int(subject_role_id) if subject_role_id else None,
    )
    await _log(request, guild_id, session, "updated the honeypot setup")
    return RedirectResponse(f"/guilds/{guild_id}", status_code=303)
