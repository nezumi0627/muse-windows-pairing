"""BLE transport for BLE setup on Windows, over Bumble + a USB dongle.

The phone is the BLE central; this PC is the peripheral. bleak cannot do
that (central only), so this module runs a Bumble GATT server on a USB
Bluetooth dongle. ``ble_setup.SetupController`` drives it through the
``Transport`` protocol (``send_packets`` / ``mtu`` / ``disconnect``); the
callbacks run on the controller's worker thread and are bridged onto the
asyncio loop that owns the Bumble device.

The advertised data mirrors the Linux SDK (``ble_server.py``):

- local name ``MuseGadgetXXXXXX`` (the 6 suffix chars of the node id);
- service UUID ``7fdd3d1c-38ea-46cf-8b46-314ecf5f240c``;
- manufacturer data ``0xFFFF`` + ``0x00`` (not yet paired).

MTU is capped at 256. The SDK negotiates 512-byte writes by default, which
Android 14+ rejects (``provision_v2`` is a large message); the cap keeps
writes small and lets ``ble_framing`` split them into chunks.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import time
from typing import Callable

from bumble.core import AdvertisingData
from bumble.device import Connection, Device
from bumble import gatt

from muse_windows_pairing._vendor.ble_framing import CHUNK_STAGGER_S

log = logging.getLogger(__name__)

SERVICE_UUID = "7fdd3d1c-38ea-46cf-8b46-314ecf5f240c"
RX_UUID = "4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01"
TX_UUID = "d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c"

DEFAULT_MAX_MTU = 256
DEFAULT_MTU = 23
MANUFACTURER_COMPANY_ID = 0xFFFF
FLAG_NOT_PAIRED = 0x00
FLAG_PAIRED = 0x01


def build_advertising_data(ble_name: str, paired: bool = False) -> tuple[bytes, bytes]:
    """(advertising data, scan response) for the given BLE name.

    Advertising data: Flags + the 128-bit service UUID + manufacturer data
    (``0xFFFF`` + ``0x00`` unpaired / ``0x01`` paired), 26 bytes.
    Scan response: the complete local name, e.g. ``MuseGadgetABCDEF``.
    """
    flags = bytes([0x02, AdvertisingData.FLAGS, 0x06])
    service_uuid = bytes(
        [
            0x11,  # length: 1 (type) + 16 (UUID)
            AdvertisingData.COMPLETE_LIST_OF_128_BIT_SERVICE_CLASS_UUIDS,
        ]
    ) + bytes.fromhex(SERVICE_UUID.replace("-", ""))[::-1]
    manufacturer = struct.pack(
        "<BBHB",
        0x04,  # length: 1 (type) + 2 (company id) + 1 (flag)
        AdvertisingData.MANUFACTURER_SPECIFIC_DATA,
        MANUFACTURER_COMPANY_ID,
        FLAG_PAIRED if paired else FLAG_NOT_PAIRED,
    )
    advertising_data = flags + service_uuid + manufacturer

    name = ble_name.encode()
    scan_response = bytes(
        [len(name) + 1, AdvertisingData.COMPLETE_LOCAL_NAME]
    ) + name
    return advertising_data, scan_response


class _DeviceListener(Device.Listener):
    def __init__(self, transport: "BumbleTransport") -> None:
        self._transport = transport

    def on_connection(self, connection: Connection) -> None:
        connection.listener = _ConnectionListener(self._transport)
        self._transport._on_connected(connection)


class _ConnectionListener(Connection.Listener):
    def __init__(self, transport: "BumbleTransport") -> None:
        self._transport = transport

    def on_disconnection(self, reason) -> None:
        self._transport._on_disconnected(reason)


class BumbleTransport:
    """The ``ble_setup.Transport`` protocol over a Bumble GATT server.

    ``device`` is a Bumble ``Device`` created from an HCI transport
    (``Device.from_config_with_hci``); the caller owns that HCI transport.
    ``on_write`` receives the phone's RX bytes; ``on_disconnect`` is called
    when the phone disconnects. Both run from Bumble's event loop.
    """

    def __init__(
        self,
        device: Device,
        ble_name: str,
        *,
        on_write: Callable[[bytes], None],
        on_disconnect: Callable[[], None],
        loop: asyncio.AbstractEventLoop | None = None,
        max_mtu: int = DEFAULT_MAX_MTU,
    ) -> None:
        self._device = device
        self._ble_name = ble_name
        self._on_write = on_write
        self._on_disconnect = on_disconnect
        self._loop = loop or asyncio.new_event_loop()
        self._max_mtu = max_mtu
        self._connection: Connection | None = None
        self._opened = False

        self._rx = gatt.Characteristic(
            RX_UUID,
            gatt.Characteristic.WRITE | gatt.Characteristic.WRITE_WITHOUT_RESPONSE,
            gatt.Characteristic.WRITEABLE,
            b"",
        )
        self._tx = gatt.Characteristic(
            TX_UUID,
            gatt.Characteristic.READ | gatt.Characteristic.NOTIFY,
            gatt.Characteristic.READABLE,
            b"",
        )
        self._rx.on(gatt.Attribute.EVENT_WRITE, self._handle_rx_write)

    # -- lifecycle -------------------------------------------------------

    async def open(self) -> None:
        """Start the GATT server and advertise, so the app can find us."""
        self._loop = asyncio.get_running_loop()
        service = gatt.Service(SERVICE_UUID, [self._rx, self._tx])
        self._device.add_service(service)
        # Cap the negotiated MTU: the app asks for 512, Android 14+ rejects
        # writes that large (see module docstring).
        self._device.gatt_server.max_mtu = self._max_mtu
        self._device.listener = _DeviceListener(self)
        await self._device.power_on()
        advertising_data, scan_response = build_advertising_data(self._ble_name)
        await self._device.start_advertising(
            advertising_data=advertising_data,
            scan_response_data=scan_response,
            auto_restart=True,
        )
        self._opened = True
        log.info("advertising as %s (max MTU %d)", self._ble_name, self._max_mtu)

    async def close(self) -> None:
        """Stop advertising."""
        if not self._opened:
            return
        self._opened = False
        await self._device.stop_advertising()

    # -- ble_setup.Transport protocol ------------------------------------

    def send_packets(self, packets: list[bytes]) -> None:
        """Send TX notifications, in order, from the controller's thread.

        Blocks until each notification has been handed to the HCI layer,
        with the SDK's stagger between packets, so the phone receives them
        in order and the controller's lock stays the send order.
        """
        for index, packet in enumerate(packets):
            if index:
                time.sleep(CHUNK_STAGGER_S)
            future = asyncio.run_coroutine_threadsafe(
                self._device.notify_subscribers(self._tx, packet), self._loop
            )
            try:
                future.result(timeout=5)
            except Exception as exc:  # the phone left, or the link broke
                log.warning("TX notification failed: %s", type(exc).__name__)
                raise

    def mtu(self) -> int:
        if self._connection is not None:
            return min(self._connection.att_mtu, self._max_mtu)
        return DEFAULT_MTU

    def disconnect(self, delay_s: float) -> None:
        """Drop the phone's connection after ``delay_s`` seconds."""
        asyncio.run_coroutine_threadsafe(
            self._disconnect_after(delay_s), self._loop
        )

    # -- Bumble callbacks -------------------------------------------------

    def _handle_rx_write(self, connection, value) -> None:
        if isinstance(value, (bytes, bytearray)):
            self._on_write(bytes(value))

    def _on_connected(self, connection: Connection) -> None:
        log.info("phone connected (handle %s)", connection.handle)
        self._connection = connection

    def _on_disconnected(self, reason) -> None:
        log.info("phone disconnected (%s)", reason)
        self._connection = None
        self._on_disconnect()

    async def _disconnect_after(self, delay_s: float) -> None:
        await asyncio.sleep(delay_s)
        if self._connection is not None:
            await self._connection.disconnect()
            self._connection = None
