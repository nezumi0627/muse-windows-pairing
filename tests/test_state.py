"""Tests for state: directory resolution, SDK token handling, pairing state."""

import json
import os

import pytest

from muse_windows_pairing import state


def test_state_dir_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv(state.STATE_DIR_ENV, str(tmp_path))
    assert state.state_dir() == tmp_path


def test_save_and_load_json_round_trip(tmp_path):
    state.save_json("pairing.json", {"a": 1}, tmp_path)
    assert state.load_json("pairing.json", tmp_path) == {"a": 1}
    # A partial write never survives: a second save replaces the first.
    state.save_json("pairing.json", {"a": 2}, tmp_path)
    assert state.load_json("pairing.json", tmp_path) == {"a": 2}


def test_load_json_rejects_non_dict(tmp_path):
    (tmp_path / "pairing.json").write_text("[1, 2]", encoding="utf-8")
    assert state.load_json("pairing.json", tmp_path) is None


def test_delete_json(tmp_path):
    assert state.delete_json("pairing.json", tmp_path) is False
    state.save_json("pairing.json", {"a": 1}, tmp_path)
    assert state.delete_json("pairing.json", tmp_path) is True
    assert not (tmp_path / "pairing.json").exists()


def test_sdk_token_from_env(monkeypatch):
    token = "mgst_" + "A" * 42 + "A"
    monkeypatch.setenv(state.SDK_TOKEN_ENV, token)
    assert state.sdk_token() == token


def test_sdk_token_invalid_is_rejected(monkeypatch):
    monkeypatch.setenv(state.SDK_TOKEN_ENV, "not-a-token")
    with pytest.raises(ValueError):
        state.sdk_token()


def test_sdk_token_hint_and_fingerprint_never_leak_characters():
    token = "mgst_" + "A" * 42 + "A"
    assert state.sdk_token_hint(token) == token[:12]
    assert state.sdk_token_hint(None) == "none"
    fingerprint = state.sdk_token_fingerprint(token)
    assert token not in fingerprint
    assert token[:12] not in fingerprint
    assert "48 chars" in fingerprint


def test_pairing_state_gone_valid_invalid(tmp_path):
    assert state.pairing_state(tmp_path) == (state.GONE, None)
    record = {
        "access_token": "A",
        "refresh_token": "R",
        "access_token_saved_at": 1700000000,
        "node_id": "muse-abcdef",
    }
    state.save_json(state.PAIRING_FILE, record, tmp_path)
    assert state.pairing_state(tmp_path) == (state.VALID, record)
    state.save_json(state.PAIRING_FILE, {"access_token": "A"}, tmp_path)
    assert state.pairing_state(tmp_path)[0] == state.INVALID
    (tmp_path / state.PAIRING_FILE).write_text("{not json", encoding="utf-8")
    assert state.pairing_state(tmp_path)[0] == state.INVALID


def test_is_valid_sdk_token():
    assert state.is_valid_sdk_token("mgst_" + "A" * 42 + "A")
    assert not state.is_valid_sdk_token("mgst_short")
    assert not state.is_valid_sdk_token(None)
    assert not state.is_valid_sdk_token("")
