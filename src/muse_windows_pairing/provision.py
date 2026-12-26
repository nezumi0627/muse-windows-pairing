"""Provisioning: verify the device tokens the app hands over, then save them.

The app sends device tokens in ``provision_v2``. Before saving them, this
module checks them against the Muse API (``GET /fetch_vms``): a token that
yields no VMs is refused with ``auth_failed``, exactly as the Linux SDK does.
The saved ``pairing.json`` uses the same field names as the Linux SDK and
``muse-client``, so the pairing can be used by ``muse-client`` chat on
Windows afterwards (``--credentials <directory>``).
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from muse_windows_pairing import __version__, state
from muse_windows_pairing._vendor.ble_setup import Credentials, ProvisionFailed

log = logging.getLogger(__name__)

FETCH_PATH = "/fetch_vms"
FETCH_TIMEOUT_S = 10.0
DEFAULT_API_ROOT = "https://api.muse.ai"


def api_root(api_url_v2: str = "") -> str:
    """The API base to call: the one the app sent, or the default."""
    if api_url_v2.startswith("https://"):
        return api_url_v2.rstrip("/")
    return DEFAULT_API_ROOT


def user_agent() -> str:
    return f"muse-windows-pairing/{__version__}"


def _origin(url: str) -> tuple[str, str, int] | None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return (
        parsed.scheme,
        parsed.hostname,
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only within the request's origin.

    The token in the request must never leak to another origin.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _origin(req.full_url) != _origin(newurl):
            raise urllib.error.HTTPError(
                req.full_url, code, "redirect to another origin refused", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_vms_with_status(
    access_token: str, root: str = DEFAULT_API_ROOT
) -> tuple[list[dict], int | None]:
    """Leased VMs for the device token, plus the HTTP status if one arrived.

    Returns ``(vms, status)``; ``status`` is ``None`` when no HTTP response
    was obtained. A 401 means the device token was rejected.
    """
    opener = urllib.request.build_opener(_SameOriginRedirectHandler())
    req = urllib.request.Request(root + FETCH_PATH, method="GET")
    req.add_header("Authorization", f"Bearer {access_token}")
    req.add_header("X-API-Version", "1.0.0")
    req.add_header("User-Agent", user_agent())
    try:
        with opener.open(req, timeout=FETCH_TIMEOUT_S) as resp:
            status = resp.getcode()
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        log.warning("VM fetch failed: HTTP %d", exc.code)
        return [], exc.code
    except Exception as exc:  # URLError, HTTPException, JSON errors, OSError
        log.warning("VM fetch failed: %s", type(exc).__name__)
        return [], None

    if not isinstance(data, dict):
        return [], status
    if data.get("error_title") or data.get("backend_error_code"):
        return [], status
    vm_list = data.get("vm_list")
    if not isinstance(vm_list, list):
        return [], status

    vms = []
    for entry in vm_list:
        if not isinstance(entry, dict):
            continue
        vm_url = entry.get("vm_ws_url") or entry.get("vm_url")
        vm_token = entry.get("vm_auth_token")
        if vm_url and vm_token:
            vms.append(
                {
                    "vm_url": vm_url,
                    "vm_auth_token": vm_token,
                    "vm_name": entry.get("vm_name", ""),
                    "vm_id": entry.get("vm_id", ""),
                    "is_default": bool(entry.get("default", False)),
                }
            )
    return vms, status


def verify_and_save(
    credentials: Credentials,
    commit: Callable[[Callable[[], bool]], bool],
    node_id: str,
    sdk_token: str | None = None,
    directory: Path | None = None,
) -> None:
    """Verify the provisioned tokens and persist them through ``commit``.

    ``commit`` runs the save under the pairing lock (see
    ``ble_setup.SetupController``). Raises :class:`ProvisionFailed` when the
    tokens don't check out or the save fails; the app is told the status.
    """
    api_url = credentials.api_url if credentials.api_url.startswith("https://") else ""
    api_url_v2 = (
        credentials.api_url_v2
        if credentials.api_url_v2.startswith("https://")
        else ""
    )
    vms, status = fetch_vms_with_status(
        credentials.access_token, api_root(api_url_v2)
    )
    if not vms:
        log.warning("device token check failed (HTTP %s, %d VMs)", status, len(vms))
        raise ProvisionFailed("auth_failed")

    record = {
        "access_token": credentials.access_token,
        "refresh_token": credentials.refresh_token,
        "token_type": "device",
        "username": credentials.username,
        "api_url": api_url,
        "api_url_v2": api_url_v2,
        "noise_host": credentials.noise_host,
        "access_token_saved_at": int(time.time()),
        # The SDK token is recorded only as the hint gadgets.muse.ai shows.
        "sdk_token_hint": state.sdk_token_hint(sdk_token),
        # The id device_info offered, which the tokens are for.
        "node_id": node_id,
    }
    if credentials.preferred_vm_id:
        record["preferred_vm_id"] = credentials.preferred_vm_id

    def save() -> bool:
        try:
            state.save_json(state.PAIRING_FILE, record, directory)
            if sdk_token:
                state.save_sdk_token(sdk_token, directory)
        except OSError as exc:
            log.warning("couldn't save the pairing (%s)", type(exc).__name__)
            return False
        return True

    if not commit(save):
        raise ProvisionFailed("error_storage")
