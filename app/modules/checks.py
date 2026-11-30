from discord import app_commands

from app import storage


def is_subject(member, guild_id: int) -> bool:
    """True when member carries this guild's quarantine role, if it has one
    configured (app/storage.py::get_honeypot_config).

    None-safe on both sides: no honeypot config for this guild, a missing
    member (uncached, DM), or a user object without roles never quarantines
    anyone.
    """
    if member is None:
        return False
    honeypot_config = storage.get_honeypot_config(guild_id)
    subject_role_id = honeypot_config.get("subject_role_id") if honeypot_config else None
    if subject_role_id is None:
        return False
    return any(role.id == subject_role_id for role in getattr(member, "roles", []))


class ModuleDisabledError(app_commands.CheckFailure):
    """Raised when a command's module isn't enabled for the guild it was run in."""

    def __init__(self, module_name: str):
        self.module_name = module_name
        super().__init__(f"The `{module_name}` module isn't enabled in this server.")


def module_enabled_predicate(module_name: str):
    """The bare async predicate, exposed separately so it's testable without
    going through discord.py's opaque `app_commands.check(...)` decorator.
    """

    async def predicate(interaction) -> bool:
        if interaction.guild_id is None:
            return True  # let the command's own guild-only check report that instead
        if not storage.is_module_enabled(interaction.guild_id, module_name):
            raise ModuleDisabledError(module_name)
        return True

    return predicate


def require_enabled(module_name: str):
    """Command check: reject with ModuleDisabledError unless the module is active here."""
    return app_commands.check(module_enabled_predicate(module_name))
