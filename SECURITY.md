# Security & Hardware Safety Policy

## Read-Only Guarantee

RayPacket only reads telemetry from solar inverters over your local network. In `raypacket/protocol.py`, `build_modbus_read_request` enforces an allowlist of read-only Modbus RTU function codes (`0x03` Read Holding Registers and `0x04` Read Input Registers) and raises a `ValueError` for any other code.

## Local-Only Privacy Model

* RayPacket makes **zero outbound internet requests** at runtime.
* All settings (`data/config.json`) and telemetry (`data/raypacket.db`) stay on your local machine or Docker volume.
* The server binds to `0.0.0.0:8080` by default for convenience on a private home LAN. Do not expose port `8080` directly to the public internet without a reverse proxy and authentication.

## Reporting a Vulnerability

If you discover a security issue, please open a private security advisory on GitHub or contact the repository maintainer directly rather than posting exploit details publicly.
