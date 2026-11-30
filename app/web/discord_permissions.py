"""The bot invite permission bitfield, spelled out bit-by-bit instead of as a
bare integer so each flag traces back to Discord's own documented name --
matches exactly what the README already tells a human to select by hand in
the OAuth2 URL Generator, just assembled by the dashboard's "Add to Server"
button instead.
"""

ADD_REACTIONS = 1 << 6
SEND_MESSAGES = 1 << 11
ATTACH_FILES = 1 << 15
READ_MESSAGE_HISTORY = 1 << 16
MANAGE_EVENTS = 1 << 33
CREATE_PUBLIC_THREADS = 1 << 35
SEND_MESSAGES_IN_THREADS = 1 << 38
USE_APPLICATION_COMMANDS = 1 << 31

# Everything the README documents across its base setup plus every optional
# module (thread delivery mode, the events module's native Scheduled Event +
# image attachment) -- a self-service "Add to Server" click has no follow-up
# step to reopen the invite URL later like the manual README flow does.
INVITE_PERMISSIONS = (
    ADD_REACTIONS
    | SEND_MESSAGES
    | ATTACH_FILES
    | READ_MESSAGE_HISTORY
    | MANAGE_EVENTS
    | CREATE_PUBLIC_THREADS
    | SEND_MESSAGES_IN_THREADS
    | USE_APPLICATION_COMMANDS
)

INVITE_SCOPES = "bot applications.commands"


def build_invite_url(client_id: str) -> str:
    """The public "Add to Server" link the dashboard offers for the Discord bot."""
    return (
        "https://discord.com/oauth2/authorize"
        f"?client_id={client_id}"
        f"&scope={INVITE_SCOPES.replace(' ', '%20')}"
        f"&permissions={INVITE_PERMISSIONS}"
    )
