import os
import sys
from pathlib import Path

from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(env_path)

DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")
if not DISCORD_BOT_TOKEN:
    print("ERROR: DISCORD_BOT_TOKEN not set (define it in .env or the environment)")
    sys.exit(1)

# LOG_CHANNEL_ID stays a single global value used ONLY by app/announce_deploy.py
# for deploy notices -- that's a bot-operator concern, not a per-guild one.
# Every other setting below it is now per-guild (app/storage.py), seeded from
# these env values once on first connect (app/main.py's migration) and never
# read live again afterward -- kept here only so that seeding has something
# to read for an existing deployment. A brand new guild starts unconfigured.
_log_channel_id = os.getenv("LOG_CHANNEL_ID")
LOG_CHANNEL_ID = int(_log_channel_id) if _log_channel_id else None

_announcements_channel_id = os.getenv("ANNOUNCEMENTS_CHANNEL_ID")
ANNOUNCEMENTS_CHANNEL_ID = int(_announcements_channel_id) if _announcements_channel_id else None

_verify_channel_id = os.getenv("VERIFY_CHANNEL_ID")
VERIFY_CHANNEL_ID = int(_verify_channel_id) if _verify_channel_id else None

_verified_role_id = os.getenv("VERIFIED_ROLE_ID")
VERIFIED_ROLE_ID = int(_verified_role_id) if _verified_role_id else None

_member_role_id = os.getenv("MEMBER_ROLE_ID")
MEMBER_ROLE_ID = int(_member_role_id) if _member_role_id else None

_guest_role_id = os.getenv("GUEST_ROLE_ID")
GUEST_ROLE_ID = int(_guest_role_id) if _guest_role_id else None

_subject_role_id = os.getenv("SUBJECT_ROLE_ID")
SUBJECT_ROLE_ID = int(_subject_role_id) if _subject_role_id else None

_honeypot_channel_id = os.getenv("HONEYPOT_CHANNEL_ID")
HONEYPOT_CHANNEL_ID = int(_honeypot_channel_id) if _honeypot_channel_id else None

# Admin dashboard (app/web) -- optional. Left unset, the web server still
# starts (so the healthcheck and translation keep working) but every
# dashboard route answers "not configured" instead of crashing the bot.
# No DISCORD_CLIENT_ID here on purpose -- it's identical to the bot's own
# user id for a bot-type application, so it's read live from the connected
# client (`client.application_id`) instead of duplicated in .env.
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET") or None
DASHBOARD_SESSION_SECRET = os.getenv("DASHBOARD_SESSION_SECRET") or None
# Public origin the dashboard is served from, e.g. https://polyglotbot.cc --
# needed to build the OAuth2 redirect_uri Discord redirects back to.
DASHBOARD_BASE_URL = (os.getenv("DASHBOARD_BASE_URL") or "").rstrip("/") or None
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT", "8080"))

_verify_approver_role_ids = os.getenv("VERIFY_APPROVER_ROLE_IDS", "")
VERIFY_APPROVER_ROLE_IDS = [
    int(role_id.strip()) for role_id in _verify_approver_role_ids.split(",") if role_id.strip()
]

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
USER_LANGUAGES_PATH = DATA_DIR / "user_languages.json"
ROLE_LANGUAGES_PATH = DATA_DIR / "role_languages.json"
SERVER_LANGUAGE_PATH = DATA_DIR / "server_language.json"
DELIVERY_MODE_PATH = DATA_DIR / "delivery_mode.json"
EXCLUDED_CHANNELS_PATH = DATA_DIR / "excluded_channels.json"
DELIVERED_LANGUAGES_PATH = DATA_DIR / "delivered_languages.json"
ENABLED_MODULES_PATH = DATA_DIR / "enabled_modules.json"
EVENTS_PATH = DATA_DIR / "events.json"
GAME_EVENT_ANNOUNCEMENTS_PATH = DATA_DIR / "game_event_announcements.json"
CANCELLED_EVENTS_PATH = DATA_DIR / "cancelled_events.json"
REALM_BUFF_PATH = DATA_DIR / "realm_buff.json"
ACTIVITY_PATH = DATA_DIR / "activity.json"
ACTIVITY_DIGEST_PATH = DATA_DIR / "activity_digest.json"
GUILD_LOG_CHANNEL_PATH = DATA_DIR / "guild_log_channel.json"
ANNOUNCEMENTS_CHANNEL_PATH = DATA_DIR / "announcements_channel.json"
VERIFICATION_CONFIG_PATH = DATA_DIR / "verification_config.json"
HONEYPOT_CONFIG_PATH = DATA_DIR / "honeypot_config.json"
