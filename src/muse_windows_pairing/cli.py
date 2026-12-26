"""Command line: pair / unpair / info / doctor.

``pair`` opens BLE setup on a USB Bluetooth dongle and waits for the Muse
app on the phone to pair this PC. It prints nothing secret: only the BLE
name to pick in the app, and the SDK token's fingerprint.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from bumble.device import Device, DeviceConfiguration
from bumble.transport import open_transport_or_link

from muse_windows_pairing import __version__, provision, state
from muse_windows_pairing._vendor.ble_setup import SetupController
from muse_windows_pairing._vendor.identity import load_or_create
from muse_windows_pairing._vendor.pairing import PairingSession
from muse_windows_pairing.bumble_transport import BumbleTransport
from muse_windows_pairing.network import SystemNetwork, is_online

log = logging.getLogger("muse_windows_pairing.cli")

DEFAULT_TIMEOUT_S = 600
DEFAULT_TRANSPORT = "usb:0"


def _read_sdk_token(args, directory: Path) -> str:
    if args.sdk_token_file:
        token = Path(args.sdk_token_file).read_text(encoding="utf-8").strip()
    else:
        try:
            token = state.sdk_token(directory)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            raise SystemExit(2)
        if not token:
            print(
                "Paste the SDK token from gadgets.muse.ai/settings/sdk-tokens "
                "(it is not shown or stored in the clear):"
            )
            token = getpass.getpass("SDK token: ").strip()
    if not state.is_valid_sdk_token(token):
        print(
            "error: the SDK token is not valid; "
            "copy it again from gadgets.muse.ai",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return token


async def _pair_async(args, directory: Path, sdk_token: str) -> int:
    ident = load_or_create(directory)
    pairing = PairingSession(
        node_id=ident.setup_node_id,
        device_id=ident.device_id,
        mac=ident.mac,
        firmware_version=__version__,
        sdk_token=sdk_token,
    )
    network = SystemNetwork()
    completed = threading.Event()

    def on_complete() -> None:
        completed.set()

    controller: SetupController | None = None

    def provision_cb(credentials, commit) -> None:
        provision.verify_and_save(
            credentials, commit, ident.setup_node_id, sdk_token, directory
        )

    loop = asyncio.get_running_loop()
    try:
        async with await open_transport_or_link(args.transport) as (
            hci_source,
            hci_sink,
        ):
            device = Device.from_config_with_hci(
                DeviceConfiguration(name=ident.ble_name), hci_source, hci_sink
            )
            transport = BumbleTransport(
                device,
                ident.ble_name,
                on_write=lambda packet: controller.on_write(packet),
                on_disconnect=lambda: controller.on_disconnect(),
                loop=loop,
            )
            controller = SetupController(
                pairing=pairing,
                identity=ident,
                version=__version__,
                transport=transport,
                network=network,
                provision=provision_cb,
                on_complete=on_complete,
            )
            try:
                await transport.open()
                network.start(wait_s=5)
                print(
                    f"Advertising as {ident.ble_name} for up to "
                    f"{args.timeout // 60} minutes."
                )
                print(
                    "In the Muse app: turn on Developer Mode and "
                    '"Allow community devices", then add a device and pick '
                    f"{ident.ble_name}."
                )
                print("Press Ctrl+C to stop.")
                controller.start()
                done = await loop.run_in_executor(
                    None, completed.wait, args.timeout
                )
            except KeyboardInterrupt:
                print("\nStopped.")
                return 1
            finally:
                controller.stop()
                network.stop()
                await transport.close()
            if not done:
                print(
                    "Timed out: no pairing finished. "
                    "Run `muse-win-pair doctor` if the app never saw the device."
                )
                return 1
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(
            "Run `muse-win-pair doctor` to check the dongle and the SDK token.",
            file=sys.stderr,
        )
        return 1

    pairing_state, saved = state.pairing_state(directory)
    if pairing_state == state.VALID and saved is not None:
        saved_at = saved.get("access_token_saved_at")
        when = (
            datetime.fromtimestamp(saved_at, tz=timezone.utc).isoformat()
            if isinstance(saved_at, (int, float))
            else "unknown"
        )
        print("Paired.")
        print(f"  node id:  {saved.get('node_id')}")
        print(f"  saved at: {when}")
        print(f"  SDK token: {saved.get('sdk_token_hint', 'none')}")
        print()
        print("Chat from Windows with muse-client, e.g.:")
        print(f'  muse-client chat --credentials "{directory}"')
        return 0
    print(
        "Pairing finished without a saved pairing "
        f"(state: {pairing_state}). Run `muse-win-pair doctor` and try again.",
        file=sys.stderr,
    )
    return 1


def cmd_pair(args) -> int:
    directory = Path(args.credentials_dir or state.state_dir())
    if not args.force:
        pairing_state, saved = state.pairing_state(directory)
        if pairing_state == state.VALID:
            print(
                f"Already paired (node id {saved.get('node_id')}). "
                "Use --force to pair again, or `muse-win-pair unpair` first."
            )
            return 0
        if pairing_state == state.UNCLEAR:
            print(
                "warning: the saved pairing could not be read; "
                "pairing again would replace it",
                file=sys.stderr,
            )
    sdk_token = _read_sdk_token(args, directory)
    print(f"SDK token: {state.sdk_token_fingerprint(sdk_token)}")
    try:
        return asyncio.run(_pair_async(args, directory, sdk_token))
    except KeyboardInterrupt:
        print("\nStopped.")
        return 1


def cmd_unpair(args) -> int:
    directory = Path(args.credentials_dir or state.state_dir())
    if state.delete_json(state.PAIRING_FILE, directory):
        print(f"Unpaired: removed {directory / state.PAIRING_FILE}.")
        print("The device identity is kept, so a re-pair reuses the same BLE name.")
    else:
        print("Not paired: no saved pairing to remove.")
    return 0


def cmd_info(args) -> int:
    directory = Path(args.credentials_dir or state.state_dir())
    ident = load_or_create(directory)
    print(f"state directory: {directory}")
    print(f"BLE name:        {ident.ble_name}")
    print(f"node id:         {ident.node_id}")
    print(f"device id:       {ident.device_id}")
    pairing_state, saved = state.pairing_state(directory)
    print(f"pairing:         {pairing_state}")
    if saved is not None:
        print(f"  paired node id: {saved.get('node_id')}")
        print(f"  api_url_v2:     {saved.get('api_url_v2') or '(default)'}")
        print(f"  SDK token hint: {saved.get('sdk_token_hint', 'none')}")
        saved_at = saved.get("access_token_saved_at")
        if isinstance(saved_at, (int, float)):
            print(
                "  saved at:       "
                + datetime.fromtimestamp(saved_at, tz=timezone.utc).isoformat()
            )
    try:
        token = state.sdk_token(directory)
    except ValueError:
        token = None
        print("SDK token:       invalid (re-copy it from gadgets.muse.ai)")
    if token:
        print(f"SDK token:       {state.sdk_token_fingerprint(token)}")
    return 0


def _list_usb_bluetooth() -> list[str]:
    """USB Bluetooth HCI devices, as (vendor:product, description) strings."""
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
                found.append(
                    f"{dev.getVendorID():04x}:{dev.getProductID():04x} {product}".strip()
                )
    return found


def cmd_doctor(args) -> int:
    print(f"muse-windows-pairing {__version__}")
    print(f"Python {sys.version.split()[0]} on {sys.platform}")
    try:
        import bumble

        print(f"Bumble {bumble.__version__}")
    except ImportError:
        print("Bumble: NOT INSTALLED")
    try:
        import cryptography

        print(f"cryptography {cryptography.__version__}")
    except ImportError:
        print("cryptography: NOT INSTALLED")

    devices = _list_usb_bluetooth()
    if devices:
        print("USB Bluetooth HCI devices:")
        for dev in devices:
            print(f"  {dev}")
    else:
        print(
            "USB Bluetooth HCI devices: none found.\n"
            "  Plug in a dedicated USB Bluetooth dongle (the built-in adapter\n"
            "  cannot be taken over while Windows uses it), then bind it to\n"
            "  WinUSB with Zadig and run this again."
        )

    print(f"Online (api.muse.ai): {'yes' if is_online() else 'no'}")
    directory = Path(args.credentials_dir or state.state_dir())
    print(f"state directory: {directory} (exists: {directory.exists()})")
    pairing_state, saved = state.pairing_state(directory)
    print(f"pairing: {pairing_state}", end="")
    if saved is not None:
        print(f" (node id {saved.get('node_id')})", end="")
    print()
    try:
        token = state.sdk_token(directory)
    except ValueError:
        print("SDK token: invalid (re-copy it from gadgets.muse.ai)")
    else:
        print(f"SDK token: {state.sdk_token_fingerprint(token)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="muse-win-pair",
        description="Pair a Windows PC with the Muse app over BLE.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="show debug logs"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pair = sub.add_parser("pair", help="pair this PC with the Muse app")
    pair.add_argument(
        "--credentials-dir",
        default=None,
        help="state directory (default: %%LOCALAPPDATA%%\\MuseGadgetPair)",
    )
    pair.add_argument(
        "--transport",
        default=DEFAULT_TRANSPORT,
        help="Bumble HCI transport spec (default: %(default)s)",
    )
    pair.add_argument(
        "--sdk-token-file",
        default=None,
        help="file holding the SDK token (else $MUSEGADGET_SDK_TOKEN, "
        "the state dir, or a hidden prompt)",
    )
    pair.add_argument(
        "--force", action="store_true", help="pair again even if already paired"
    )
    pair.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_S,
        help="seconds to wait for the app (default: %(default)s)",
    )
    pair.set_defaults(func=cmd_pair)

    unpair = sub.add_parser("unpair", help="remove the saved pairing")
    unpair.add_argument("--credentials-dir", default=None)
    unpair.set_defaults(func=cmd_unpair)

    info = sub.add_parser("info", help="show the device identity and pairing")
    info.add_argument("--credentials-dir", default=None)
    info.set_defaults(func=cmd_info)

    doctor = sub.add_parser(
        "doctor", help="check the dongle, network and SDK token"
    )
    doctor.add_argument("--credentials-dir", default=None)
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
