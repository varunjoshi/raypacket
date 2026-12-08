"""Universal inverter register profiles, power-flow decoding, and demo curve generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RegisterDef:
    key: str
    label: str
    address: int
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    signed: bool = False
    size: int = 1  # 1 = 16-bit, 2 = 32-bit
    low_word_first: bool = False
    group: str = "general"  # generation | pv | grid | battery | status
    role: str = ""
    enum_map: dict[int, str] | None = None


@dataclass(frozen=True)
class ReadBlock:
    start: int
    count: int
    function_code: int = 0x03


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


PROFILES: dict[str, InverterProfile] = {
    "sofar_ktlx": InverterProfile(
        id="sofar_ktlx",
        name="Sofar KTL-X / G3 String Inverter",
        brand="Sofar Solar",
        description="Grid-tied string inverters (3.3KTL-X through 12KTL-X, including 8.8KTL-X).",
        default_function_code=0x03,
        supports_meter=False,
        blocks=(ReadBlock(start=0x0000, count=28, function_code=0x03),),
        registers=(
            RegisterDef(
                key="operating_state",
                label="Inverter State",
                address=0x0000,
                group="status",
                role="state",
                enum_map={
                    0: "Waiting",
                    1: "Checking",
                    2: "Normal",
                    3: "Fault",
                    4: "Permanent Fault",
                },
            ),
            RegisterDef(key="pv1_voltage", label="PV1 Voltage", address=0x0006, unit="V", scale=0.1, group="pv", role="pv1_v"),
            RegisterDef(key="pv1_current", label="PV1 Current", address=0x0007, unit="A", scale=0.01, group="pv", role="pv1_a"),
            RegisterDef(key="pv2_voltage", label="PV2 Voltage", address=0x0008, unit="V", scale=0.1, group="pv", role="pv2_v"),
            RegisterDef(key="pv2_current", label="PV2 Current", address=0x0009, unit="A", scale=0.01, group="pv", role="pv2_a"),
            RegisterDef(key="pv1_power", label="PV1 Power", address=0x000A, unit="W", scale=10.0, group="pv", role="pv1_w"),
            RegisterDef(key="pv2_power", label="PV2 Power", address=0x000B, unit="W", scale=10.0, group="pv", role="pv2_w"),
            RegisterDef(
                key="ac_output_power",
                label="AC Output Power",
                address=0x000C,
                unit="W",
                scale=10.0,
                group="generation",
                role="power_w",
            ),
            RegisterDef(
                key="grid_frequency",
                label="Grid Frequency",
                address=0x000E,
                unit="Hz",
                scale=0.01,
                group="grid",
                role="grid_hz",
            ),
            RegisterDef(
                key="grid_voltage",
                label="Grid Voltage",
                address=0x000F,
                unit="V",
                scale=0.1,
                group="grid",
                role="grid_v",
            ),
            RegisterDef(key="grid_current", label="Grid Current", address=0x0010, unit="A", scale=0.01, group="grid", role="grid_a"),
            RegisterDef(
                key="total_generation",
                label="Total Energy",
                address=0x0015,
                unit="kWh",
                scale=1.0,
                size=2,
                group="generation",
                role="total_kwh",
            ),
            RegisterDef(
                key="daily_generation",
                label="Daily Energy",
                address=0x0019,
                unit="kWh",
                scale=0.01,
                group="generation",
                role="daily_kwh",
            ),
            RegisterDef(
                key="inverter_temp",
                label="Inverter Temp",
                address=0x001B,
                unit="°C",
                scale=1.0,
                signed=True,
                group="status",
                role="temp_c",
            ),
        ),
    ),
    "deye_sunsynk": InverterProfile(
        id="deye_sunsynk",
        name="Deye / Sunsynk Hybrid Inverter",
        brand="Deye / Sunsynk",
        description="Single-phase and three-phase hybrid inverters with PV, battery, grid import/export, and home load.",
        default_function_code=0x03,
        supports_meter=True,
        blocks=(
            ReadBlock(start=0x004C, count=36, function_code=0x03),
            ReadBlock(start=0x0096, count=46, function_code=0x03),
        ),
        registers=(
            RegisterDef(
                key="daily_purchase",
                label="Daily Grid Purchase",
                address=0x004C,
                unit="kWh",
                scale=0.1,
                group="grid",
                role="daily_purchase_kwh",
            ),
            RegisterDef(
                key="daily_feed_in",
                label="Daily Grid Feed-in",
                address=0x004D,
                unit="kWh",
                scale=0.1,
                group="grid",
                role="daily_feed_in_kwh",
            ),
            RegisterDef(
                key="daily_consumption",
                label="Daily Consumption",
                address=0x0054,
                unit="kWh",
                scale=0.1,
                group="grid",
                role="daily_consumption_kwh",
            ),
            RegisterDef(
                key="inverter_temp",
                label="Inverter Temp",
                address=0x005A,
                unit="°C",
                scale=0.1,
                offset=-100.0,
                signed=True,
                group="status",
                role="temp_c",
            ),
            RegisterDef(
                key="total_generation",
                label="Total PV Energy",
                address=0x0060,
                unit="kWh",
                scale=0.1,
                size=2,
                low_word_first=True,
                group="generation",
                role="total_kwh",
            ),
            RegisterDef(
                key="daily_generation",
                label="Daily PV Energy",
                address=0x006C,
                unit="kWh",
                scale=0.1,
                group="generation",
                role="daily_kwh",
            ),
            RegisterDef(
                key="grid_voltage",
                label="Grid Voltage",
                address=0x0096,
                unit="V",
                scale=0.1,
                group="grid",
                role="grid_v",
            ),
            RegisterDef(
                key="grid_power",
                label="Grid Power (+Buy / -Sell)",
                address=0x00A9,
                unit="W",
                scale=1.0,
                signed=True,
                group="grid",
                role="grid_power_w",
            ),
            RegisterDef(
                key="load_power",
                label="Total Load Power",
                address=0x00B2,
                unit="W",
                scale=1.0,
                signed=True,
                group="grid",
                role="load_w",
            ),
            RegisterDef(key="battery_soc", label="Battery SOC", address=0x00B6, unit="%", scale=1.0, group="battery"),
            RegisterDef(key="battery_voltage", label="Battery Voltage", address=0x00B7, unit="V", scale=0.01, group="battery"),
            RegisterDef(key="pv1_power", label="PV1 Power", address=0x00BA, unit="W", scale=1.0, group="pv", role="pv1_w"),
            RegisterDef(key="pv2_power", label="PV2 Power", address=0x00BB, unit="W", scale=1.0, group="pv", role="pv2_w"),
            RegisterDef(key="battery_power", label="Battery Power", address=0x00BE, unit="W", scale=1.0, signed=True, group="battery"),
            RegisterDef(
                key="grid_frequency",
                label="Grid Frequency",
                address=0x00C0,
                unit="Hz",
                scale=0.01,
                group="grid",
                role="grid_hz",
            ),
        ),
    ),
    "growatt_min_spf": InverterProfile(
        id="growatt_min_spf",
        name="Growatt MIN / TL-X (Input Registers)",
        brand="Growatt",
        description="Growatt grid-tied and hybrid inverters using Modbus function code 0x04 input registers.",
        default_function_code=0x04,
        supports_meter=False,
        blocks=(
            ReadBlock(start=0x0000, count=58, function_code=0x04),
            ReadBlock(start=0x005D, count=1, function_code=0x04),
        ),
        registers=(
            RegisterDef(
                key="operating_state",
                label="Inverter State",
                address=0x0000,
                group="status",
                role="state",
                enum_map={0: "Waiting", 1: "Normal", 3: "Fault"},
            ),
            RegisterDef(key="pv1_voltage", label="PV1 Voltage", address=0x0003, unit="V", scale=0.1, group="pv", role="pv1_v"),
            RegisterDef(key="pv1_current", label="PV1 Current", address=0x0004, unit="A", scale=0.1, group="pv", role="pv1_a"),
            RegisterDef(key="pv2_voltage", label="PV2 Voltage", address=0x0007, unit="V", scale=0.1, group="pv", role="pv2_v"),
            RegisterDef(key="pv2_current", label="PV2 Current", address=0x0008, unit="A", scale=0.1, group="pv", role="pv2_a"),
            RegisterDef(
                key="ac_output_power",
                label="AC Output Power",
                address=0x0023,
                unit="W",
                scale=0.1,
                size=2,
                group="generation",
                role="power_w",
            ),
            RegisterDef(
                key="grid_frequency",
                label="Grid Frequency",
                address=0x0025,
                unit="Hz",
                scale=0.01,
                group="grid",
                role="grid_hz",
            ),
            RegisterDef(
                key="grid_voltage",
                label="Grid Voltage",
                address=0x0026,
                unit="V",
                scale=0.1,
                group="grid",
                role="grid_v",
            ),
            RegisterDef(
                key="daily_generation",
                label="Daily Energy",
                address=0x0035,
                unit="kWh",
                scale=0.1,
                size=2,
                group="generation",
                role="daily_kwh",
            ),
            RegisterDef(
                key="total_generation",
                label="Total Energy",
                address=0x0037,
                unit="kWh",
                scale=0.1,
                size=2,
                group="generation",
                role="total_kwh",
            ),
            RegisterDef(
                key="inverter_temp",
                label="Inverter Temp",
                address=0x005D,
                unit="°C",
                scale=0.1,
                signed=True,
                group="status",
                role="temp_c",
            ),
        ),
    ),
    "generic_solarman": InverterProfile(
        id="generic_solarman",
        name="Generic Solarman V5 (Holding 0x0000-0x000F)",
        brand="Universal",
        description="Safe starter map reading the first 16 holding registers. Pair with Register Probe to map any inverter.",
        default_function_code=0x03,
        supports_meter=False,
        blocks=(ReadBlock(start=0x0000, count=16, function_code=0x03),),
        registers=tuple(
            RegisterDef(
                key=f"reg_{i:04x}",
                label=f"Register 0x{i:04X}",
                address=i,
                unit="raw",
                scale=1.0,
                group="general",
                role="power_w" if i == 0x000C else "",
            )
            for i in range(16)
        ),
    ),
}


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


def decode_profile_registers(
    profile: InverterProfile,
    raw_registers: dict[int, int],
    simulated_flow: dict[str, float] | None = None,
) -> dict[str, object]:
    """Decode raw address->u16 words into normalized electrical + power-flow summary."""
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
    }

    grid_signed_w: float | None = None

    for reg in profile.registers:
        if reg.address not in raw_registers:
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

        if reg.enum_map is not None:
            display_val: object = reg.enum_map.get(raw_int, f"Code {raw_int}")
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

        if reg.role == "state":
            summary["state"] = str(display_val)
        elif reg.role == "grid_power_w" and isinstance(display_val, (int, float)):
            grid_signed_w = float(display_val)
        elif reg.role in summary and isinstance(display_val, (int, float)):
            summary[reg.role] = float(display_val)

    # Derive PV string power from V * A if the profile lacks dedicated PV power registers
    if float(summary["pv1_w"]) == 0.0 and float(summary["pv1_v"]) > 0 and float(summary["pv1_a"]) > 0:
        summary["pv1_w"] = round(float(summary["pv1_v"]) * float(summary["pv1_a"]), 1)
    if float(summary["pv2_w"]) == 0.0 and float(summary["pv2_v"]) > 0 and float(summary["pv2_a"]) > 0:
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


def compute_demo_flow(ac_w: float, daily_prod_kwh: float, hour_float: float) -> dict[str, float]:
    """Compute realistic residential load, grid feed-in, and grid purchase from solar output."""
    # Household load profile: morning bump around 8:00, evening bump around 20:00, base ~850W
    morning = 750.0 * math.exp(-((hour_float - 8.2) ** 2) / 4.5)
    evening = 1450.0 * math.exp(-((hour_float - 20.0) ** 2) / 6.0)
    midday = 500.0 * math.exp(-((hour_float - 13.5) ** 2) / 8.0)
    load_w = max(320.0, 820.0 + morning + midday + evening + random.uniform(-90.0, 90.0))

    net_w = ac_w - load_w
    feed_in_w = max(0.0, net_w)
    purchase_w = max(0.0, -net_w)

    # Consistent daily energy totals proportional to time of day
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
    """Generate realistic solar curve register values for Demo Mode."""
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
        return {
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

    grid_i = int(round((ac_w / max(grid_v / 10.0, 200.0)) * 100))
    return {
        0x0000: 2 if factor > 0.02 else 0,
        0x0006: pv1_v,
        0x0007: pv1_i,
        0x0008: pv2_v,
        0x0009: pv2_i,
        0x000A: int(round(pv1_w / 10.0)),
        0x000B: int(round(pv2_w / 10.0)),
        0x000C: int(round(ac_w / 10.0)),
        0x000E: grid_hz,
        0x000F: grid_v,
        0x0010: grid_i,
        0x0015: (total_kwh >> 16) & 0xFFFF,
        0x0016: total_kwh & 0xFFFF,
        0x0019: daily_kwh_100,
        0x001B: temp_c,
    }
