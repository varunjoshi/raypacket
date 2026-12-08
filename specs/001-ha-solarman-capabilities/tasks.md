# Tasks: Multi-Transport, JSON Profiles, Auto-Detection, and Multi-Probe Discovery

## Phase 1: Setup & Ignore Hygiene
- [X] T001 Add `.specify/` and `.agents/` to `.gitignore` and create `NOTICE` file attributing `davidrapan/ha-solarman` (MIT).

## Phase 2: Protocol & Discovery (`raypacket/protocol.py`)
- [X] T002 Add multi-probe UDP 48899 discovery (`WIFIKIT-214028-READ` + `HF-A11ASSISTHREAD`) and resilient response parser.
- [X] T003 Add strictly read-only `ModbusTcpClient`, `ModbusRtuOverTcpClient`, MBAP/RTU helpers, and `create_inverter_client()` factory.

## Phase 3: JSON Profiles, Rich Decoding & Auto-Detection (`raypacket/profile_defs/`, `raypacket/profiles.py`)
- [X] T004 Create 8 JSON inverter profiles under `raypacket/profile_defs/` (`sofar_ktlx`, `sofar_hyd`, `deye_sunsynk`, `deye_sunsynk_3p`, `solis_hybrid`, `growatt_min_spf`, `afore_bnr`, `generic_solarman`).
- [X] T005 Upgrade `raypacket/profiles.py` to load JSON profiles, coalesce register blocks, decode `ascii` and `bitmask` registers, generate demo data for all profiles, and run `detect_profile_from_client()`.

## Phase 4: Backend Integration (`storage.py`, `poller.py`, `server.py`, `__init__.py`)
- [X] T006 Add `transport` config support in `raypacket/storage.py` and bump version to `1.2.0` in `raypacket/__init__.py`.
- [X] T007 Update `raypacket/poller.py` to use `create_inverter_client()`, tolerate optional register blocks, auto-save decoded `inverter_sn`, and expose `detect_profile()`.
- [X] T008 Wire `POST /api/detect-profile`, multi-transport `/api/test-connection`, and updated `/api/devices` in `raypacket/server.py`.

## Phase 5: Frontend UI & Docs (`frontend/`, `README.md`)
- [X] T009 Update `frontend/src/types.ts` and `frontend/src/App.tsx` with Transport selector, `Auto-Detect Inverter` action, and updated Devices & Setup copy.
- [X] T010 Update `README.md` with new profiles, transports, discovery probes, and attribution.

## Phase 6: Tests & Verification
- [X] T011 Expand `tests/test_raypacket.py` to test Modbus TCP, Modbus RTU-over-TCP, read-only guards, UDP multi-probe parsing, JSON profile loader, ASCII/bitmask decoding, block coalescing, and `/api/detect-profile`.
- [X] T012 Run `npm run build --prefix frontend`, run `unittest discover -s tests -v`, and verify rendered UI and API endpoints.
