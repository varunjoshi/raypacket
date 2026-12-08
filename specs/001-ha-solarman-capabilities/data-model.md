# Data Model: v1.2.0 Multi-Transport and JSON Profiles

## Configuration Additions (`data/config.json`)
- `transport`: `"solarman_v5" | "modbus_tcp" | "modbus_rtu_tcp"` (default `"solarman_v5"`).
- `logger_serial`: Required positive 32-bit int when `transport == "solarman_v5"`, optional (`0`) for `modbus_tcp` and `modbus_rtu_tcp`.
- `inverter_sn`: Auto-populated from decoded `role == "inverter_sn"` ASCII register when currently empty.

## Profile JSON Schema (`raypacket/profiles/*.json`)
- `id`: string unique profile identifier
- `name`: string human display name
- `brand`: string manufacturer
- `description`: string concise hardware scope
- `default_function_code`: int (`3` or `4`)
- `supports_meter`: bool
- `max_block_span`: int (default `60`)
- `blocks`: optional explicit list of `{start, count, function_code, optional?}` (when omitted, coalesced automatically from `registers`)
- `registers`: list of `{key, label, address, unit?, scale?, offset?, signed?, size?, data_type?, low_word_first?, group?, role?, enum_map?, bitmask_map?, function_code?, optional?}`
  - `data_type`: `"uint16" | "int16" | "uint32" | "int32" | "ascii" | "bitmask"`
  - `role`: supports `"inverter_sn"` in addition to existing power/energy/grid/state roles.
