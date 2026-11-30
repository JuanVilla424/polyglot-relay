import discord

from app import storage
from app.discord_utils import report_to_guild_log
from app.logger import logger

APPROVAL_EMOJI = "✅"


def is_configured(guild_id: int) -> bool:
    """Whether this guild has a verification setup saved (app/storage.py)."""
    return storage.get_verification_config(guild_id) is not None


def is_approver(member: discord.Member, guild_id: int) -> bool:
    """Whether this member holds one of the roles allowed to approve a verification photo."""
    config = storage.get_verification_config(guild_id)
    if config is None:
        return False
    return any(role.id in config["approver_role_ids"] for role in member.roles)


def has_image_attachment(message: discord.Message) -> bool:
    """Whether this message has at least one image attached."""
    return any(
        (attachment.content_type or "").startswith("image/") for attachment in message.attachments
    )


async def approve_and_assign_roles(
    client: discord.Client, message: discord.Message, approver: discord.Member
) -> None:
    """Grant the verified + member roles to whoever posted this photo, and
    record who approved it.

    The visual check (is this screenshot legit) stays with the approver --
    this only automates the two role assignments and the confirmation
    reaction that used to be done by hand.
    """
    guild = message.guild
    author = guild.get_member(message.author.id) or await guild.fetch_member(message.author.id)
    config = storage.get_verification_config(guild.id)

    verified_role = guild.get_role(config["verified_role_id"])
    member_role = guild.get_role(config["member_role_id"])
    if verified_role is None or member_role is None:
        logger.warning("verification roles not found in guild %s", guild.id)
        await report_to_guild_log(
            client,
            guild.id,
            "⚠️ Verification roles aren't configured correctly (missing from the server).",
        )
        return

    author_role_ids = {role.id for role in author.roles}
    if (
        config["verified_role_id"] not in author_role_ids
        or config["member_role_id"] not in author_role_ids
    ):
        try:
            await author.add_roles(verified_role, member_role, reason=f"Verified by {approver}")
        except discord.Forbidden:
            logger.warning(
                "missing permission or role hierarchy to add verification roles to %s", author.id
            )
            await report_to_guild_log(
                client,
                guild.id,
                "⚠️ Could not assign verification roles -- check the bot's Manage Roles "
                "permission and that its role is above Verified/Member in the hierarchy.",
            )
            return

    guest_role_id = config.get("guest_role_id")
    if guest_role_id is not None:
        guest_role = guild.get_role(guest_role_id)
        if guest_role is None:
            logger.warning("configured guest_role_id not found in guild %s", guild.id)
        elif guest_role_id in author_role_ids:
            try:
                await author.remove_roles(guest_role, reason=f"Verified by {approver}")
            except discord.Forbidden:
                logger.warning(
                    "missing permission or role hierarchy to remove Guest from %s", author.id
                )
                await report_to_guild_log(
                    client,
                    guild.id,
                    "⚠️ Could not remove the Guest role -- check the bot's Manage Roles "
                    "permission and role hierarchy.",
                )

    try:
        await message.add_reaction(APPROVAL_EMOJI)
    except discord.HTTPException:
        logger.warning(
            "could not add the confirmation reaction on verification message %s", message.id
        )

    await report_to_guild_log(client, guild.id, f"✅ {approver.mention} verified {author.mention}")
    logger.info("verified %s (approved by %s)", author.id, approver.id)
