import json
from pathlib import Path

from app.config import (
    ANNOUNCEMENTS_CHANNEL_PATH,
    DATA_DIR,
    ENABLED_MODULES_PATH,
    GUILD_LOG_CHANNEL_PATH,
    HONEYPOT_CONFIG_PATH,
    VERIFICATION_CONFIG_PATH,
)

# Modules a guild gets without ever running /polyglot-modules. New modules
# (e.g. events) start opted-out until an admin explicitly enables them --
# this keeps a fresh module rollout from silently changing behavior on
# servers that never asked for it.
DEFAULT_ENABLED_MODULES = {"translation"}


def make_key(guild_id: int, entity_id: int) -> str:
    """Build the guild-scoped storage key shared by every per-entity JSON store."""
    return f"{guild_id}:{entity_id}"


def read_json(path: Path) -> dict:
    """Load a JSON store, returning an empty dict if it hasn't been created yet."""
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: dict) -> None:
    """Persist a JSON store, creating the data directory if needed."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def clear_key(path: Path, key: str) -> None:
    """Remove one key from a JSON store, if present; a no-op otherwise."""
    data = read_json(path)
    if key in data:
        del data[key]
        write_json(path, data)


def guild_scoped_entries(path: Path, guild_id: int) -> dict[int, str]:
    """Return {entity_id: value} for every entry under this guild in a store."""
    prefix = f"{guild_id}:"
    return {
        int(key[len(prefix) :]): value
        for key, value in read_json(path).items()
        if key.startswith(prefix)
    }


def is_module_enabled(guild_id: int, module_name: str) -> bool:
    """Whether a module is active for this guild: explicit setting, else the built-in default."""
    key = f"{guild_id}:{module_name}"
    overrides = read_json(ENABLED_MODULES_PATH)
    if key in overrides:
        return overrides[key]
    return module_name in DEFAULT_ENABLED_MODULES


def set_module_enabled(guild_id: int, module_name: str, enabled: bool) -> None:
    """Persist an explicit enable/disable override for a module in this guild."""
    data = read_json(ENABLED_MODULES_PATH)
    data[f"{guild_id}:{module_name}"] = enabled
    write_json(ENABLED_MODULES_PATH, data)


# ---------------------------------------------------------------------------
# Per-guild admin-action log, event announcements, verification, and honeypot
# config. Each used to be a single global value read once from .env -- see
# app/main.py's migration for how an existing deployment's env values get
# seeded into these on first connect, guild by guild, without touching .env.
# ---------------------------------------------------------------------------


def get_guild_log_channel(guild_id: int) -> int | None:
    """Where this guild's admin-action audit log posts, if configured."""
    return read_json(GUILD_LOG_CHANNEL_PATH).get(str(guild_id))


def set_guild_log_channel(guild_id: int, channel_id: int) -> None:
    """Persist this guild's admin-action log channel."""
    data = read_json(GUILD_LOG_CHANNEL_PATH)
    data[str(guild_id)] = channel_id
    write_json(GUILD_LOG_CHANNEL_PATH, data)


def get_announcements_channel(guild_id: int) -> int | None:
    """Where this guild's game-event announcements post, if configured."""
    return read_json(ANNOUNCEMENTS_CHANNEL_PATH).get(str(guild_id))


def set_announcements_channel(guild_id: int, channel_id: int) -> None:
    """Persist this guild's announcements channel."""
    data = read_json(ANNOUNCEMENTS_CHANNEL_PATH)
    data[str(guild_id)] = channel_id
    write_json(ANNOUNCEMENTS_CHANNEL_PATH, data)


def get_verification_config(guild_id: int) -> dict | None:
    """This guild's verification setup, if fully configured -- channel_id,
    verified_role_id, member_role_id, guest_role_id (optional), approver_role_ids."""
    return read_json(VERIFICATION_CONFIG_PATH).get(str(guild_id))


def set_verification_config(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    guild_id: int,
    channel_id: int,
    verified_role_id: int,
    member_role_id: int,
    approver_role_ids: list[int],
    guest_role_id: int | None = None,
) -> None:
    """Persist this guild's verification setup as one unit -- the five fields
    only make sense together, unlike the other single-value settings above."""
    data = read_json(VERIFICATION_CONFIG_PATH)
    data[str(guild_id)] = {
        "channel_id": channel_id,
        "verified_role_id": verified_role_id,
        "member_role_id": member_role_id,
        "guest_role_id": guest_role_id,
        "approver_role_ids": approver_role_ids,
    }
    write_json(VERIFICATION_CONFIG_PATH, data)


def get_honeypot_config(guild_id: int) -> dict | None:
    """This guild's honeypot setup, if configured -- channel_id, subject_role_id."""
    return read_json(HONEYPOT_CONFIG_PATH).get(str(guild_id))


def set_honeypot_config(guild_id: int, channel_id: int, subject_role_id: int | None) -> None:
    """Persist this guild's honeypot trap channel + quarantine role."""
    data = read_json(HONEYPOT_CONFIG_PATH)
    data[str(guild_id)] = {"channel_id": channel_id, "subject_role_id": subject_role_id}
    write_json(HONEYPOT_CONFIG_PATH, data)
