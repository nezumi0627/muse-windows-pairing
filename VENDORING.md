# Vendoring

The pairing protocol and BLE setup logic are copied from the Muse Gadget
SDK (Apache-2.0), because reimplementing them would risk diverging from the
phone app. Only the transport (Linux D-Bus/BlueZ) and the CLI are new.

License note: this project is MIT-licensed (see `LICENSE`), but the five
files below stay under the Apache License 2.0. Their full text is in
`LICENSE-APACHE-2.0`, and each file keeps its original Apache header.

## Origin

- Repository: `facebookincubator/muse-gadget-sdk`
- Commit: `1c26f96` ("linux: discard unfinished H.264 units at RTP timestamp
  changes (#943)")
- Directory: `linux/src/musegadget/`

## Copied files

| File | Change |
| --- | --- |
| `pairing.py` | none (byte-identical) |
| `ble_framing.py` | none (byte-identical) |
| `ble_setup.py` | import lines only: `musegadget.*` → `muse_windows_pairing._vendor.*` |
| `identity.py` | import line only: `from musegadget import config` → `from muse_windows_pairing import state as config` |
| `server_hosts.py` | import line only (same as above) |

SHA-256 of the originals, for re-verification:

- `pairing.py` `529309cb3c72c3f1c7ba6791243019511129d620c7020f19b6b5fb254c6b14f5`
- `ble_framing.py` `b788a4f1f5362a9dae2d2718f976f27d52508924015cb0c46e09be5efc780222`

## Not copied (reimplemented for Windows)

- `ble_server.py` (BlueZ D-Bus GATT server) → `bumble_transport.py`
  (Bumble GATT server on a USB dongle)
- `pair.py` (Linux pairing entry point) → `cli.py`
- `config.py` (Linux paths, `~/.config/musegadget`) → `state.py`
  (`%LOCALAPPDATA%\MuseGadgetPair`)
- `network.py` (NetworkManager) → `network.py` (HTTPS probe)
- `tls.py` (system trust store) → not needed: provisioning only calls the
  public `https://api.muse.ai` with the system CA bundle.
- `cli.py` / `service.py` (Linux service) → `cli.py` (no Windows service;
  run `pair` by hand)

## Updating

To re-vendor after an upstream change:

1. Copy the five files above again.
2. Re-apply the import rewrites (the only intended diffs).
3. Run the test suite; `tests/test_pairing_vectors.py` replays the SDK's
   published vectors, and `tests/test_setup_flow.py` drives the controller
   with a fake phone.
