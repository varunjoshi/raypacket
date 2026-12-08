## Summary

Describe what this pull request changes and why.

## Related Issue

Closes #(issue)

## Type of Change

- [ ] Bug fix
- [ ] New feature
- [ ] Inverter JSON profile (`raypacket/profile_defs/`)
- [ ] Documentation / community files

## Safety & Architecture Checklist

- [ ] Strictly read-only Modbus (`0x03` / `0x04` only; no write commands added)
- [ ] Zero third-party Python runtime dependencies added
- [ ] Zero personal data committed (no logger/inverter serial numbers, home IPs, or SQLite `.db` files)
- [ ] Unit tests pass (`python -m unittest discover -s tests -v`)
- [ ] Frontend builds cleanly if UI changed (`npm run build --prefix frontend`)
