"""Tests for the Bumble transport: advertisement bytes and the GATT server
wiring, against a fake Bumble device (no Bluetooth hardware).
"""

import asyncio
import threading
from contextlib import contextmanager

from bumble import gatt

from muse_windows_pairing.bumble_transport import (
    BumbleTransport,
    build_advertising_data,
)


def _uuid_hex(uuid) -> str:
    return str(uuid).replace("-", "").lower()


@contextmanager
def _running_loop(transport):
    """Run the transport's loop in a thread, as asyncio.run would."""
    loop = transport._loop
    asyncio.set_event_loop(loop)
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        yield loop
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join()
        loop.close()


def _run(coro, loop):
    return asyncio.run_coroutine_threadsafe(coro, loop).result(5)


class FakeGattServer:
    def __init__(self):
        self.max_mtu = None


class FakeDevice:
    """The Bumble Device surface BumbleTransport uses."""

    def __init__(self):
        self.services = []
        self.gatt_server = FakeGattServer()
        self.listener = None
        self.powered_on = False
        self.advertising = None
        self.notified = []  # (characteristic, value)

    def add_service(self, service):
        self.services.append(service)

    async def power_on(self):
        self.powered_on = True

    async def start_advertising(self, advertising_data=None, scan_response_data=None, auto_restart=False):
        self.advertising = (advertising_data, scan_response_data, auto_restart)

    async def stop_advertising(self):
        self.advertising = None

    async def notify_subscribers(self, attribute, value, force=False):
        self.notified.append((attribute, value))


class FakeConnection:
    def __init__(self, att_mtu=256):
        self.att_mtu = att_mtu
        self.handle = 1
        self.listener = None
        self.disconnected = False

    async def disconnect(self):
        self.disconnected = True


def _make_transport(device=None):
    device = device or FakeDevice()
    writes = []
    disconnects = []
    transport = BumbleTransport(
        device,
        "MuseGadgetABCDEF",
        on_write=writes.append,
        on_disconnect=lambda: disconnects.append(True),
        loop=asyncio.new_event_loop(),
    )
    return transport, device, writes, disconnects


def test_advertising_data_bytes():
    adv, scan = build_advertising_data("MuseGadgetABCDEF")
    assert len(adv) == 26
    assert adv[0:3] == bytes([0x02, 0x01, 0x06])  # Flags, LE General Discoverable
    # Service UUID (128-bit, little-endian) follows the flags.
    assert adv[3] == 0x11 and adv[4] == 0x07
    uuid_le = bytes.fromhex("7fdd3d1c38ea46cf8b46314ecf5f240c")[::-1]
    assert adv[5:21] == uuid_le
    # Manufacturer data: 0xFFFF + 0x00 (not yet paired).
    assert adv[21:26] == bytes([0x04, 0xFF, 0xFF, 0xFF, 0x00])
    assert scan == bytes([0x11, 0x09]) + b"MuseGadgetABCDEF"
    assert len(scan) == 18

    paired_adv, _ = build_advertising_data("MuseGadgetABCDEF", paired=True)
    assert paired_adv[-1] == 0x01


def test_open_advertises_and_caps_mtu():
    transport, device, _, _ = _make_transport()
    with _running_loop(transport) as loop:
        _run(transport.open(), loop)
        assert device.powered_on
        assert device.gatt_server.max_mtu == 256
        assert len(device.services) == 1
        service = device.services[0]
        assert _uuid_hex(service.uuid) == "7fdd3d1c38ea46cf8b46314ecf5f240c"
        assert {_uuid_hex(c.uuid) for c in service.characteristics} == {
            "4d59302928a24a6ea1f03c2d5e8f9b01",
            "d75dc4ca7b2b4e9c8f0a1d2e3f4a5b6c",
        }
        adv, scan, auto_restart = device.advertising
        assert adv is not None and scan is not None and auto_restart is True
        assert b"MuseGadgetABCDEF" in scan
        _run(transport.close(), loop)
    assert device.advertising is None


def test_rx_write_reaches_on_write():
    transport, device, writes, _ = _make_transport()
    transport._rx.emit(gatt.Attribute.EVENT_WRITE, None, b"\x01\x02\x03")
    assert writes == [b"\x01\x02\x03"]


def test_send_packets_notifies_in_order():
    transport, device, _, _ = _make_transport()
    with _running_loop(transport) as loop:
        _run(transport.open(), loop)
        # send_packets runs on the controller's thread, not the loop's.
        transport.send_packets([b"one", b"two"])
        _run(transport.close(), loop)
    assert [value for _, value in device.notified] == [b"one", b"two"]
    assert all(attr is transport._tx for attr, _ in device.notified)


def test_mtu_defaults_to_23_and_tracks_connection():
    transport, device, _, _ = _make_transport()
    assert transport.mtu() == 23
    connection = FakeConnection(att_mtu=256)
    transport._on_connected(connection)
    assert transport.mtu() == 256
    transport._on_disconnected("closed")
    assert transport.mtu() == 23


def test_disconnect_drops_connection_after_delay():
    import time

    transport, device, _, disconnects = _make_transport()
    with _running_loop(transport) as loop:
        _run(transport.open(), loop)
        connection = FakeConnection()
        device.listener.on_connection(connection)
        transport.disconnect(0.05)
        time.sleep(0.3)
        assert connection.disconnected
        _run(transport.close(), loop)


def test_connection_listener_calls_on_disconnect():
    transport, device, _, disconnects = _make_transport()
    with _running_loop(transport) as loop:
        _run(transport.open(), loop)
        connection = FakeConnection()
        device.listener.on_connection(connection)
        assert connection.listener is not None
        connection.listener.on_disconnection("remote closed")
        _run(transport.close(), loop)
    assert disconnects == [True]
    assert transport.mtu() == 23
