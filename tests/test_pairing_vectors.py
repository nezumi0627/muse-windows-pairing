"""Replay the SDK's published pairing v5 vectors through the vendored code.

The vectors (``tests/vectors/link_pairing_v5.json``, copied from the Muse
Gadget SDK repo) are synthetic test data: fixed key scalars and nonces, so a
correct implementation must reproduce every transcript hash, session key and
client-finished record exactly.
"""

import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from muse_windows_pairing._vendor import pairing as P

VECTORS = json.loads(
    (Path(__file__).parent / "vectors" / "link_pairing_v5.json").read_text(
        encoding="utf-8"
    )
)


def _scalar_key(hex_scalar: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int(hex_scalar, 16), ec.SECP256R1())


def test_transcript_hash_and_session_keys_all_vectors():
    for v in VECTORS["vectors"]:
        transcript = P.build_transcript(
            community=v["community"],
            auth_epoch=v["pairing_auth_epoch"],
            policy=v["pairing_policy"],
            device_id=v["device_id"],
            node_id=v["node_id"],
            mac=v["mac"],
            firmware_version=v["firmware_version"],
            mobile_pub=v["mobile_pub"],
            device_pub=v["device_pub"],
            mobile_nonce=v["mobile_nonce"],
            device_nonce=v["device_nonce"],
        )
        assert transcript == v["transcript"], v["name"]
        transcript_hash = hashlib.sha256(transcript.encode()).digest()
        assert P.b64url_encode(transcript_hash) == v["transcript_hash"], v["name"]

        mobile_key = _scalar_key(v["mobile_private_scalar_hex"])
        device_key = _scalar_key(v["device_private_scalar_hex"])
        secret = mobile_key.exchange(ec.ECDH(), device_key.public_key())
        assert secret.hex() == v["ecdh_secret_hex"], v["name"]

        mobile_nonce = P.b64url_decode(v["mobile_nonce"])
        device_nonce = P.b64url_decode(v["device_nonce"])
        tx_key, rx_key, session_id = P.derive_session_keys(
            secret, mobile_nonce, device_nonce, transcript_hash
        )
        assert tx_key.hex() == v["mobile_tx_key_hex"], v["name"]
        assert rx_key.hex() == v["mobile_rx_key_hex"], v["name"]
        assert P.b64url_encode(session_id) == v["session_id"], v["name"]

        salt = hashlib.sha256(
            mobile_nonce + device_nonce + transcript_hash
        ).digest()
        session_secret = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            info=P.RECORD_LABEL.encode(),
        ).derive(secret)
        assert session_secret.hex() == v["session_secret_hex"], v["name"]

        # The published client_finished record must open with the mobile key.
        aad = P.record_aad(v["session_id"], P._TO_DEVICE, 0)
        assert aad.decode() == v["client_finished_aad"], v["name"]
        plaintext = AESGCM(tx_key).decrypt(
            P.record_nonce(P._TO_DEVICE, 0),
            P.b64url_decode(v["client_finished_ciphertext"])
            + P.b64url_decode(v["client_finished_tag"]),
            aad,
        )
        assert plaintext.decode() == v["client_finished_plaintext"], v["name"]


def test_handle_hello_replay_confirm_app_vectors():
    """Deterministic ``PairingSession`` replays of the confirm_app vectors."""
    confirm_app = [
        v for v in VECTORS["vectors"] if v["pairing_policy"] == "confirm_app"
    ]
    assert len(confirm_app) == 2
    for v in confirm_app:
        device_key = _scalar_key(v["device_private_scalar_hex"])
        session = P.PairingSession(
            node_id=v["node_id"],
            device_id=v["device_id"],
            mac=v["mac"],
            firmware_version=v["firmware_version"],
            sdk_token=None,
            generate_key=lambda: device_key,
            random_bytes=lambda n: P.b64url_decode(v["device_nonce"]),
        )
        ready = session.handle_hello(
            {
                "version": 5,
                "pairing_auth": "none",
                "pairing_policy": "confirm_app",
                "mobile_pub": v["mobile_pub"],
                "mobile_nonce": v["mobile_nonce"],
            }
        )
        assert ready["device_pub"] == v["device_pub"], v["name"]
        assert ready["device_nonce"] == v["device_nonce"], v["name"]
        assert ready["transcript_hash"] == v["transcript_hash"], v["name"]
        assert ready["session_id"] == v["session_id"], v["name"]

        plaintext = session.decrypt(
            {
                "session_id": v["session_id"],
                "counter": "0",
                "ciphertext": v["client_finished_ciphertext"],
                "tag": v["client_finished_tag"],
            }
        )
        assert json.loads(plaintext) == json.loads(
            v["client_finished_plaintext"]
        ), v["name"]
        assert session.handle_client_finished(
            {"action": "pairing_client_finished"}
        ), v["name"]
