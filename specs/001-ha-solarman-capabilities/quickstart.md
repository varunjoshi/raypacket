# Quickstart Validation Guide

1. **Run unit tests:**
   ```powershell
   python -m unittest discover -s tests -v
   ```
   Verify all protocol (V5, Modbus TCP, Modbus RTU over TCP, read-only guards, multi-probe UDP parsing), JSON profile loading, ASCII SN decoding, request coalescing, and `/api/detect-profile` endpoint tests pass.
2. **Build frontend:**
   ```powershell
   npm run build --prefix frontend
   ```
   Verify zero TypeScript or Vite errors.
3. **Verify live UI in Demo Mode:**
   - Open Hardware Setup, confirm Transport selector (`Solarman V5`, `Modbus TCP`, `Modbus RTU over TCP`), expanded profile list (8 profiles), and `Auto-Detect Inverter` button.
   - Verify Devices tab displays transport protocol and Inverter SN cleanly.
