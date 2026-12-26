"""Network state for BLE setup: whether the PC is online.

Mirrors the Linux SDK's ``pair._SystemNetwork``: ``get_device_info`` and
``wifi_scan`` read the cached answer (the app gives up on ``get_device_info``
after about 3 s), while provisioning checks live on its own thread.
"""

from __future__ import annotations

import http.client
import ssl
import threading

PROBE_HOST = "api.muse.ai"
PROBE_TIMEOUT_S = 3.0
PROBE_REFRESH_S = 10.0


def is_online(host: str = PROBE_HOST, timeout: float = PROBE_TIMEOUT_S) -> bool:
    """True when an HTTPS request to the Muse API host succeeds."""
    try:
        conn = http.client.HTTPSConnection(
            host, 443, timeout=timeout, context=ssl.create_default_context()
        )
        try:
            conn.request("HEAD", "/")
            resp = conn.getresponse()
            resp.read()
            return resp.status < 500
        finally:
            conn.close()
    except OSError:
        return False


def current_connection_entry() -> dict:
    """The one network setup offers: the connection this PC already has."""
    return {"ssid": "Use current connection", "rssi": -40, "secure": False}


class SystemNetwork:
    """Cached online state, refreshed on a background thread."""

    def __init__(
        self,
        probe=None,
        refresh_s: float = PROBE_REFRESH_S,
    ) -> None:
        self._probe = probe or (lambda: is_online())
        self._refresh_s = refresh_s
        self._online = False
        self._stopped = threading.Event()

    def start(self, wait_s: float) -> None:
        """Start probing, and wait at most ``wait_s`` for the first answer."""
        answered = threading.Event()
        threading.Thread(
            target=self._run, args=(answered,), name="network-probe", daemon=True
        ).start()
        answered.wait(wait_s)

    def stop(self) -> None:
        self._stopped.set()

    def _run(self, answered: threading.Event) -> None:
        self._online = self._probe()
        answered.set()
        while not self._stopped.wait(self._refresh_s):
            self._online = self._probe()

    def is_online(self) -> bool:
        online = self._probe()
        self._online = online
        return online

    def cached_online(self) -> bool:
        return self._online

    current_connection_entry = staticmethod(current_connection_entry)
