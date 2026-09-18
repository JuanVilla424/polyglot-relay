"""Tests for the honeypot channel gate: posting there quarantines the author."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from app import honeypot, storage

GUILD_ID = 1


def _use_tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "HONEYPOT_CONFIG_PATH", tmp_path / "honeypot_config.json")
    monkeypatch.setattr(storage, "VERIFICATION_CONFIG_PATH", tmp_path / "verification_config.json")
    monkeypatch.setattr(storage, "GUILD_LOG_CHANNEL_PATH", tmp_path / "guild_log_channel.json")


def _make_message(channel_id=777, author_id=100, guild_id=GUILD_ID):
    message = MagicMock()
    message.channel.id = channel_id
    message.author.id = author_id
    message.author.add_roles = AsyncMock()
    message.author.remove_roles = AsyncMock()
    message.author.roles = []
    message.delete = AsyncMock()
    message.guild.id = guild_id
    message.guild.get_role = MagicMock(side_effect=lambda role_id: MagicMock(id=role_id))
    return message


def test_noop_when_unconfigured(tmp_path, monkeypatch):
    """No honeypot config for this guild -> the gate never claims anything."""
    _use_tmp_store(tmp_path, monkeypatch)
    message = _make_message()

    claimed = asyncio.run(honeypot.handle_honeypot_message(MagicMock(), message))

    assert claimed is False
    message.delete.assert_not_awaited()


def test_noop_outside_the_honeypot_channel(tmp_path, monkeypatch):
    """A message in any other channel passes through untouched."""
    _use_tmp_store(tmp_path, monkeypatch)
    storage.set_honeypot_config(GUILD_ID, channel_id=777, subject_role_id=555)
    message = _make_message(channel_id=123)

    claimed = asyncio.run(honeypot.handle_honeypot_message(MagicMock(), message))

    assert claimed is False
    message.delete.assert_not_awaited()


def test_trigger_deletes_quarantines_and_alerts(tmp_path, monkeypatch):
    """The full trap: delete the message, apply subject, strip Member/Verified, alert."""
    _use_tmp_store(tmp_path, monkeypatch)
    storage.set_honeypot_config(GUILD_ID, channel_id=777, subject_role_id=555)
    storage.set_verification_config(
        GUILD_ID,
        channel_id=888,
        verified_role_id=602,
        member_role_id=601,
        approver_role_ids=[700],
    )
    report = AsyncMock()
    monkeypatch.setattr(honeypot, "report_to_guild_log", report)
    message = _make_message(channel_id=777, author_id=100)
    member_role = MagicMock(id=601)
    message.author.roles = [member_role]

    claimed = asyncio.run(honeypot.handle_honeypot_message(MagicMock(), message))

    assert claimed is True
    message.delete.assert_awaited_once()
    message.author.add_roles.assert_awaited_once()
    added = message.author.add_roles.await_args.args[0]
    assert added.id == 555
    message.author.remove_roles.assert_awaited_once()
    assert [r.id for r in message.author.remove_roles.await_args.args] == [601]
    report.assert_awaited_once()
    assert "<@100>" in report.await_args.args[2]


def test_failed_delete_still_quarantines(tmp_path, monkeypatch):
    """A delete failure (e.g. race with another mod bot) must not skip the quarantine."""
    _use_tmp_store(tmp_path, monkeypatch)
    storage.set_honeypot_config(GUILD_ID, channel_id=777, subject_role_id=555)
    report = AsyncMock()
    monkeypatch.setattr(honeypot, "report_to_guild_log", report)
    message = _make_message(channel_id=777)
    message.delete = AsyncMock(side_effect=honeypot.discord.HTTPException(MagicMock(), "gone"))

    claimed = asyncio.run(honeypot.handle_honeypot_message(MagicMock(), message))

    assert claimed is True
    message.author.add_roles.assert_awaited_once()
    report.assert_awaited_once()
