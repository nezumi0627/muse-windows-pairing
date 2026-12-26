"""Tests for provisioning: fetch_vms parsing, the saved record format, and
the auth_failed refusal, against a local HTTP server (no real network).
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from muse_windows_pairing import provision, state
from muse_windows_pairing._vendor.ble_setup import Credentials, ProvisionFailed


def _credentials(**overrides):
    data = {
        "access_token": "TEST-ACCESS",
        "refresh_token": "TEST-REFRESH",
        "username": "test-user",
        "api_url": "",
        "api_url_v2": "",
        "noise_host": "hatch.metaaivm.com",
        "preferred_vm_id": "",
    }
    data.update(overrides)
    return Credentials(**data)


class _Handler(BaseHTTPRequestHandler):
    body = b"{}"
    status = 200
    seen = []

    def do_GET(self):
        _Handler.seen.append(
            (self.path, self.headers.get("Authorization"), self.headers.get("X-API-Version"))
        )
        self.send_response(_Handler.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(_Handler.body)))
        self.end_headers()
        self.wfile.write(_Handler.body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def api_server():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_fetch_vms_parses_vm_list(api_server):
    _Handler.body = json.dumps(
        {
            "vm_list": [
                {
                    "vm_url": "wss://vm.example.invalid/v1/noise",
                    "vm_auth_token": "VM-TOKEN-1",
                    "vm_name": "vm one",
                    "vm_id": "vm-1",
                    "default": True,
                },
                {"vm_url": "wss://vm2.example.invalid/v1/noise"},
                {"vm_auth_token": "no url"},
            ]
        }
    ).encode()
    _Handler.status = 200
    _Handler.seen.clear()
    vms, status = provision.fetch_vms_with_status("TEST-ACCESS", api_server)
    assert status == 200
    assert vms == [
        {
            "vm_url": "wss://vm.example.invalid/v1/noise",
            "vm_auth_token": "VM-TOKEN-1",
            "vm_name": "vm one",
            "vm_id": "vm-1",
            "is_default": True,
        }
    ]
    path, auth, version = _Handler.seen[0]
    assert path == "/fetch_vms"
    assert auth == "Bearer TEST-ACCESS"
    assert version == "1.0.0"


def test_fetch_vms_rejects_error_body(api_server):
    _Handler.body = json.dumps(
        {"error_title": "unauthorized", "backend_error_code": "unauthorized"}
    ).encode()
    _Handler.status = 200
    vms, status = provision.fetch_vms_with_status("BAD", api_server)
    assert vms == [] and status == 200


def test_fetch_vms_reports_401(api_server):
    _Handler.body = b"{}"
    _Handler.status = 401
    vms, status = provision.fetch_vms_with_status("BAD", api_server)
    assert vms == [] and status == 401


def test_fetch_vms_unreachable_returns_no_status():
    vms, status = provision.fetch_vms_with_status(
        "TEST-ACCESS", "http://127.0.0.1:1"
    )
    assert vms == [] and status is None


def test_verify_and_save_writes_pairing_record(tmp_path, monkeypatch):
    monkeypatch.setattr(
        provision,
        "fetch_vms_with_status",
        lambda token, root: (
            [{"vm_url": "wss://vm.example.invalid/v1/noise", "vm_auth_token": "T"}],
            200,
        ),
    )
    saved = {}
    # Valid format, fake value: the last char must be in the SDK token's
    # final-char class (A is), so "B" * 42 + "A" is accepted.
    fake_token = "mgst_" + "B" * 42 + "A"

    def commit(save):
        saved["called"] = True
        return save()

    provision.verify_and_save(
        _credentials(api_url_v2="https://api.muse.ai"),
        commit,
        "muse-abcdef",
        fake_token,
        tmp_path,
    )
    assert saved.get("called")
    record = state.load_json(state.PAIRING_FILE, tmp_path)
    assert record["access_token"] == "TEST-ACCESS"
    assert record["refresh_token"] == "TEST-REFRESH"
    assert record["token_type"] == "device"
    assert record["username"] == "test-user"
    assert record["api_url_v2"] == "https://api.muse.ai"
    assert record["noise_host"] == "hatch.metaaivm.com"
    assert record["node_id"] == "muse-abcdef"
    assert record["sdk_token_hint"] == fake_token[:12]
    assert isinstance(record["access_token_saved_at"], int)
    assert state.pairing_state(tmp_path)[0] == state.VALID
    # The SDK token itself must not be in the pairing record.
    assert fake_token not in json.dumps(record)


def test_verify_and_save_refuses_empty_vm_list(tmp_path, monkeypatch):
    monkeypatch.setattr(
        provision, "fetch_vms_with_status", lambda token, root: ([], 401)
    )
    calls = []

    def commit(save):
        calls.append(True)
        return save()

    with pytest.raises(ProvisionFailed) as exc:
        provision.verify_and_save(_credentials(), commit, "muse-abcdef", None, tmp_path)
    assert exc.value.status == "auth_failed"
    assert calls == []
    assert state.pairing_state(tmp_path)[0] == state.GONE


def test_verify_and_save_reports_storage_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        provision,
        "fetch_vms_with_status",
        lambda token, root: (
            [{"vm_url": "wss://vm.example.invalid/v1/noise", "vm_auth_token": "T"}],
            200,
        ),
    )

    def commit(save):
        return False  # the pairing lock was lost

    with pytest.raises(ProvisionFailed) as exc:
        provision.verify_and_save(_credentials(), commit, "muse-abcdef", None, tmp_path)
    assert exc.value.status == "error_storage"
