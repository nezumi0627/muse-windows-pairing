"""Tests for the Realtek firmware helper and the CLI's friendlier errors."""

from __future__ import annotations

import types
import urllib.error
from pathlib import Path

import pytest

from muse_windows_pairing import cli, firmware


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._data


def _urlopen_with(data: bytes):
    def fake_urlopen(request, timeout=None):
        return _FakeResponse(data)

    return fake_urlopen


# -- firmware module -------------------------------------------------------


def test_firmware_url():
    assert firmware.firmware_url("rtl8761bu_fw.bin") == (
        "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/"
        "linux-firmware.git/plain/rtl_bt/rtl8761bu_fw.bin"
    )


def test_known_dongles_include_ub500():
    assert firmware.KNOWN_DONGLES["2357:0604"] == "rtl8761bu_fw.bin"


def test_download_firmware_writes_file(monkeypatch, tmp_path):
    blob = b"\x00" * 4096
    monkeypatch.setattr(
        "urllib.request.urlopen", _urlopen_with(blob)
    )
    path = firmware.download_firmware("rtl8761bu_fw.bin", tmp_path)
    assert path == tmp_path / "rtl8761bu_fw.bin"
    assert path.read_bytes() == blob


def test_download_firmware_rejects_html(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "urllib.request.urlopen", _urlopen_with(b"<html>not found</html>" + b"x" * 2048)
    )
    with pytest.raises(RuntimeError, match="looks wrong"):
        firmware.download_firmware("rtl8761bu_fw.bin", tmp_path)


def test_download_firmware_rejects_tiny(monkeypatch, tmp_path):
    monkeypatch.setattr("urllib.request.urlopen", _urlopen_with(b"tiny"))
    with pytest.raises(RuntimeError, match="looks wrong"):
        firmware.download_firmware("rtl8761bu_fw.bin", tmp_path)


def test_download_firmware_network_error(monkeypatch, tmp_path):
    def failing(request, timeout=None):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", failing)
    with pytest.raises(RuntimeError, match="could not download"):
        firmware.download_firmware("rtl8761bu_fw.bin", tmp_path)


def test_find_firmware_uses_bumble_search(monkeypatch):
    monkeypatch.setattr(
        "bumble.drivers.rtk.Driver.find_binary_path",
        staticmethod(lambda name: Path("/x/rtl8761bu_fw.bin") if name == "rtl8761bu_fw.bin" else None),
    )
    assert firmware.find_firmware("rtl8761bu_fw.bin") == Path("/x/rtl8761bu_fw.bin")
    assert firmware.find_firmware("rtl8761a_fw.bin") is None
    assert firmware.any_firmware_present() == "rtl8761bu_fw.bin"


def test_any_firmware_present_none(monkeypatch):
    monkeypatch.setattr(
        "bumble.drivers.rtk.Driver.find_binary_path",
        staticmethod(lambda name: None),
    )
    assert firmware.any_firmware_present() is None


# -- libusb error explanations ----------------------------------------------


@pytest.mark.parametrize(
    "message, expected",
    [
        ("LIBUSB_ERROR_NOT_SUPPORTED [-12]", "Zadig"),
        ("LIBUSB_ERROR_ACCESS [-3]", "administrator"),
        ("LIBUSB_ERROR_NO_DEVICE [-4]", "plugged in"),
        ("LIBUSB_ERROR_NOT_FOUND [-5]", "plugged in"),
        ("LIBUSB_ERROR_BUSY [-6]", "busy"),
    ],
)
def test_explain_open_error(message, expected):
    hint = cli._explain_open_error(Exception(message))
    assert hint is not None and expected in hint


def test_explain_open_error_unknown():
    assert cli._explain_open_error(Exception("something else")) is None


# -- transport auto-selection ------------------------------------------------


def _args(transport="usb:0"):
    return types.SimpleNamespace(transport=transport)


def test_resolve_transport_explicit_unchanged():
    transport, vid_pid = cli.resolve_transport(_args("usb:2357:0604"))
    assert (transport, vid_pid) == ("usb:2357:0604", "2357:0604")


def test_resolve_transport_single_dongle(monkeypatch, capsys):
    monkeypatch.setattr(
        "muse_windows_pairing.dongles.list_usb_bluetooth",
        lambda: [("2357:0604", "TP-Link UB500")],
    )
    transport, vid_pid = cli.resolve_transport(_args())
    assert (transport, vid_pid) == ("usb:2357:0604", "2357:0604")
    assert "usb:2357:0604" in capsys.readouterr().out


def test_resolve_transport_several_dongles(monkeypatch):
    monkeypatch.setattr(
        "muse_windows_pairing.dongles.list_usb_bluetooth",
        lambda: [("2357:0604", "TP-Link UB500"), ("0bda:b812", "Realtek")],
    )
    with pytest.raises(SystemExit):
        cli.resolve_transport(_args())


def test_resolve_transport_none(monkeypatch):
    monkeypatch.setattr(
        "muse_windows_pairing.dongles.list_usb_bluetooth", lambda: []
    )
    with pytest.raises(SystemExit):
        cli.resolve_transport(_args())


# -- dongle selection ---------------------------------------------------------


def test_pick_dongle_preferred_needs_no_listing(monkeypatch):
    monkeypatch.setattr(
        "muse_windows_pairing.dongles.list_usb_bluetooth",
        lambda: (_ for _ in ()).throw(AssertionError("must not list")),
    )
    from muse_windows_pairing import dongles

    assert dongles.pick_dongle("2357:0604", "--dongle") == ("2357:0604", "")
    assert dongles.pick_dongle("2357:0604".upper(), "--dongle")[0] == "2357:0604"


def test_pick_dongle_several_asks_for_flag(monkeypatch, capsys):
    monkeypatch.setattr(
        "muse_windows_pairing.dongles.list_usb_bluetooth",
        lambda: [("2357:0604", "A"), ("0bda:b812", "B")],
    )
    from muse_windows_pairing import dongles

    with pytest.raises(SystemExit):
        dongles.pick_dongle(None, "--dongle")
    assert "--dongle" in capsys.readouterr().err


def test_vid_pid_from_transport():
    assert cli._vid_pid_from_transport("usb:2357:0604") == "2357:0604"
    assert cli._vid_pid_from_transport("usb:0") is None
    assert cli._vid_pid_from_transport("serial:/dev/ttyUSB0") is None


# -- pairing guards and reporting ----------------------------------------------

_VALID_PAIRING = {
    "access_token": "tok",
    "refresh_token": "ref",
    "access_token_saved_at": 1766720000,
    "node_id": "gadget-abcdef",
}


def test_check_repair_allowed(tmp_path):
    from muse_windows_pairing import state

    assert cli._check_repair_allowed(tmp_path, force=False) is True
    state.save_json("pairing.json", _VALID_PAIRING, tmp_path)
    assert cli._check_repair_allowed(tmp_path, force=False) is False
    assert cli._check_repair_allowed(tmp_path, force=True) is True


def test_report_paired_valid(tmp_path, capsys):
    from muse_windows_pairing import state

    state.save_json("pairing.json", _VALID_PAIRING, tmp_path)
    assert cli._report_paired(tmp_path) == 0
    assert "Paired." in capsys.readouterr().out


def test_report_paired_gone(tmp_path, capsys):
    assert cli._report_paired(tmp_path) == 1
    assert "without a saved pairing" in capsys.readouterr().err
