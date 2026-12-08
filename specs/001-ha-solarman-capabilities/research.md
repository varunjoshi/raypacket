# Research: Adopting ha-solarman Capabilities in RayPacket

## Decision 1: JSON Profiles over YAML
- **Decision:** Store community inverter register maps as JSON files under `raypacket/profiles/*.json` instead of YAML.
- **Rationale:** Keeps RayPacket 100% free of third-party Python packages (`PyYAML` is not in stdlib) while delivering the same declarative, contributor-friendly profile structure.
- **Alternatives considered:** Bundling a custom YAML parser (fragile) or adding `PyYAML` (violates zero-dependency constraint).

## Decision 2: Pure-Stdlib Multi-Transport Layer
- **Decision:** Implement `SolarmanV5Client`, `ModbusTcpClient`, and `ModbusRtuOverTcpClient` sharing a common `read_registers(start_register, count, function_code)` and `test_connection()` interface in `raypacket/protocol.py`.
- **Rationale:** Allows direct connection to Waveshare/Elfin RS485-to-TCP gateways and native Modbus TCP inverters in under 100 lines of stdlib `socket` + `struct`, with universal `0x03`/`0x04` read-only enforcement.
- **Alternatives considered:** Using `pymodbus` or `pysolarmanv5` (adds external dependencies).

## Decision 3: Multi-Probe UDP 48899 Discovery
- **Decision:** Send both `WIFIKIT-214028-READ` and `HF-A11ASSISTHREAD` probes during `discover_udp_loggers()`, deduplicating replies by IP while preserving serial numbers if at least one probe returns one.
- **Rationale:** Older Hi-Flying loggers only answer `HF-A11ASSISTHREAD`; newer LSW-3/LSE-3 sticks answer `WIFIKIT-214028-READ`.

## Decision 4: Non-Fatal Optional Blocks and Signature Auto-Detection
- **Decision:** Mark inverter serial-number blocks as `optional: true` in profiles where older firmware might not expose those addresses, and implement signature-register probing in `detect_profile()`.
- **Rationale:** Prevents breaking live power polling on firmware variants while still auto-populating the Inverter SN whenever readable.
