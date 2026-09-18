import discord

from app import storage
from app.config import LOG_CHANNEL_ID
from app.logger import logger


async def resolve_text_channel(
    client: discord.Client, channel_id: int
) -> discord.TextChannel | discord.Thread | None:
    """Look up a channel by ID, falling back to a fetch if it isn't cached."""
    channel = client.get_channel(channel_id)
    if channel is None:
        try:
            channel = await client.fetch_channel(channel_id)
        except discord.HTTPException:
            return None
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return None
    return channel


async def report_to_log_channel(client: discord.Client, message: str) -> None:
    """Post a bot-operator-level notice (currently: deploy announcements only,
    see app/announce_deploy.py) to the single global LOG_CHANNEL_ID.

    Not for per-guild admin actions -- those go through report_to_guild_log
    below instead, so one guild's audit trail never lands in another's channel.
    """
    logger.info(message)
    if LOG_CHANNEL_ID is None:
        return
    try:
        channel = client.get_channel(LOG_CHANNEL_ID) or await client.fetch_channel(LOG_CHANNEL_ID)
        await channel.send(message)
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        logger.warning("could not post to log channel %s", LOG_CHANNEL_ID)


async def report_to_guild_log(client: discord.Client, guild_id: int, message: str) -> None:
    """Log an admin action to THIS guild's own audit channel, if it has one
    configured. Shared by every module's admin commands so each guild's log
    channel reflects every config change made in that guild -- and only that
    guild's, unlike the single shared channel this bot used to have.
    """
    logger.info("[guild %s] %s", guild_id, message)
    channel_id = storage.get_guild_log_channel(guild_id)
    if channel_id is None:
        return
    try:
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        await channel.send(message)
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        logger.warning("could not post to guild %s's log channel %s", guild_id, channel_id)
