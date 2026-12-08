# Implementation Plan: Multi-Transport, JSON Profiles, Auto-Detection, and Multi-Probe Discovery

**Branch:** `main` | **Feature:** `001-ha-solarman-capabilities` | **Date:** 2026-12-09

## Technical Context
- **Backend:** Python 3.10+ standard library only (`socket`, `struct`, `json`, `sqlite3`, `http.server`).
- **Frontend:** React 19, TypeScript, Vite, `@openuidev/react-ui`.
- **Safety Gate:** Strict read-only Modbus function codes (`0x03`, `0x04`) enforced across all transports.

## Architecture & File Changes
1. `raypacket/protocol.py`:
   - Multi-probe UDP 48899 discovery (`WIFIKIT-214028-READ` + `HF-A11ASSISTHREAD`).
   - Add `build_modbus_tcp_request`, `unwrap_modbus_tcp_reply`, `unwrap_modbus_rtu_reply`.
   - Add `ModbusTcpClient`, `ModbusRtuOverTcpClient`, and `create_inverter_client` factory.
2. `raypacket/profiles/*.json` + `raypacket/profiles.py`:
   - Ship 8 JSON profiles: `sofar_ktlx`, `sofar_hyd`, `deye_sunsynk`, `deye_sunsynk_3p`, `solis_hybrid`, `growatt_min_spf`, `afore_bnr`, `generic_solarman`.
   - Support `ascii` string decoding (`inverter_sn`), `bitmask` decoding, `optional` read blocks, and `coalesce_read_blocks()`.
   - Add `detect_profile_from_client()` signature matcher.
3. `raypacket/storage.py`, `raypacket/poller.py`, `raypacket/server.py`, `raypacket/__init__.py`:
   - Add `transport` config field and validation.
   - Allow `is_configured()` without `logger_serial` for `modbus_tcp` and `modbus_rtu_tcp`.
   - Handle optional read blocks gracefully without failing a poll cycle.
   - Auto-fill `config.inverter_sn` when decoded from hardware registers.
   - Expose `POST /api/detect-profile` and update `GET /api/devices` protocol display.
4. `frontend/src/types.ts` & `frontend/src/App.tsx`:
   - Add Transport selector and `Auto-Detect Inverter` button in Hardware Setup.
   - Display transport details clearly in Devices.
5. `tests/test_raypacket.py`, `NOTICE`, `README.md`:
   - Comprehensive tests for all new protocol transports, JSON profiles, ASCII/bitmask decoding, block coalescing, and `/api/detect-profile`.
   - Add MIT attribution `NOTICE` for `davidrapan/ha-solarman`.
