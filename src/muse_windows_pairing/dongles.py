"""USB Bluetooth dongle discovery and selection.

Pairing needs a dedicated USB Bluetooth dongle bound to WinUSB; the
built-in adapter cannot be taken over while Windows uses it. This module
finds the USB Bluetooth HCI devices and picks the one to use, so the CLI
never grabs the wrong adapter by accident.
"""

from __future__ import annotations

import sys


def list_usb_bluetooth() -> list[tuple[str, str]]:
    """USB Bluetooth HCI devices, as (VID:PID, description) pairs."""
    try:
        import usb1
    except ImportError:
        return []
    found = []
    with usb1.USBContext() as ctx:
        for dev in ctx.getDeviceList(skip_on_error=True):
            # Bluetooth HCI: class 0xE0, subclass 0x01, protocol 0x01.
            if (
                dev.getDeviceClass() == 0xE0
                and dev.getDeviceSubClass() == 0x01
                and dev.getDeviceProtocol() == 0x01
            ):
                try:
                    product = dev.getProduct() or ""
                except usb1.USBError:
                    product = ""
                vid_pid = f"{dev.getVendorID():04x}:{dev.getProductID():04x}"
                found.append((vid_pid, product.strip()))
    return found


def pick_dongle(preferred: str | None, flag: str) -> tuple[str, str]:
    """(VID:PID, description) for the dongle to use.

    ``preferred`` is a VID:PID the user gave (returned as-is, lowercased),
    or None to auto-pick the only dongle found. ``flag`` is the CLI flag
    named in the error when several dongles are found (e.g. "--transport").

    Exits with status 2 when no dongle is found, or when several are found
    and none was picked.
    """
    if preferred:
        return preferred.lower(), ""
    devices = list_usb_bluetooth()
    if len(devices) == 1:
        vid_pid, desc = devices[0]
        print(f"Using dongle usb:{vid_pid} ({desc or 'USB Bluetooth'}).")
        return vid_pid, desc
    if not devices:
        print(
            "error: no USB Bluetooth dongle found.\n"
            "  Plug in a dedicated USB Bluetooth dongle, bind it to WinUSB\n"
            "  with Zadig, and run `muse-win-pair doctor`.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    print("error: more than one USB Bluetooth dongle found:", file=sys.stderr)
    for vid_pid, desc in devices:
        print(f"  usb:{vid_pid} {desc}", file=sys.stderr)
    print(f"Pick one with {flag} usb:VID:PID.", file=sys.stderr)
    raise SystemExit(2)
