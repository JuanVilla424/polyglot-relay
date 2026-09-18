from app import storage


def _use_tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "ENABLED_MODULES_PATH", tmp_path / "enabled_modules.json")
    monkeypatch.setattr(storage, "GUILD_LOG_CHANNEL_PATH", tmp_path / "guild_log_channel.json")
    monkeypatch.setattr(
        storage, "ANNOUNCEMENTS_CHANNEL_PATH", tmp_path / "announcements_channel.json"
    )
    monkeypatch.setattr(storage, "VERIFICATION_CONFIG_PATH", tmp_path / "verification_config.json")
    monkeypatch.setattr(storage, "HONEYPOT_CONFIG_PATH", tmp_path / "honeypot_config.json")


def test_read_json_missing_file_returns_empty_dict(tmp_path):
    """No store file on disk yet -> reads return {} instead of raising."""
    assert storage.read_json(tmp_path / "missing.json") == {}


def test_write_json_then_read_json_round_trips(tmp_path):
    """A written store reads back exactly what was written."""
    path = tmp_path / "store.json"

    storage.write_json(path, {"a": 1, "b": "two"})

    assert storage.read_json(path) == {"a": 1, "b": "two"}


def test_clear_key_removes_only_that_key(tmp_path):
    """Clearing one key leaves the rest of the store untouched."""
    path = tmp_path / "store.json"
    storage.write_json(path, {"keep": 1, "drop": 2})

    storage.clear_key(path, "drop")

    assert storage.read_json(path) == {"keep": 1}


def test_clear_key_is_a_noop_when_absent(tmp_path):
    """Clearing a key that was never set doesn't raise."""
    path = tmp_path / "store.json"

    storage.clear_key(path, "missing")  # must not raise

    assert storage.read_json(path) == {}


def test_guild_scoped_entries_isolates_by_guild(tmp_path):
    """Only entries whose key is prefixed with this guild's id are returned."""
    path = tmp_path / "store.json"
    storage.write_json(
        path,
        {
            storage.make_key(1, 100): "es",
            storage.make_key(1, 200): "en",
            storage.make_key(2, 300): "fr",
        },
    )

    assert storage.guild_scoped_entries(path, 1) == {100: "es", 200: "en"}
    assert storage.guild_scoped_entries(path, 2) == {300: "fr"}


def test_is_module_enabled_defaults_translation_on_and_others_off(tmp_path, monkeypatch):
    """No explicit config anywhere -> translation is on, everything else is off."""
    _use_tmp_store(tmp_path, monkeypatch)

    assert storage.is_module_enabled(1, "translation") is True
    assert storage.is_module_enabled(1, "events") is False


def test_set_module_enabled_overrides_the_default(tmp_path, monkeypatch):
    """An explicit override wins over the built-in default, in both directions."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_module_enabled(1, "events", True)
    storage.set_module_enabled(1, "translation", False)

    assert storage.is_module_enabled(1, "events") is True
    assert storage.is_module_enabled(1, "translation") is False


def test_module_enabled_state_isolates_by_guild(tmp_path, monkeypatch):
    """Enabling a module in one guild doesn't affect another guild's default."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_module_enabled(1, "events", True)

    assert storage.is_module_enabled(1, "events") is True
    assert storage.is_module_enabled(2, "events") is False


# --- per-guild log/announcements/verification/honeypot config -------------------------
# The multi-tenant fix: these used to be single global values from .env, now one
# per guild, same isolation guarantee as module state above.


def test_guild_log_channel_is_none_until_set(tmp_path, monkeypatch):
    """A guild that never configured a log channel has none, not an error."""
    _use_tmp_store(tmp_path, monkeypatch)

    assert storage.get_guild_log_channel(1) is None


def test_guild_log_channel_round_trips_and_isolates_by_guild(tmp_path, monkeypatch):
    """A saved log channel reads back exactly, and never leaks to another guild."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_guild_log_channel(1, 555)

    assert storage.get_guild_log_channel(1) == 555
    assert storage.get_guild_log_channel(2) is None


def test_announcements_channel_round_trips_and_isolates_by_guild(tmp_path, monkeypatch):
    """A saved announcements channel reads back exactly, and never leaks to another guild."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_announcements_channel(1, 777)

    assert storage.get_announcements_channel(1) == 777
    assert storage.get_announcements_channel(2) is None


def test_verification_config_is_none_until_set(tmp_path, monkeypatch):
    """A guild with no saved verification setup gets None, not a partial dict."""
    _use_tmp_store(tmp_path, monkeypatch)

    assert storage.get_verification_config(1) is None


def test_verification_config_round_trips_with_optional_guest_role(tmp_path, monkeypatch):
    """Every field, including the optional guest role, reads back exactly."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_verification_config(
        1,
        channel_id=10,
        verified_role_id=100,
        member_role_id=200,
        approver_role_ids=[500, 501],
        guest_role_id=300,
    )

    assert storage.get_verification_config(1) == {
        "channel_id": 10,
        "verified_role_id": 100,
        "member_role_id": 200,
        "guest_role_id": 300,
        "approver_role_ids": [500, 501],
    }


def test_verification_config_defaults_guest_role_to_none(tmp_path, monkeypatch):
    """guest_role_id is optional -- omitting it stores None, not a crash."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_verification_config(
        1, channel_id=10, verified_role_id=100, member_role_id=200, approver_role_ids=[500]
    )

    assert storage.get_verification_config(1)["guest_role_id"] is None


def test_verification_config_isolates_by_guild(tmp_path, monkeypatch):
    """One guild's verification setup never leaks into another's."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_verification_config(
        1, channel_id=10, verified_role_id=100, member_role_id=200, approver_role_ids=[500]
    )

    assert storage.get_verification_config(2) is None


def test_honeypot_config_is_none_until_set(tmp_path, monkeypatch):
    """A guild with no saved honeypot setup gets None."""
    _use_tmp_store(tmp_path, monkeypatch)

    assert storage.get_honeypot_config(1) is None


def test_honeypot_config_round_trips_and_isolates_by_guild(tmp_path, monkeypatch):
    """A saved honeypot setup reads back exactly, and never leaks to another guild."""
    _use_tmp_store(tmp_path, monkeypatch)

    storage.set_honeypot_config(1, channel_id=999, subject_role_id=555)

    assert storage.get_honeypot_config(1) == {"channel_id": 999, "subject_role_id": 555}
    assert storage.get_honeypot_config(2) is None
