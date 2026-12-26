"""End-to-end pairing flow: a fake phone drives the vendored SetupController
over a mock transport, with no Bluetooth and no network.

The fake phone implements the mobile side of pairing v5 (ECDH, HKDF, AES-GCM
records) so the test checks the real controller path, including chunking,
the encryption-required gate, and the provision callback.
"""

import json
import os
import threading
import time

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from muse_windows_pairing import provision, state
from muse_windows_pairing._vendor import pairing as P
from muse_windows_pairing._vendor.ble_framing import ChunkAssembler, encode_chunks
from muse_windows_pairing._vendor.ble_setup import SetupController
from muse_windows_pairing._vendor.identity import load_or_create

SDK_TOKEN = "mgst_" + "C" * 42 + "A"  # valid format, fake value


class MockTransport:
    def __init__(self):
        self.sent_packets: list[bytes] = []
        self.disconnects: list[float] = []

    def send_packets(self, packets):
        self.sent_packets.extend(packets)

    def mtu(self):
        return 256

    def disconnect(self, delay):
        self.disconnects.append(delay)


class FakeNetwork:
    def is_online(self):
        return True

    def cached_online(self):
        return True

    def current_connection_entry(self):
        return {"ssid": "Use current connection", "rssi": -40, "secure": False}


class FakePhone:
    """The Muse app side of pairing v5, talking to a SetupController."""

    def __init__(self, controller, transport):
        self.controller = controller
        self.transport = transport
        self._assembler = ChunkAssembler()
        self.mobile_key = ec.generate_private_key(ec.SECP256R1())
        self.mobile_nonce = os.urandom(16)
        self.tx: AESGCM | None = None  # mobile -> device
        self.rx: AESGCM | None = None  # device -> mobile
        self.session_id: str | None = None
        self.tx_counter = 0
        self.rx_counter = 0

    def _send(self, payload: bytes):
        for chunk in encode_chunks(payload, 256):
            self.controller.on_write(chunk)

    def send_json(self, obj):
        self._send(json.dumps(obj).encode())

    def read_messages(self, timeout=2.0):
        """Drain device packets, waiting for the controller's thread first."""
        deadline = time.monotonic() + timeout
        while not self.transport.sent_packets and time.monotonic() < deadline:
            time.sleep(0.01)
        packets, self.transport.sent_packets = self.transport.sent_packets, []
        messages = []
        for packet in packets:
            text = self._assembler.feed(packet)
            if text is not None:
                # Plaintext statuses are bare strings, not JSON.
                try:
                    messages.append(json.loads(text))
                except ValueError:
                    messages.append(text.decode())
        return messages

    def _decrypt(self, envelope):
        assert envelope["session_id"] == self.session_id
        counter = int(envelope["counter"])
        assert counter == self.rx_counter, (
            f"device counter {counter}, expected {self.rx_counter}"
        )
        self.rx_counter += 1
        return self.rx.decrypt(
            P.record_nonce(P._FROM_DEVICE, counter),
            P.b64url_decode(envelope["ciphertext"])
            + P.b64url_decode(envelope["tag"]),
            P.record_aad(self.session_id, P._FROM_DEVICE, counter),
        ).decode()

    def read_decrypted(self):
        out = []
        for msg in self.read_messages():
            if msg.get("type") == "pairing_encrypted":
                out.append(json.loads(self._decrypt(msg)))
            else:
                out.append(msg)
        return out

    def send_encrypted(self, obj):
        counter = self.tx_counter
        self.tx_counter += 1
        sealed = self.tx.encrypt(
            P.record_nonce(P._TO_DEVICE, counter),
            json.dumps(obj).encode(),
            P.record_aad(self.session_id, P._TO_DEVICE, counter),
        )
        self.send_json(
            {
                "action": "pairing_encrypted",
                "type": "pairing_encrypted",
                "session_id": self.session_id,
                "counter": str(counter),
                "ciphertext": P.b64url_encode(sealed[:-16]),
                "tag": P.b64url_encode(sealed[-16:]),
            }
        )

    def hello(self):
        self.send_json(
            {
                "action": "pairing_client_hello",
                "version": 5,
                "pairing_auth": "none",
                "pairing_policy": "confirm_app",
                "mobile_pub": P.b64url_encode(
                    self.mobile_key.public_key().public_bytes(
                        Encoding.X962, PublicFormat.UncompressedPoint
                    )
                ),
                "mobile_nonce": P.b64url_encode(self.mobile_nonce),
            }
        )
        ready = self.read_messages()[0]
        assert ready["type"] == "pairing_ready"
        device_pub = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), P.b64url_decode(ready["device_pub"])
        )
        secret = self.mobile_key.exchange(ec.ECDH(), device_pub)
        tx_key, rx_key, session_id = P.derive_session_keys(
            secret,
            self.mobile_nonce,
            P.b64url_decode(ready["device_nonce"]),
            P.b64url_decode(ready["transcript_hash"]),
        )
        self.tx, self.rx = AESGCM(tx_key), AESGCM(rx_key)
        self.session_id = ready["session_id"]
        assert P.b64url_encode(session_id) == self.session_id
        return ready


def _make_controller(tmp_path, monkeypatch, completed, provision_cb):
    monkeypatch.setattr(
        provision,
        "fetch_vms_with_status",
        lambda token, root: (
            [
                {
                    "vm_url": "wss://example.invalid/v1/noise",
                    "vm_auth_token": "TEST-VM-TOKEN",
                    "vm_name": "",
                    "vm_id": "vm-1",
                    "is_default": False,
                }
            ],
            200,
        ),
    )
    ident = load_or_create(tmp_path)
    transport = MockTransport()
    controller = SetupController(
        pairing=P.PairingSession(
            node_id=ident.setup_node_id,
            device_id=ident.device_id,
            mac=ident.mac,
            firmware_version="0.1.0",
            sdk_token=SDK_TOKEN,
        ),
        identity=ident,
        version="0.1.0",
        transport=transport,
        network=FakeNetwork(),
        provision=provision_cb,
        on_complete=completed.set,
    )
    return ident, transport, controller


def test_full_pairing_flow(tmp_path, monkeypatch):
    completed = threading.Event()
    seen = {}

    def provision_cb(credentials, commit):
        seen["credentials"] = credentials
        ident = load_or_create(tmp_path)
        provision.verify_and_save(
            credentials, commit, ident.setup_node_id, SDK_TOKEN, tmp_path
        )

    ident, transport, controller = _make_controller(
        tmp_path, monkeypatch, completed, provision_cb
    )
    phone = FakePhone(controller, transport)
    controller.start()
    try:
        # 1. get_device_info is public, in plaintext, before any pairing.
        phone.send_json({"action": "get_device_info"})
        infos = phone.read_messages()
        assert infos[0]["type"] == "device_info"
        assert infos[0]["node_id"] == ident.setup_node_id
        assert infos[0]["network_ready"] is True

        # 2. hello -> pairing_ready; derive the session keys.
        phone.hello()

        # 3. client_finished -> pairing_confirmed, carrying the SDK token.
        phone.send_encrypted({"action": "pairing_client_finished"})
        statuses = phone.read_decrypted()
        assert statuses[0]["status"] == "pairing_confirmed"
        assert statuses[0]["sdk_token"] == SDK_TOKEN

        # 4. wifi_scan -> the one network this PC already has.
        phone.send_encrypted({"action": "wifi_scan"})
        results = phone.read_decrypted()
        assert results[0]["type"] == "wifi_scan_result"
        assert results[0]["networks"] == [
            {"ssid": "Use current connection", "rssi": -40, "secure": False}
        ]

        # 5. provision_v2 -> wifi_connecting, wifi_connected, auth_ok.
        phone.send_encrypted(
            {
                "action": "provision_v2",
                "ssid": "ignored",
                "password": "ignored",
                "access_token": "TEST-ACCESS",
                "refresh_token": "TEST-REFRESH",
                "token_type": "device",
                "username": "test-user",
                "api_url_v2": "https://api.muse.ai",
                "noise_host": "hatch.metaaivm.com",
                "preferred_vm_id": "vm-1",
            }
        )
        assert completed.wait(5), "pairing did not complete"
        statuses = phone.read_decrypted()
        assert [s["status"] for s in statuses] == [
            "wifi_connecting",
            "wifi_connected",
            "auth_ok",
        ]

        creds = seen["credentials"]
        assert creds.access_token == "TEST-ACCESS"
        assert creds.refresh_token == "TEST-REFRESH"
        assert creds.username == "test-user"

        saved = state.load_json(state.PAIRING_FILE, tmp_path)
        assert saved["access_token"] == "TEST-ACCESS"
        assert saved["refresh_token"] == "TEST-REFRESH"
        assert saved["node_id"] == ident.setup_node_id
        assert saved["sdk_token_hint"] == SDK_TOKEN[:12]
        assert state.pairing_state(tmp_path)[0] == state.VALID
    finally:
        controller.stop()


def test_plaintext_provision_is_refused(tmp_path, monkeypatch):
    completed = threading.Event()
    ident, transport, controller = _make_controller(
        tmp_path, monkeypatch, completed, lambda c, commit: None
    )
    phone = FakePhone(controller, transport)
    controller.start()
    try:
        phone.send_json(
            {
                "action": "provision_v2",
                "ssid": "x",
                "password": "y",
                "access_token": "TEST-ACCESS",
                "refresh_token": "TEST-REFRESH",
                "token_type": "device",
            }
        )
        msgs = phone.read_messages()
        assert msgs[0] == "error_encryption_required"
        assert not completed.is_set()
        assert state.pairing_state(tmp_path)[0] == state.GONE
    finally:
        controller.stop()


def test_unknown_action_is_silently_ignored_before_pairing(tmp_path, monkeypatch):
    """An unknown action before pairing gets no reply: its status is not in
    the plaintext set, so the controller suppresses it."""
    completed = threading.Event()
    ident, transport, controller = _make_controller(
        tmp_path, monkeypatch, completed, lambda c, commit: None
    )
    phone = FakePhone(controller, transport)
    controller.start()
    try:
        phone.send_json({"action": "no_such_action"})
        assert phone.read_messages(timeout=0.5) == []
    finally:
        controller.stop()
