"""JSON-driven inverter register profiles, request coalescing, power-flow decoding, and auto-detection."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol as TypingProtocol

from .protocol import ALLOWED_FUNCTION_CODES, ProtocolError, ReadBlockResult


PROFILE_DEFS_DIR = Path(__file__).parent / "profile_defs"


@dataclass(frozen=True)
class RegisterDef:
    key: str
    label: str
    address: int
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    signed: bool = False
    size: int = 1  # 1 = 16-bit, 2 = 32-bit, N = ASCII word count
    data_type: str = "number"  # number | uint16 | int16 | uint32 | int32 | ascii | bitmask
    low_word_first: bool = False
    group: str = "general"  # generation | pv | grid | battery | status
    role: str = ""
    function_code: int | None = None
    optional: bool = False
    enum_map: dict[int, str] | None = None
    bitmask_map: dict[int, str] | None = None


@dataclass(frozen=True)
class ReadBlock:
    start: int
    count: int
    function_code: int = 0x03
    optional: bool = False


@dataclass(frozen=True)
class InverterProfile:
    id: str
    name: str
    brand: str
    description: str
    default_function_code: int
    supports_meter: bool
    blocks: tuple[ReadBlock, ...]
    registers: tuple[RegisterDef, ...]
    order: int = 50


def coalesce_read_blocks(
    registers: tuple[RegisterDef, ...] | list[RegisterDef],
    default_function_code: int = 0x03,
    max_gap: int = 16,
    max_span: int = 60,
) -> tuple[ReadBlock, ...]:
    """Merge nearby register definitions into minimal contiguous read-only Modbus blocks."""
    grouped: dict[tuple[int, bool], list[tuple[int, int]]] = {}
    for reg in registers:
        fc = reg.function_code if reg.function_code in ALLOWED_FUNCTION_CODES else default_function_code
        key = (fc, bool(reg.optional))
        start = int(reg.address)
        end = start + max(1, int(reg.size)) - 1
        grouped.setdefault(key, []).append((start, end))

    blocks: list[ReadBlock] = []
    for (fc, optional), spans in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        spans.sort(key=lambda s: s[0])
        cur_start, cur_end = spans[0]
        for start, end in spans[1:]:
            merged_end = max(cur_end, end)
            gap = start - cur_end - 1
            new_span = merged_end - cur_start + 1
            if gap <= max_gap and new_span <= max_span:
                cur_end = merged_end
            else:
                blocks.append(
                    ReadBlock(
                        start=cur_start,
                        count=cur_end - cur_start + 1,
                        function_code=fc,
                        optional=optional,
                    )
                )
                cur_start, cur_end = start, end
        blocks.append(
            ReadBlock(
                start=cur_start,
                count=cur_end - cur_start + 1,
                function_code=fc,
                optional=optional,
            )
        )
    return tuple(blocks)


def _parse_int_map(raw: object) -> dict[int, str] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[int, str] = {}
    for k, v in raw.items():
        try:
            out[int(str(k), 0)] = str(v)
        except ValueError:
            continue
    return out or None


def _load_profile_file(path: Path) -> InverterProfile:
    data = json.loads(path.read_text(encoding="utf-8"))
    default_fc = int(data.get("default_function_code", 0x03))
    if default_fc not in ALLOWED_FUNCTION_CODES:
        raise ValueError(f"Profile {path.name} uses disallowed function code {default_fc}.")

    reg_list: list[RegisterDef] = []
    for item in data.get("registers", []):
        dtype = str(item.get("data_type", "number")).strip().lower()
        signed = bool(item.get("signed", dtype in ("int16", "int32")))
        size = int(item.get("size", 2 if dtype in ("uint32", "int32") else 1))
        reg_fc_raw = item.get("function_code")
        reg_fc = int(reg_fc_raw) if reg_fc_raw is not None else None
        reg_list.append(
            RegisterDef(
                key=str(item["key"]),
                label=str(item["label"]),
                address=int(item["address"]),
                unit=str(item.get("unit", "")),
                scale=float(item.get("scale", 1.0)),
                offset=float(item.get("offset", 0.0)),
                signed=signed,
                size=size,
                data_type=dtype,
                low_word_first=bool(item.get("low_word_first", False)),
                group=str(item.get("group", "general")),
                role=str(item.get("role", "")),
                function_code=reg_fc,
                optional=bool(item.get("optional", False)),
                enum_map=_parse_int_map(item.get("enum_map")),
                bitmask_map=_parse_int_map(item.get("bitmask_map")),
            )
        )
    registers = tuple(reg_list)

    raw_blocks = data.get("blocks")
    if isinstance(raw_blocks, list) and raw_blocks:
        blocks = tuple(
            ReadBlock(
                start=int(b["start"]),
                count=int(b["count"]),
                function_code=int(b.get("function_code", default_fc)),
                optional=bool(b.get("optional", False)),
            )
            for b in raw_blocks
        )
    else:
        max_span = int(data.get("max_block_span", 60))
        blocks = coalesce_read_blocks(registers, default_function_code=default_fc, max_span=max_span)

    for b in blocks:
        if b.function_code not in ALLOWED_FUNCTION_CODES:
            raise ValueError(f"Profile {path.name} block uses disallowed function code {b.function_code}.")

    return InverterProfile(
        id=str(data["id"]),
        name=str(data["name"]),
        brand=str(data.get("brand", "Universal")),
        description=str(data.get("description", "")),
        default_function_code=default_fc,
        supports_meter=bool(data.get("supports_meter", False)),
        blocks=blocks,
        registers=registers,
        order=int(data.get("order", 50)),
    )


def load_profiles(defs_dir: Path | None = None) -> dict[str, InverterProfile]:
    """Load all JSON inverter definitions from raypacket/profile_defs/."""
    directory = defs_dir or PROFILE_DEFS_DIR
    loaded: list[InverterProfile] = []
    if directory.is_dir():
        for json_file in sorted(directory.glob("*.json")):
            loaded.append(_load_profile_file(json_file))
    loaded.sort(key=lambda p: (p.order, p.name.lower()))
    return {p.id: p for p in loaded}


PROFILES: dict[str, InverterProfile] = load_profiles()


def list_profiles() -> list[dict[str, object]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "brand": p.brand,
            "description": p.description,
            "default_function_code": f"0x{p.default_function_code:02x}",
            "supports_meter": p.supports_meter,
            "register_count": len(p.registers),
        }
        for p in PROFILES.values()
    ]


def get_profile(profile_id: str) -> InverterProfile:
    if profile_id not in PROFILES:
        return PROFILES["sofar_ktlx"]
    return PROFILES[profile_id]


def _to_signed_16(val: int) -> int:
    return val - 0x10000 if val >= 0x8000 else val


def _to_signed_32(val: int) -> int:
    return val - 0x100000000 if val >= 0x80000000 else val


def encode_ascii_registers(text: str, word_count: int) -> list[int]:
    """Encode an ASCII string into big-endian 16-bit Modbus register words."""
    raw = text.encode("ascii", errors="ignore")[: word_count * 2]
    raw = raw.ljust(word_count * 2, b"\x00")
    return [(raw[i] << 8) | raw[i + 1] for i in range(0, len(raw), 2)]


def decode_ascii_registers(raw_registers: dict[int, int], start_address: int, word_count: int) -> str:
    """Decode contiguous big-endian 16-bit Modbus registers into a clean printable ASCII string."""
    buf = bytearray()
    for offset in range(word_count):
        if (start_address + offset) not in raw_registers:
            return ""
        word = raw_registers[start_address + offset] & 0xFFFF
        hi = (word >> 8) & 0xFF
        lo = word & 0xFF
        for b in (hi, lo):
            if 32 <= b <= 126:
                buf.append(b)
    cleaned = buf.decode("ascii", errors="ignore").strip()
    # Reject strings made purely of spaces, zeros, or repeated 0xFF/delimiters
    alnum = "".join(ch for ch in cleaned if ch.isalnum())
    if len(alnum) < 4 or set(alnum) == {"0"}:
        return ""
    return cleaned


def decode_bitmask(raw_int: int, bitmask_map: dict[int, str] | None) -> str:
    """Decode bitfield register into human-readable active flags."""
    if raw_int == 0:
        return "None"
    if not bitmask_map:
        return f"0x{raw_int:04X}"
    active = [label for bit, label in sorted(bitmask_map.items()) if raw_int & (1 << bit)]
    return ", ".join(active) if active else f"0x{raw_int:04X}"


def decode_profile_registers(
    profile: InverterProfile,
    raw_registers: dict[int, int],
    simulated_flow: dict[str, float] | None = None,
) -> dict[str, object]:
    """Decode raw address->u16 words into normalized electrical, identity, and power-flow summary."""
    metrics: list[dict[str, object]] = []
    summary: dict[str, object] = {
        "power_w": 0.0,
        "dc_power_w": 0.0,
        "pv1_w": 0.0,
        "pv2_w": 0.0,
        "pv1_v": 0.0,
        "pv1_a": 0.0,
        "pv2_v": 0.0,
        "pv2_a": 0.0,
        "efficiency_pct": 0.0,
        "load_w": 0.0,
        "feed_in_w": 0.0,
        "purchase_w": 0.0,
        "daily_kwh": 0.0,
        "daily_purchase_kwh": 0.0,
        "daily_feed_in_kwh": 0.0,
        "daily_consumption_kwh": 0.0,
        "total_kwh": 0.0,
        "grid_v": 0.0,
        "grid_hz": 0.0,
        "grid_a": 0.0,
        "temp_c": 0.0,
        "state": "Online",
        "has_meter": profile.supports_meter,
        "inverter_sn": "",
    }

    grid_signed_w: float | None = None
    seen_roles: set[str] = set()

    for reg in profile.registers:
        if reg.address not in raw_registers:
            continue

        if reg.data_type == "ascii":
            text_val = decode_ascii_registers(raw_registers, reg.address, reg.size)
            if not text_val:
                continue
            metrics.append(
                {
                    "key": reg.key,
                    "label": reg.label,
                    "address": f"0x{reg.address:04X}",
                    "value": text_val,
                    "unit": "",
                    "group": reg.group,
                    "raw": raw_registers[reg.address],
                }
            )
            if reg.role == "inverter_sn":
                summary["inverter_sn"] = text_val
            continue

        if reg.size == 2:
            if (reg.address + 1) not in raw_registers:
                continue
            w1 = raw_registers[reg.address]
            w2 = raw_registers[reg.address + 1]
            raw_int = ((w2 << 16) | w1) if reg.low_word_first else ((w1 << 16) | w2)
            if reg.signed:
                raw_int = _to_signed_32(raw_int)
        else:
            raw_int = raw_registers[reg.address]
            if reg.signed:
                raw_int = _to_signed_16(raw_int)

        if reg.data_type == "bitmask":
            display_val: object = decode_bitmask(raw_int, reg.bitmask_map)
        elif reg.enum_map is not None:
            display_val = reg.enum_map.get(raw_int, f"Code {raw_int}")
        else:
            display_val = round(raw_int * reg.scale + reg.offset, 2)

        metrics.append(
            {
                "key": reg.key,
                "label": reg.label,
                "address": f"0x{reg.address:04X}",
                "value": display_val,
                "unit": reg.unit,
                "group": reg.group,
                "raw": raw_int,
            }
        )

        if reg.role:
            seen_roles.add(reg.role)

        if reg.role == "state":
            summary["state"] = str(display_val)
        elif reg.role == "grid_power_w" and isinstance(display_val, (int, float)):
            grid_signed_w = float(display_val)
        elif reg.role in summary and isinstance(display_val, (int, float)):
            summary[reg.role] = float(display_val)

    # Derive PV string power from V * A ONLY if the profile lacks dedicated PV power registers
    if "pv1_w" not in seen_roles and float(summary["pv1_v"]) > 0 and float(summary["pv1_a"]) > 0:
        summary["pv1_w"] = round(float(summary["pv1_v"]) * float(summary["pv1_a"]), 1)
    if "pv2_w" not in seen_roles and float(summary["pv2_v"]) > 0 and float(summary["pv2_a"]) > 0:
        summary["pv2_w"] = round(float(summary["pv2_v"]) * float(summary["pv2_a"]), 1)

    dc_total = round(float(summary["pv1_w"]) + float(summary["pv2_w"]), 1)
    summary["dc_power_w"] = dc_total

    if profile.id == "deye_sunsynk":
        summary["power_w"] = round(dc_total * 0.968, 1)

    ac_w = float(summary["power_w"])
    if dc_total >= 50.0 and ac_w >= 0.0:
        summary["efficiency_pct"] = round(min(99.9, (ac_w / dc_total) * 100.0), 2)
    else:
        summary["efficiency_pct"] = 0.0

    # Bidirectional grid flow split (+ = Purchasing from grid, - = Feeding into grid)
    if grid_signed_w is not None:
        summary["purchase_w"] = round(max(0.0, grid_signed_w), 1)
        summary["feed_in_w"] = round(max(0.0, -grid_signed_w), 1)
        summary["load_w"] = round(max(0.0, float(summary["load_w"])), 1)
    elif simulated_flow is not None:
        # In Demo Mode, populate complete 4-way flow so every view and report can be explored offline
        summary["has_meter"] = True
        summary["load_w"] = round(simulated_flow["load_w"], 1)
        summary["feed_in_w"] = round(simulated_flow["feed_in_w"], 1)
        summary["purchase_w"] = round(simulated_flow["purchase_w"], 1)
        summary["daily_purchase_kwh"] = round(simulated_flow["daily_purchase_kwh"], 2)
        summary["daily_feed_in_kwh"] = round(simulated_flow["daily_feed_in_kwh"], 2)
        summary["daily_consumption_kwh"] = round(simulated_flow["daily_consumption_kwh"], 2)

    return {"summary": summary, "metrics": metrics}


class _ReadableClient(TypingProtocol):
    def read_registers(self, start_register: int, count: int, function_code: int = 0x03) -> ReadBlockResult:
        ...


def _safe_read(
    client: _ReadableClient,
    start: int,
    count: int,
    fc: int,
) -> dict[int, int] | None:
    try:
        return client.read_registers(start, count, function_code=fc).registers
    except (ProtocolError, OSError, ValueError):
        return None


def _plausible_grid(voltage: float, freq: float) -> bool:
    return (80.0 <= voltage <= 480.0) or (45.0 <= freq <= 65.0)


def detect_profile_from_client(client: _ReadableClient) -> dict[str, object]:
    """Probe read-only signature registers to identify the inverter profile and Inverter SN."""
    candidates: list[dict[str, object]] = []

    # 1. Probe Holding 0x0000 (covers Deye/Sunsynk, Sofar KTL-X, Afore)
    h0 = _safe_read(client, 0x0000, 28, 0x03)
    if h0:
        deye_sn = decode_ascii_registers(h0, 3, 5)
        dev_type = h0.get(0, 0)
        if deye_sn and len(deye_sn) >= 8 and dev_type in (0x0002, 0x0003, 0x0004, 0x0005, 0x0500, 0x0300):
            is_3p = dev_type in (0x0005, 0x0500)
            pid = "deye_sunsynk_3p" if is_3p else "deye_sunsynk"
            candidates.append(
                {
                    "profile_id": pid,
                    "score": 95,
                    "inverter_sn": deye_sn,
                    "reason": f"Matched Deye/Sunsynk device code 0x{dev_type:04X} and ASCII serial {deye_sn}.",
                }
            )
        else:
            state = h0.get(0, 99)
            hz = h0.get(14, 0) * 0.01
            volt = h0.get(15, 0) * 0.1
            if state <= 4 and _plausible_grid(volt, hz):
                sofar_sn_regs = _safe_read(client, 8194, 7, 0x03) or {}
                sofar_sn = decode_ascii_registers(sofar_sn_regs, 8194, 7)
                candidates.append(
                    {
                        "profile_id": "sofar_ktlx",
                        "score": 88 if sofar_sn else 78,
                        "inverter_sn": sofar_sn,
                        "reason": f"Matched Sofar KTL-X holding registers (grid {volt:.1f} V / {hz:.2f} Hz).",
                    }
                )
                candidates.append(
                    {
                        "profile_id": "afore_bnr",
                        "score": 60,
                        "inverter_sn": "",
                        "reason": "Compatible holding layout at 0x0000-0x001B.",
                    }
                )

    # 2. Probe Sofar HYD (Holding 0x0404 / 1028 + 1156)
    hyd_grid = _safe_read(client, 1156, 12, 0x03)
    if hyd_grid:
        hz = hyd_grid.get(1156, 0) * 0.01
        volt = hyd_grid.get(1165, 0) * 0.1
        if _plausible_grid(volt, hz):
            hyd_sn_regs = _safe_read(client, 1093, 7, 0x03) or {}
            hyd_sn = decode_ascii_registers(hyd_sn_regs, 1093, 7)
            candidates.append(
                {
                    "profile_id": "sofar_hyd",
                    "score": 92 if hyd_sn else 82,
                    "inverter_sn": hyd_sn,
                    "reason": f"Matched Sofar HYD hybrid map (grid {volt:.1f} V / {hz:.2f} Hz).",
                }
            )

    # 3. Probe Solis Hybrid (Input 0x04 at 33073..33096)
    solis_regs = _safe_read(client, 33073, 24, 0x04)
    if solis_regs:
        volt = solis_regs.get(33073, 0) * 0.1
        hz = solis_regs.get(33094, 0) * 0.01
        if _plausible_grid(volt, hz):
            solis_sn_regs = _safe_read(client, 33004, 8, 0x04) or {}
            solis_sn = decode_ascii_registers(solis_sn_regs, 33004, 8)
            candidates.append(
                {
                    "profile_id": "solis_hybrid",
                    "score": 93 if solis_sn else 84,
                    "inverter_sn": solis_sn,
                    "reason": f"Matched Solis 0x04 input registers (grid {volt:.1f} V / {hz:.2f} Hz).",
                }
            )

    # 4. Probe Growatt MIN / TL-X (Input 0x04 at 0x0000..0x0027)
    growatt_regs = _safe_read(client, 0, 40, 0x04)
    if growatt_regs:
        state = growatt_regs.get(0, 99)
        hz = growatt_regs.get(37, 0) * 0.01
        volt = growatt_regs.get(38, 0) * 0.1
        if state <= 3 and _plausible_grid(volt, hz):
            candidates.append(
                {
                    "profile_id": "growatt_min_spf",
                    "score": 85,
                    "inverter_sn": "",
                    "reason": f"Matched Growatt 0x04 input registers (grid {volt:.1f} V / {hz:.2f} Hz).",
                }
            )

    candidates.sort(key=lambda c: int(c["score"]), reverse=True)
    if candidates:
        best = candidates[0]
        prof = get_profile(str(best["profile_id"]))
        score = int(best["score"])
        confidence = "high" if score >= 88 else ("medium" if score >= 75 else "low")
        return {
            "ok": True,
            "matched_profile_id": prof.id,
            "matched_profile_name": prof.name,
            "confidence": confidence,
            "inverter_sn": str(best.get("inverter_sn", "")),
            "reason": str(best["reason"]),
            "candidates": candidates,
        }

    fallback = get_profile("generic_solarman")
    return {
        "ok": True,
        "matched_profile_id": fallback.id,
        "matched_profile_name": fallback.name,
        "confidence": "low",
        "inverter_sn": "",
        "reason": "No brand signature matched cleanly. Falling back to Generic Solarman; use Register Probe to inspect addresses.",
        "candidates": [],
    }


def compute_demo_flow(ac_w: float, daily_prod_kwh: float, hour_float: float) -> dict[str, float]:
    """Compute realistic residential load, grid feed-in, and grid purchase from solar output."""
    morning = 750.0 * math.exp(-((hour_float - 8.2) ** 2) / 4.5)
    evening = 1450.0 * math.exp(-((hour_float - 20.0) ** 2) / 6.0)
    midday = 500.0 * math.exp(-((hour_float - 13.5) ** 2) / 8.0)
    load_w = max(320.0, 820.0 + morning + midday + evening + random.uniform(-90.0, 90.0))

    net_w = ac_w - load_w
    feed_in_w = max(0.0, net_w)
    purchase_w = max(0.0, -net_w)

    day_frac = max(0.05, min(1.0, hour_float / 24.0))
    daily_consumption = round(18.5 * day_frac + random.uniform(-0.3, 0.3), 2)
    self_consumed = min(daily_prod_kwh * 0.42, daily_consumption * 0.65)
    daily_feed_in = round(max(0.0, daily_prod_kwh - self_consumed), 2)
    daily_purchase = round(max(0.0, daily_consumption - self_consumed), 2)

    return {
        "load_w": round(load_w, 1),
        "feed_in_w": round(feed_in_w, 1),
        "purchase_w": round(purchase_w, 1),
        "daily_purchase_kwh": daily_purchase,
        "daily_feed_in_kwh": daily_feed_in,
        "daily_consumption_kwh": max(0.2, daily_consumption),
    }


def generate_demo_registers(
    profile_id: str,
    solar_factor: float | None = None,
    day_index: int = 0,
) -> dict[int, int]:
    """Generate realistic solar curve register values for Demo Mode across all supported profiles."""
    if solar_factor is None:
        now = datetime.now()
        phase = (now.minute * 60 + now.second) / 3600.0 * math.pi
        base = 0.42 + 0.52 * abs(math.sin(phase * 3.0))
        factor = max(0.08, min(0.97, base + random.uniform(-0.025, 0.025)))
    else:
        factor = max(0.0, min(1.0, solar_factor))

    pv1_v = int(round((335 + 48 * factor) * 10)) if factor > 0.01 else 0
    pv1_i = int(round((10.4 * factor) * 100)) if factor > 0.01 else 0
    pv2_v = int(round((328 + 44 * factor) * 10)) if factor > 0.01 else 0
    pv2_i = int(round((9.6 * factor) * 100)) if factor > 0.01 else 0
    pv1_w = int(round((pv1_v / 10.0) * (pv1_i / 100.0)))
    pv2_w = int(round((pv2_v / 10.0) * (pv2_i / 100.0)))
    eff = 0.962 + 0.014 * math.sin(factor * math.pi)
    ac_w = int(round((pv1_w + pv2_w) * eff))
    grid_v = int(round((231.8 + random.uniform(-1.9, 2.2)) * 10))
    grid_hz = int(round((50.0 + random.uniform(-0.04, 0.04)) * 100))
    daily_kwh_100 = int(round((10.5 + factor * 18.5) * 100))
    total_kwh = max(100, 5140 - day_index * 22 + int(factor * 18))
    temp_c = int(round(28 + 20 * factor + random.uniform(-0.5, 0.5)))

    if profile_id == "deye_sunsynk":
        flow = compute_demo_flow(float(ac_w), daily_kwh_100 / 100.0, datetime.now().hour + 0.5)
        signed_grid = int(round(flow["purchase_w"] - flow["feed_in_w"]))
        regs = {
            0x0000: 0x0003,
            0x004C: int(round(flow["daily_purchase_kwh"] * 10)),
            0x004D: int(round(flow["daily_feed_in_kwh"] * 10)),
            0x0054: int(round(flow["daily_consumption_kwh"] * 10)),
            0x005A: int(round((temp_c + 100.0) * 10)),
            0x0060: (total_kwh * 10) & 0xFFFF,
            0x0061: ((total_kwh * 10) >> 16) & 0xFFFF,
            0x006C: int(round(daily_kwh_100 / 10.0)),
            0x0096: grid_v,
            0x00A9: signed_grid & 0xFFFF,
            0x00B2: int(round(flow["load_w"])),
            0x00B6: int(68 + factor * 26),
            0x00B7: 5320,
            0x00BA: pv1_w,
            0x00BB: pv2_w,
            0x00BE: (-(int(ac_w * 0.25))) & 0xFFFF,
            0x00C0: grid_hz,
        }
        for i, word in enumerate(encode_ascii_registers("DY2208DEMO", 5)):
            regs[3 + i] = word
        return regs

    if profile_id == "deye_sunsynk_3p":
        flow = compute_demo_flow(float(ac_w), daily_kwh_100 / 100.0, datetime.now().hour + 0.5)
        signed_grid = int(round(flow["purchase_w"] - flow["feed_in_w"]))
        regs = {
            0: 0x0005,
            500: 2 if factor > 0.02 else 0,
            520: int(round(flow["daily_purchase_kwh"] * 10)),
            521: int(round(flow["daily_feed_in_kwh"] * 10)),
            526: int(round(flow["daily_consumption_kwh"] * 10)),
            529: int(round(daily_kwh_100 / 10.0)),
            534: (total_kwh * 10) & 0xFFFF,
            535: ((total_kwh * 10) >> 16) & 0xFFFF,
            540: int(round((temp_c + 100.0) * 10)),
            587: 5340,
            588: int(70 + factor * 24),
            590: (-(int(ac_w * 0.2))) & 0xFFFF,
            598: grid_v,
            609: grid_hz,
            625: signed_grid & 0xFFFF,
            636: ac_w & 0xFFFF,
            653: int(round(flow["load_w"])) & 0xFFFF,
            672: pv1_w,
            673: pv2_w,
        }
        for i, word in enumerate(encode_ascii_registers("DY3P24DEMO", 5)):
            regs[3 + i] = word
        return regs

    if profile_id == "sofar_hyd":
        flow = compute_demo_flow(float(ac_w), daily_kwh_100 / 100.0, datetime.now().hour + 0.5)
        signed_grid_10 = int(round((flow["purchase_w"] - flow["feed_in_w"]) / 10.0))
        grid_i = int(round((ac_w / max(grid_v / 10.0, 200.0)) * 100))
        daily_cons_100 = int(round(flow["daily_consumption_kwh"] * 100))
        daily_buy_100 = int(round(flow["daily_purchase_kwh"] * 100))
        daily_sell_100 = int(round(flow["daily_feed_in_kwh"] * 100))
        total_10 = total_kwh * 10
        regs = {
            1028: 2 if factor > 0.02 else 0,
            1048: temp_c & 0xFFFF,
            1156: grid_hz,
            1157: int(round(ac_w / 10.0)) & 0xFFFF,
            1160: signed_grid_10 & 0xFFFF,
            1165: grid_v,
            1166: grid_i,
            1167: int(round(flow["load_w"] / 10.0)) & 0xFFFF,
            1412: pv1_v,
            1413: pv1_i,
            1414: int(round(pv1_w / 10.0)),
            1415: pv2_v,
            1416: pv2_i,
            1417: int(round(pv2_w / 10.0)),
            1668: (daily_kwh_100 >> 16) & 0xFFFF,
            1669: daily_kwh_100 & 0xFFFF,
            1670: (total_10 >> 16) & 0xFFFF,
            1671: total_10 & 0xFFFF,
            1672: (daily_cons_100 >> 16) & 0xFFFF,
            1673: daily_cons_100 & 0xFFFF,
            1676: (daily_buy_100 >> 16) & 0xFFFF,
            1677: daily_buy_100 & 0xFFFF,
            1680: (daily_sell_100 >> 16) & 0xFFFF,
            1681: daily_sell_100 & 0xFFFF,
        }
        for i, word in enumerate(encode_ascii_registers("SH1ES100DEMO01", 7)):
            regs[1093 + i] = word
        return regs

    if profile_id == "solis_hybrid":
        flow = compute_demo_flow(float(ac_w), daily_kwh_100 / 100.0, datetime.now().hour + 0.5)
        # Solis register 33130 is +export / -import, profile scale=-1.0 flips to +buy/-sell
        solis_grid_w = int(round(flow["feed_in_w"] - flow["purchase_w"]))
        grid_i = int(round((ac_w / max(grid_v / 10.0, 200.0)) * 10))
        regs = {
            33029: (total_kwh >> 16) & 0xFFFF,
            33030: total_kwh & 0xFFFF,
            33035: int(round(daily_kwh_100 / 10.0)),
            33049: pv1_v,
            33050: int(round(pv1_i / 10.0)),
            33051: pv2_v,
            33052: int(round(pv2_i / 10.0)),
            33073: grid_v,
            33076: grid_i,
            33079: (ac_w >> 16) & 0xFFFF,
            33080: ac_w & 0xFFFF,
            33093: (temp_c * 10) & 0xFFFF,
            33094: grid_hz,
            33095: 3 if factor > 0.02 else 0,
            33130: ((solis_grid_w & 0xFFFFFFFF) >> 16) & 0xFFFF,
            33131: solis_grid_w & 0xFFFF,
            33133: 531,
            33139: int(72 + factor * 22),
            33147: int(round(flow["load_w"])),
            33171: int(round(flow["daily_purchase_kwh"] * 10)),
            33175: int(round(flow["daily_feed_in_kwh"] * 10)),
            33179: int(round(flow["daily_consumption_kwh"] * 10)),
        }
        for i, word in enumerate(encode_ascii_registers("SOLIS5GDEMO00001", 8)):
            regs[33004 + i] = word
        return regs

    if profile_id == "growatt_min_spf":
        ac_10 = ac_w * 10
        daily_10 = int(round(daily_kwh_100 / 10.0))
        total_10 = total_kwh * 10
        return {
            0x0000: 1 if factor > 0.02 else 0,
            0x0003: pv1_v,
            0x0004: int(round(pv1_i / 10.0)),
            0x0007: pv2_v,
            0x0008: int(round(pv2_i / 10.0)),
            0x0023: (ac_10 >> 16) & 0xFFFF,
            0x0024: ac_10 & 0xFFFF,
            0x0025: grid_hz,
            0x0026: grid_v,
            0x0035: (daily_10 >> 16) & 0xFFFF,
            0x0036: daily_10 & 0xFFFF,
            0x0037: (total_10 >> 16) & 0xFFFF,
            0x0038: total_10 & 0xFFFF,
            0x005D: temp_c * 10,
        }

    if profile_id == "afore_bnr":
        grid_i = int(round((ac_w / max(grid_v / 10.0, 200.0)) * 10))
        total_10 = total_kwh * 10
        return {
            0: 2 if factor > 0.02 else 0,
            3: pv1_v,
            4: int(round(pv1_i / 10.0)),
            5: pv2_v,
            6: int(round(pv2_i / 10.0)),
            12: ac_w,
            14: grid_hz,
            15: grid_v,
            16: grid_i,
            24: daily_kwh_100,
            25: (total_10 >> 16) & 0xFFFF,
            26: total_10 & 0xFFFF,
            29: temp_c * 10,
        }

    # Default: sofar_ktlx & generic_solarman (3-phase balanced L1/L2/L3)
    grid_i_3p = int(round((ac_w / max(3.0 * (grid_v / 10.0), 600.0)) * 100))
    regs = {
        0x0000: 2 if factor > 0.02 else 0,
        0x0001: 0,
        0x0006: pv1_v,
        0x0007: pv1_i,
        0x0008: pv2_v,
        0x0009: pv2_i,
        0x000A: int(round(pv1_w / 10.0)),
        0x000B: int(round(pv2_w / 10.0)),
        0x000C: int(round(ac_w / 10.0)),
        0x000E: grid_hz,
        0x000F: grid_v,
        0x0010: grid_i_3p,
        0x0011: grid_v + 4,
        0x0012: grid_i_3p,
        0x0013: grid_v - 3,
        0x0014: grid_i_3p,
        0x0015: (total_kwh >> 16) & 0xFFFF,
        0x0016: total_kwh & 0xFFFF,
        0x0019: daily_kwh_100,
        0x001B: temp_c,
    }
    for i, word in enumerate(encode_ascii_registers("SF8KTLXDEMO001", 7)):
        regs[8194 + i] = word
    return regs
