# Contributing to RayPacket

Contributions are welcome, especially new inverter register profiles, protocol fixes, and documentation improvements.

## Safety Rule (Read-Only Only)

RayPacket is strictly **read-only**. Pull requests must never introduce Modbus write function codes (such as `0x05`, `0x06`, `0x0F`, or `0x10`) or alter inverter power settings. All register reads must go through `build_modbus_read_request` in `raypacket/protocol.py`, which enforces function codes `0x03` and `0x04`.

## Adding a New Inverter Register Profile

1. Use the built-in **Register Probe** tab in RayPacket against your inverter to verify exact register addresses, signedness, and scaling factors against your inverter's front display.
2. Add a new `InverterProfile` entry in `raypacket/profiles.py` with:
   * `blocks`: contiguous `ReadBlock(start, count, function_code)` ranges (max 125 registers per block)
   * `registers`: `RegisterDef` definitions with accurate `scale`, `offset`, `signed`, `size` (`1` for 16-bit, `2` for 32-bit), and `role`
3. Add a generator branch in `generate_demo_registers` so Demo Mode and unit tests cover your new profile.
4. Run the test suite:
   ```bash
   python -m unittest discover -s tests -v
   ```

## Frontend Development

The web interface lives in `frontend/` (React, TypeScript, Vite, and OpenUI) and compiles into `raypacket/web/` so Python serves it offline with zero runtime dependencies.

```bash
npm install --prefix frontend
npm run dev --prefix frontend     # Dev server on :5173 proxying /api to :8080
npm run build --prefix frontend   # Type-check and compile bundle to raypacket/web/
```

## Pull Request Checklist

* Never commit personal logger serial numbers, local IP addresses, or `data/` files.
* Keep the Python runtime free of external `pip` dependencies.
* Ensure `python -m unittest discover -s tests -v` and `npm run build --prefix frontend` pass cleanly.
