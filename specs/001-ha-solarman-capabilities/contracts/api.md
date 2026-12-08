# API Contracts: v1.2.0 Additions

## `POST /api/config`
Accepts optional `transport` (`"solarman_v5" | "modbus_tcp" | "modbus_rtu_tcp"`). Rejects unknown values with HTTP `400`.

## `POST /api/detect-profile`
- **Request body (optional overrides):** `{logger_ip?, logger_port?, logger_serial?, slave_id?, transport?, timeout_seconds?}`
- **Response (`200`):**
  ```json
  {
    "ok": true,
    "matched_profile_id": "deye_sunsynk",
    "matched_profile_name": "Deye / Sunsynk 1-Phase Hybrid",
    "confidence": "high",
    "inverter_sn": "2208151234",
    "reason": "Matched Deye/Sunsynk device signature and valid ASCII serial number.",
    "candidates": []
  }
  ```

## `GET /api/devices`
- `logger.protocol` reflects the active transport label (`Solarman V5 (Modbus RTU)`, `Modbus TCP (Read-Only)`, or `Modbus RTU over TCP (Read-Only)`).
- `inverter.serial_number` reflects configured or auto-decoded hardware Inverter SN.
