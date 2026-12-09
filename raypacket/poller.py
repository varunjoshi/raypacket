"""Background telemetry poller, demo curve seeder, and live register probe."""

from __future__ import annotations

import math
import random
import threading
import time
from datetime import datetime, timedelta, timezone

from .profiles import (
    compute_demo_flow,
    decode_profile_registers,
    detect_profile_from_client,
    generate_demo_registers,
    get_profile,
)
from .protocol import (
    ProtocolError,
    build_modbus_read_request,
    build_simulated_v5_reply,
    build_solarman_v5_frame,
    create_inverter_client,
    unwrap_solarman_v5_reply,
)
from .storage import ConfigStore, TelemetryStore


class TelemetryPoller:
    """Thread-safe polling engine with graceful error recovery and raw frame capture."""

    def __init__(self, config_store: ConfigStore, telemetry_store: TelemetryStore) -> None:
        self.config_store = config_store
        self.telemetry_store = telemetry_store

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = time.monotonic()

        self._running = False
        self._state = "idle"
        self._last_poll_at: str | None = None
        self._last_error: str | None = None
        self._last_latency_ms: float | None = None
        self._consecutive_errors = 0
        self._last_frames: list[dict[str, object]] = []
        self._skipped_optional_blocks: set[tuple[str, str, int, int]] = set()

    def is_configured(self, cfg: dict[str, object]) -> bool:
        has_ip = bool(str(cfg.get("logger_ip", "")).strip())
        if not has_ip:
            return False
        transport = str(cfg.get("transport", "solarman_v5")).strip().lower()
        if transport in ("modbus_tcp", "modbus_rtu_tcp"):
            return True
        return int(cfg.get("logger_serial", 0) or 0) > 0

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, name="raypacket-poller", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop_event.set()
            if self._state != "error":
                self._state = "idle"

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self.poll_once()
            cfg = self.config_store.get()
            interval = max(3, int(cfg.get("poll_interval", 15)))
            self._stop_event.wait(timeout=interval)

    def seed_demo_history(self) -> int:
        """Populate a realistic multi-month solar archive (marked is_simulated=1) when Demo Mode starts."""
        cfg = self.config_store.get()
        profile = get_profile(str(cfg.get("profile_id", "sofar_ktlx")))
        now_local = datetime.now()
        now_utc = datetime.now(timezone.utc)
        inserted = 0

        # Seed 45 prior days (2 points per day: midday peak + evening) for Month/Year/Total/Custom reports
        for days_ago in range(45, 0, -1):
            day_weather = random.uniform(0.62, 1.0)
            for hour, base_factor in ((12, 0.92 * day_weather), (18, 0.14 * day_weather)):
                dt_local = (now_local - timedelta(days=days_ago)).replace(
                    hour=hour, minute=0, second=0, microsecond=0
                )
                dt_utc = (now_utc - timedelta(days=days_ago)).replace(
                    hour=hour, minute=0, second=0, microsecond=0
                )
                raw = generate_demo_registers(profile.id, solar_factor=base_factor, day_index=days_ago)
                prelim = decode_profile_registers(profile, raw)
                s = prelim["summary"]
                flow = compute_demo_flow(float(s["power_w"]), float(s["daily_kwh"]), float(hour))  # type: ignore[index]
                decoded = decode_profile_registers(profile, raw, simulated_flow=flow)
                self.telemetry_store.insert_reading(
                    timestamp=dt_local.isoformat(timespec="seconds"),
                    profile_id=profile.id,
                    is_simulated=True,
                    summary=decoded["summary"],  # type: ignore[arg-type]
                    metrics=decoded["metrics"],  # type: ignore[arg-type]
                    dt_utc=dt_utc,
                )
                inserted += 1

        # Seed today's curve across 28 points (05:30 through 19:00) for Day report
        today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        for idx in range(28):
            hour_f = 5.5 + idx * 0.5  # 05:30 through 19:00
            dt_local = today_start + timedelta(hours=hour_f)
            if dt_local > now_local:
                break
            dt_utc = dt_local.astimezone(timezone.utc)
            # Smooth solar bell curve between 06:00 and 18:30
            if 6.0 <= hour_f <= 18.5:
                solar_pos = (hour_f - 6.0) / 12.5
                cloud_dip = -0.16 if 11.5 <= hour_f <= 12.5 else 0.0
                factor = max(0.04, min(0.96, math.sin(solar_pos * math.pi) * 0.94 + cloud_dip))
            else:
                factor = 0.0
            raw = generate_demo_registers(profile.id, solar_factor=factor, day_index=0)
            prelim = decode_profile_registers(profile, raw)
            s = prelim["summary"]
            flow = compute_demo_flow(float(s["power_w"]), float(s["daily_kwh"]), hour_f)  # type: ignore[index]
            decoded = decode_profile_registers(profile, raw, simulated_flow=flow)
            self.telemetry_store.insert_reading(
                timestamp=dt_local.isoformat(timespec="seconds"),
                profile_id=profile.id,
                is_simulated=True,
                summary=decoded["summary"],  # type: ignore[arg-type]
                metrics=decoded["metrics"],  # type: ignore[arg-type]
                dt_utc=dt_utc,
            )
            inserted += 1

        # Also seed last 24 points at 5-minute spacing ending now so 1H/6H/24H live trace is immediately rich
        for i in range(24, 0, -1):
            dt_local = now_local - timedelta(minutes=i * 5)
            dt_utc = now_utc - timedelta(minutes=i * 5)
            frac = (24 - i) / 24.0
            factor = max(0.18, min(0.94, 0.35 + 0.55 * math.sin(frac * math.pi * 0.9)))
            raw = generate_demo_registers(profile.id, solar_factor=factor, day_index=0)
            prelim = decode_profile_registers(profile, raw)
            s = prelim["summary"]
            flow = compute_demo_flow(
                float(s["power_w"]),  # type: ignore[index]
                float(s["daily_kwh"]),  # type: ignore[index]
                dt_local.hour + dt_local.minute / 60.0,
            )
            decoded = decode_profile_registers(profile, raw, simulated_flow=flow)
            self.telemetry_store.insert_reading(
                timestamp=dt_local.isoformat(timespec="seconds"),
                profile_id=profile.id,
                is_simulated=True,
                summary=decoded["summary"],  # type: ignore[arg-type]
                metrics=decoded["metrics"],  # type: ignore[arg-type]
                dt_utc=dt_utc,
            )
            inserted += 1

        return inserted

    def poll_once(self) -> dict[str, object]:
        """Execute a single read cycle (live TCP or Demo Mode) and archive the result."""
        cfg = self.config_store.get()
        profile = get_profile(str(cfg.get("profile_id", "sofar_ktlx")))
        demo_mode = bool(cfg.get("demo_mode", False))
        now_local = datetime.now()
        now_utc = datetime.now(timezone.utc)
        timestamp = now_local.isoformat(timespec="seconds")

        if not demo_mode and not self.is_configured(cfg):
            with self._lock:
                self._state = "unconfigured"
                self._last_error = "Configure your device connection in Hardware Setup, or enable Demo Mode."
            return {"ok": False, "error": self._last_error}

        try:
            raw_registers: dict[int, int] = {}
            frames: list[dict[str, object]] = []
            total_latency = 0.0
            simulated_flow: dict[str, float] | None = None

            if demo_mode:
                t0 = time.perf_counter()
                raw_registers = generate_demo_registers(profile.id)
                first_block = profile.blocks[0]
                block_vals = [raw_registers.get(first_block.start + i, 0) for i in range(first_block.count)]
                req_modbus = build_modbus_read_request(
                    int(cfg.get("slave_id", 1)),
                    first_block.function_code,
                    first_block.start,
                    first_block.count,
                )
                req_v5 = build_solarman_v5_frame(1000000001, req_modbus, sequence=1)
                resp_v5 = build_simulated_v5_reply(
                    1000000001,
                    block_vals,
                    slave_id=int(cfg.get("slave_id", 1)),
                    function_code=first_block.function_code,
                    sequence=1,
                )
                unwrap_solarman_v5_reply(resp_v5)
                total_latency = round((time.perf_counter() - t0) * 1000, 1)
                frames.append(
                    {
                        "block": f"0x{first_block.start:04X} ({first_block.count} regs)",
                        "function_code": f"0x{first_block.function_code:02X}",
                        "request_hex": req_v5.hex(" "),
                        "response_hex": resp_v5.hex(" "),
                        "latency_ms": total_latency,
                    }
                )
                prelim = decode_profile_registers(profile, raw_registers)
                s = prelim["summary"]
                simulated_flow = compute_demo_flow(
                    float(s["power_w"]),  # type: ignore[index]
                    float(s["daily_kwh"]),  # type: ignore[index]
                    now_local.hour + now_local.minute / 60.0,
                )
            else:
                client = create_inverter_client(cfg)
                host_key = str(cfg.get("logger_ip", "")).strip()
                known_inv_sn = bool(str(cfg.get("inverter_sn", "")).strip())
                block_regs_by_span = [
                    [
                        r
                        for r in profile.registers
                        if block.start <= r.address < (block.start + block.count)
                    ]
                    for block in profile.blocks
                ]

                sent_any_block = False
                for idx, block in enumerate(profile.blocks):
                    opt_key = (host_key, profile.id, block.function_code, block.start)
                    if block.optional:
                        if opt_key in self._skipped_optional_blocks:
                            continue
                        b_regs = block_regs_by_span[idx]
                        if known_inv_sn and b_regs and all(r.role == "inverter_sn" for r in b_regs):
                            continue

                    if sent_any_block:
                        # Small RS485 / Wi-Fi stick turnaround pause between multi-block reads
                        time.sleep(0.2)

                    try:
                        result = client.read_registers(
                            start_register=block.start,
                            count=block.count,
                            function_code=block.function_code,
                        )
                        sent_any_block = True
                    except (ProtocolError, OSError):
                        if block.optional:
                            # Remember unsupported optional block so we stop opening extra TCP sockets on every poll
                            self._skipped_optional_blocks.add(opt_key)
                            continue
                        raise
                    raw_registers.update(result.registers)
                    total_latency += result.latency_ms
                    frames.append(
                        {
                            "block": f"0x{block.start:04X} ({block.count} regs)",
                            "function_code": f"0x{block.function_code:02X}",
                            "request_hex": result.request_hex,
                            "response_hex": result.response_hex,
                            "latency_ms": result.latency_ms,
                        }
                    )

            decoded = decode_profile_registers(profile, raw_registers, simulated_flow=simulated_flow)
            detected_sn = str(decoded["summary"].get("inverter_sn", "")).strip()  # type: ignore[union-attr]
            if detected_sn and not demo_mode and not str(cfg.get("inverter_sn", "")).strip():
                try:
                    self.config_store.update({"inverter_sn": detected_sn})
                except ValueError:
                    pass
            reading_id = self.telemetry_store.insert_reading(
                timestamp=timestamp,
                profile_id=profile.id,
                is_simulated=demo_mode,
                summary=decoded["summary"],  # type: ignore[arg-type]
                metrics=decoded["metrics"],  # type: ignore[arg-type]
                dt_utc=now_utc,
            )

            with self._lock:
                self._state = "demo" if demo_mode else "connected"
                self._last_poll_at = timestamp
                self._last_error = None
                self._last_latency_ms = round(total_latency, 1)
                self._consecutive_errors = 0
                self._last_frames = frames

            return {
                "ok": True,
                "reading_id": reading_id,
                "timestamp": timestamp,
                "summary": decoded["summary"],
                "metrics": decoded["metrics"],
            }
        except (ProtocolError, OSError, ValueError) as err:
            with self._lock:
                self._consecutive_errors += 1
                self._last_error = str(err)
                # Keep "connected" state across a single transient Wi-Fi stick collision; escalate on 2+ failures
                if self._state != "connected" or self._consecutive_errors >= 2:
                    self._state = "error"
                    self._last_poll_at = timestamp
            return {"ok": False, "error": str(err)}

    def probe_registers(self, start_register: int, count: int, function_code: int = 0x03) -> dict[str, object]:
        """Read an arbitrary register block for universal inverter register mapping."""
        cfg = self.config_store.get()
        demo_mode = bool(cfg.get("demo_mode", False))

        if demo_mode:
            profile = get_profile(str(cfg.get("profile_id", "sofar_ktlx")))
            sim = generate_demo_registers(profile.id)
            rows = []
            for addr in range(start_register, start_register + count):
                u16 = sim.get(addr, 0)
                s16 = u16 - 0x10000 if u16 >= 0x8000 else u16
                rows.append(
                    {
                        "address_hex": f"0x{addr:04X}",
                        "address_dec": addr,
                        "raw_hex": f"0x{u16:04X}",
                        "u16": u16,
                        "s16": s16,
                        "div10": round(u16 / 10.0, 1),
                        "div100": round(u16 / 100.0, 2),
                    }
                )
            return {"ok": True, "simulated": True, "latency_ms": 0.4, "registers": rows}

        if not self.is_configured(cfg):
            return {
                "ok": False,
                "error": "Configure connection details in Hardware Setup before probing live registers.",
            }

        try:
            client = create_inverter_client(cfg)
            result = client.read_registers(start_register, count, function_code=function_code)
            rows = []
            for addr in range(start_register, start_register + count):
                u16 = result.registers.get(addr, 0)
                s16 = u16 - 0x10000 if u16 >= 0x8000 else u16
                rows.append(
                    {
                        "address_hex": f"0x{addr:04X}",
                        "address_dec": addr,
                        "raw_hex": f"0x{u16:04X}",
                        "u16": u16,
                        "s16": s16,
                        "div10": round(u16 / 10.0, 1),
                        "div100": round(u16 / 100.0, 2),
                    }
                )
            return {
                "ok": True,
                "simulated": False,
                "latency_ms": result.latency_ms,
                "request_hex": result.request_hex,
                "response_hex": result.response_hex,
                "registers": rows,
            }
        except (ProtocolError, OSError, ValueError) as err:
            return {"ok": False, "error": str(err)}

    def detect_profile(self, overrides: dict[str, object] | None = None) -> dict[str, object]:
        """Auto-detect the connected inverter model and read its hardware serial number."""
        cfg = self.config_store.get()
        if overrides:
            for key in ("transport", "logger_ip", "logger_port", "logger_serial", "slave_id", "timeout_seconds"):
                if key in overrides and overrides[key] not in (None, ""):
                    cfg[key] = overrides[key]

        demo_mode = bool(cfg.get("demo_mode", False)) and not str(cfg.get("logger_ip", "")).strip()
        if demo_mode:
            profile = get_profile(str(cfg.get("profile_id", "sofar_ktlx")))
            sim_regs = generate_demo_registers(profile.id, solar_factor=0.65)
            decoded = decode_profile_registers(profile, sim_regs)
            inv_sn = str(decoded["summary"].get("inverter_sn", "") or "DEMO-INV-001")  # type: ignore[union-attr]
            return {
                "ok": True,
                "simulated": True,
                "matched_profile_id": profile.id,
                "matched_profile_name": profile.name,
                "confidence": "high",
                "inverter_sn": inv_sn,
                "reason": f"Demo Mode active: matched {profile.name} signature registers.",
                "candidates": [{"profile_id": profile.id, "score": 95, "inverter_sn": inv_sn}],
            }

        if not self.is_configured(cfg):
            return {
                "ok": False,
                "error": "Enter your device IP (and logger serial for Solarman V5) before running auto-detect.",
            }

        try:
            client = create_inverter_client(cfg)
            return detect_profile_from_client(client)
        except (ProtocolError, OSError, ValueError) as err:
            return {"ok": False, "error": str(err)}

    def get_status(self) -> dict[str, object]:
        cfg = self.config_store.get()
        with self._lock:
            state = self._state
            if not bool(cfg.get("demo_mode", False)) and not self.is_configured(cfg) and state == "idle":
                state = "unconfigured"
            return {
                "running": self._running,
                "state": state,
                "configured": self.is_configured(cfg),
                "uptime_seconds": int(time.monotonic() - self._started_at),
                "last_poll_at": self._last_poll_at,
                "last_error": self._last_error,
                "last_latency_ms": self._last_latency_ms,
                "consecutive_errors": self._consecutive_errors,
                "last_frames": list(self._last_frames),
            }
