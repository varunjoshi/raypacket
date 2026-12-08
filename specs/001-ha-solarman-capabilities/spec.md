# Feature Specification: Multi-Transport, Expanded JSON Profiles, Auto-Detection, and Multi-Probe Discovery

**Feature ID:** `001-ha-solarman-capabilities`  
**Status:** Approved for Implementation  
**Target Version:** RayPacket `v1.2.0`

## Summary
Adopt high-value, strictly read-only capabilities inspired by `davidrapan/ha-solarman` (MIT) into RayPacket while preserving RayPacket's standalone architecture, zero third-party Python dependencies, and strict read-only protocol safety.

## Requirements
1. **FR-001 Multi-Probe UDP Discovery**: Broadcast both `WIFIKIT-214028-READ` and `HF-A11ASSISTHREAD` on UDP port `48899` to discover both newer Solarman V5 sticks and older/rebranded Hi-Flying loggers.
2. **FR-002 Multiple Read-Only Local Transports**: Support `solarman_v5` (TCP 8899), `modbus_tcp` (MBAP TCP 502), and `modbus_rtu_tcp` (raw RTU over TCP bridge) while strictly enforcing Modbus read-only function codes `0x03` and `0x04` across all transports.
3. **FR-003 JSON Community Inverter Profiles**: Externalize inverter definitions into `raypacket/profiles/*.json` loaded with Python stdlib `json`, expanding support to Sofar KTL-X/G3, Sofar HYD Hybrid, Deye/Sunsynk 1-Phase Hybrid, Deye/Sunsynk 3-Phase Hybrid, Solis Hybrid, Growatt MIN/TL-X, Afore, and Generic Solarman.
4. **FR-004 Richer Register Decoding and Request Coalescing**: Support `uint16`, `int16`, `uint32`, `int32` (high/low word order), `ascii` string decoding (for hardware Inverter SN), `bitmask` fault flags, optional non-fatal blocks, and automatic contiguous block coalescing.
5. **FR-005 Automatic Profile & Inverter SN Detection**: Provide `POST /api/detect-profile` and a Hardware Setup UI action that probes signature registers to identify the inverter profile and auto-populate the hardware Inverter SN. Auto-persist detected Inverter SN during normal polling when unconfigured.
6. **FR-006 Attribution & Hygiene**: Include a `NOTICE` file attributing `davidrapan/ha-solarman` (MIT License) and update documentation and tests.

## Constraints
- Strictly read-only: reject any Modbus function code other than `0x03` and `0x04`.
- Zero third-party Python runtime dependencies (stdlib only).
- Backwards-compatible with existing `data/config.json` and `data/raypacket.db`.
