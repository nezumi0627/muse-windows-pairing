"""Realtek firmware for USB Bluetooth dongles.

Bumble's Realtek driver needs a firmware blob (e.g. ``rtl8761bu_fw.bin``)
before the dongle can advertise. Without it the phone never sees the PC,
even though the HCI commands succeed. The blob comes from the Linux
firmware tree; Bumble's own download tool is broken in 0.0.236
(``from tools import rtk_util`` fails with ``ModuleNotFoundError``), so
this module downloads it directly with urllib.

Bumble looks for the blob in, in order: ``$BUMBLE_RTK_FIRMWARE_DIR``,
its project data dir, the package's ``rtk_fw`` directory, Linux
``/lib/firmware/rtl_bt``, and the current directory. This module checks
the same places (through Bumble's own ``find_binary_path``) and downloads
into the current directory, which is where ``pair`` runs.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from pathlib import Path

LINUX_FIRMWARE_BASE = (
    "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/"
    "linux-firmware.git/plain/rtl_bt"
)

# Firmware blobs Bumble's Realtek driver knows (bumble/drivers/rtk.py).
FIRMWARE_NAMES = (
    "rtl8723a_fw.bin",
    "rtl8723b_fw.bin",
    "rtl8723d_fw.bin",
    "rtl8821a_fw.bin",
    "rtl8821c_fw.bin",
    "rtl8761a_fw.bin",
    "rtl8761bu_fw.bin",
    "rtl8761cu_fw.bin",
    "rtl8822cu_fw.bin",
    "rtl8822b_fw.bin",
    "rtl8852au_fw.bin",
    "rtl8852bu_fw.bin",
    "rtl8852cu_fw.bin",
)

# Dongles verified against this tool: VID:PID -> firmware blob.
KNOWN_DONGLES = {
    "2357:0604": "rtl8761bu_fw.bin",  # TP-Link UB500, verified 2026-12-26
}


def firmware_url(name: str) -> str:
    """Where ``name`` is downloaded from."""
    return f"{LINUX_FIRMWARE_BASE}/{name}"


def find_firmware(name: str):
    """Where Bumble would find ``name``, or None if it cannot."""
    try:
        from bumble.drivers.rtk import Driver
    except ImportError:
        return None
    return Driver.find_binary_path(name)


def any_firmware_present() -> str | None:
    """The name of any Realtek firmware blob Bumble can find, or None."""
    for name in FIRMWARE_NAMES:
        if find_firmware(name) is not None:
            return name
    return None


def download_firmware(name: str, directory: Path | None = None) -> Path:
    """Download ``name`` from kernel.org into ``directory`` (default: CWD).

    Raises RuntimeError when the download fails or the result does not
    look like a firmware blob (e.g. an HTML error page).
    """
    directory = Path(directory or Path.cwd())
    target = directory / name
    request = urllib.request.Request(
        firmware_url(name), headers={"User-Agent": "muse-windows-pairing"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except urllib.error.URLError as exc:
        raise RuntimeError(f"could not download {name}: {exc}") from exc
    if len(data) < 1024 or data[:1] == b"<":
        raise RuntimeError(
            f"downloaded {name} looks wrong ({len(data)} bytes); "
            "check the network and try again"
        )
    target.write_bytes(data)
    return target
