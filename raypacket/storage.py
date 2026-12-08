"""Local JSON configuration and lifetime SQLite telemetry archive with rollups, reports, and export/import."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


from .protocol import SUPPORTED_TRANSPORTS


DEFAULT_CONFIG: dict[str, object] = {
    "site_name": "RayPacket",
    "transport": "solarman_v5",
    "logger_ip": "",
    "logger_port": 8899,
    "logger_serial": 0,
    "inverter_sn": "",
    "slave_id": 1,
    "profile_id": "sofar_ktlx",
    "poll_interval": 15,
    "timeout_seconds": 5.0,
    "rated_kwp": 0.0,
    "nominal_grid_v": 230.0,
    "nominal_grid_hz": 50.0,
    "latitude": "",
    "longitude": "",
    "install_date": "",
    "co2_factor_kg_per_kwh": 0.71,
    "tree_co2_kg_per_year": 21.77,
    "demo_mode": False,
}


class ConfigStore:
    """Thread-safe local JSON configuration store (zero personal defaults)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._config = self._load()

    def _load(self) -> dict[str, object]:
        cfg = dict(DEFAULT_CONFIG)
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key in DEFAULT_CONFIG:
                        if key in raw:
                            cfg[key] = raw[key]
            except (OSError, json.JSONDecodeError):
                pass
        return cfg

    def get(self) -> dict[str, object]:
        with self._lock:
            return dict(self._config)

    def update(self, updates: dict[str, object]) -> dict[str, object]:
        with self._lock:
            cfg = dict(self._config)
            if "site_name" in updates:
                cfg["site_name"] = str(updates["site_name"]).strip()[:60] or "RayPacket"
            if "transport" in updates:
                tr = str(updates["transport"]).strip().lower()
                if tr not in SUPPORTED_TRANSPORTS:
                    raise ValueError(f"transport must be one of {', '.join(SUPPORTED_TRANSPORTS)}.")
                cfg["transport"] = tr
            if "logger_ip" in updates:
                cfg["logger_ip"] = str(updates["logger_ip"]).strip()
            if "logger_port" in updates:
                port = int(updates["logger_port"])
                if not (1 <= port <= 65535):
                    raise ValueError("logger_port must be between 1 and 65535.")
                cfg["logger_port"] = port
            if "logger_serial" in updates:
                raw_sn = str(updates["logger_serial"]).strip()
                cfg["logger_serial"] = int(raw_sn) if raw_sn.isdigit() else 0
            if "inverter_sn" in updates:
                cfg["inverter_sn"] = str(updates["inverter_sn"]).strip()[:40]
            if "slave_id" in updates:
                sid = int(updates["slave_id"])
                if not (1 <= sid <= 247):
                    raise ValueError("slave_id must be between 1 and 247.")
                cfg["slave_id"] = sid
            if "profile_id" in updates:
                cfg["profile_id"] = str(updates["profile_id"]).strip()
            if "poll_interval" in updates:
                cfg["poll_interval"] = max(3, min(3600, int(updates["poll_interval"])))
            if "timeout_seconds" in updates:
                cfg["timeout_seconds"] = max(1.0, min(30.0, float(updates["timeout_seconds"])))
            if "rated_kwp" in updates:
                raw_kwp = str(updates["rated_kwp"]).strip()
                cfg["rated_kwp"] = max(0.0, min(10000.0, float(raw_kwp))) if raw_kwp else 0.0
            if "nominal_grid_v" in updates:
                cfg["nominal_grid_v"] = max(100.0, min(500.0, float(updates["nominal_grid_v"])))
            if "nominal_grid_hz" in updates:
                hz = float(updates["nominal_grid_hz"])
                cfg["nominal_grid_hz"] = 60.0 if hz >= 55.0 else 50.0
            if "latitude" in updates:
                raw_lat = str(updates["latitude"]).strip()
                if raw_lat == "":
                    cfg["latitude"] = ""
                else:
                    lat_v = float(raw_lat)
                    if not (-90.0 <= lat_v <= 90.0):
                        raise ValueError("latitude must be between -90 and 90.")
                    cfg["latitude"] = round(lat_v, 5)
            if "longitude" in updates:
                raw_lon = str(updates["longitude"]).strip()
                if raw_lon == "":
                    cfg["longitude"] = ""
                else:
                    lon_v = float(raw_lon)
                    if not (-180.0 <= lon_v <= 180.0):
                        raise ValueError("longitude must be between -180 and 180.")
                    cfg["longitude"] = round(lon_v, 5)
            if "install_date" in updates:
                raw_dt = str(updates["install_date"]).strip()
                if raw_dt == "":
                    cfg["install_date"] = ""
                else:
                    date.fromisoformat(raw_dt)
                    cfg["install_date"] = raw_dt
            if "co2_factor_kg_per_kwh" in updates:
                raw_co2 = str(updates["co2_factor_kg_per_kwh"]).strip()
                if raw_co2:
                    cfg["co2_factor_kg_per_kwh"] = max(0.01, min(2.0, round(float(raw_co2), 3)))
            if "tree_co2_kg_per_year" in updates:
                raw_tree = str(updates["tree_co2_kg_per_year"]).strip()
                if raw_tree:
                    cfg["tree_co2_kg_per_year"] = max(1.0, min(200.0, round(float(raw_tree), 2)))
            if "demo_mode" in updates:
                cfg["demo_mode"] = bool(updates["demo_mode"])

            self._config = cfg
            self.path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            return dict(cfg)


RANGE_DELTAS: dict[str, timedelta | None] = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "1y": timedelta(days=365),
    "all": None,
}


class TelemetryStore:
    """Thread-safe lifetime SQLite archive with auto-migration, daily rollups, reports, and export/import."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_columns(self, conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]) -> None:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for col_name, col_def in columns:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    ts_utc TEXT NOT NULL,
                    ts_epoch REAL NOT NULL,
                    date_local TEXT NOT NULL,
                    profile_id TEXT NOT NULL,
                    is_simulated INTEGER NOT NULL DEFAULT 0,
                    power_w REAL NOT NULL DEFAULT 0,
                    dc_power_w REAL NOT NULL DEFAULT 0,
                    pv1_w REAL NOT NULL DEFAULT 0,
                    pv2_w REAL NOT NULL DEFAULT 0,
                    pv1_v REAL NOT NULL DEFAULT 0,
                    pv1_a REAL NOT NULL DEFAULT 0,
                    pv2_v REAL NOT NULL DEFAULT 0,
                    pv2_a REAL NOT NULL DEFAULT 0,
                    efficiency_pct REAL NOT NULL DEFAULT 0,
                    load_w REAL NOT NULL DEFAULT 0,
                    feed_in_w REAL NOT NULL DEFAULT 0,
                    purchase_w REAL NOT NULL DEFAULT 0,
                    daily_kwh REAL NOT NULL DEFAULT 0,
                    daily_purchase_kwh REAL NOT NULL DEFAULT 0,
                    daily_feed_in_kwh REAL NOT NULL DEFAULT 0,
                    daily_consumption_kwh REAL NOT NULL DEFAULT 0,
                    total_kwh REAL NOT NULL DEFAULT 0,
                    grid_v REAL NOT NULL DEFAULT 0,
                    grid_hz REAL NOT NULL DEFAULT 0,
                    grid_a REAL NOT NULL DEFAULT 0,
                    temp_c REAL NOT NULL DEFAULT 0,
                    state TEXT NOT NULL DEFAULT '',
                    has_meter INTEGER NOT NULL DEFAULT 0,
                    metrics_json TEXT NOT NULL DEFAULT '[]'
                )
                """
            )
            # Non-destructive migration for v1.0 databases
            self._ensure_columns(
                conn,
                "readings",
                [
                    ("load_w", "REAL NOT NULL DEFAULT 0"),
                    ("feed_in_w", "REAL NOT NULL DEFAULT 0"),
                    ("purchase_w", "REAL NOT NULL DEFAULT 0"),
                    ("daily_purchase_kwh", "REAL NOT NULL DEFAULT 0"),
                    ("daily_feed_in_kwh", "REAL NOT NULL DEFAULT 0"),
                    ("daily_consumption_kwh", "REAL NOT NULL DEFAULT 0"),
                    ("has_meter", "INTEGER NOT NULL DEFAULT 0"),
                ],
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_readings_dedupe
                ON readings(ts_utc, profile_id, is_simulated)
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_readings_epoch ON readings(ts_epoch DESC, is_simulated)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_readings_date ON readings(date_local, is_simulated)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_summary (
                    date_local TEXT NOT NULL,
                    is_simulated INTEGER NOT NULL DEFAULT 0,
                    samples INTEGER NOT NULL DEFAULT 0,
                    energy_kwh REAL NOT NULL DEFAULT 0,
                    purchase_kwh REAL NOT NULL DEFAULT 0,
                    feed_in_kwh REAL NOT NULL DEFAULT 0,
                    consumption_kwh REAL NOT NULL DEFAULT 0,
                    peak_power_w REAL NOT NULL DEFAULT 0,
                    avg_power_w REAL NOT NULL DEFAULT 0,
                    min_grid_v REAL NOT NULL DEFAULT 0,
                    max_grid_v REAL NOT NULL DEFAULT 0,
                    avg_temp_c REAL NOT NULL DEFAULT 0,
                    max_temp_c REAL NOT NULL DEFAULT 0,
                    avg_efficiency_pct REAL NOT NULL DEFAULT 0,
                    total_kwh_end REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (date_local, is_simulated)
                )
                """
            )
            self._ensure_columns(
                conn,
                "daily_summary",
                [
                    ("purchase_kwh", "REAL NOT NULL DEFAULT 0"),
                    ("feed_in_kwh", "REAL NOT NULL DEFAULT 0"),
                    ("consumption_kwh", "REAL NOT NULL DEFAULT 0"),
                ],
            )

    def _refresh_daily_rollup(self, conn: sqlite3.Connection, date_local: str, is_sim_int: int) -> None:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS samples,
                COALESCE(MAX(daily_kwh), 0) AS energy_kwh,
                COALESCE(MAX(daily_purchase_kwh), 0) AS purchase_kwh,
                COALESCE(MAX(daily_feed_in_kwh), 0) AS feed_in_kwh,
                COALESCE(MAX(daily_consumption_kwh), 0) AS consumption_kwh,
                COALESCE(MAX(power_w), 0) AS peak_power_w,
                COALESCE(AVG(power_w), 0) AS avg_power_w,
                COALESCE(MIN(NULLIF(grid_v, 0)), 0) AS min_grid_v,
                COALESCE(MAX(grid_v), 0) AS max_grid_v,
                COALESCE(AVG(NULLIF(temp_c, 0)), 0) AS avg_temp_c,
                COALESCE(MAX(temp_c), 0) AS max_temp_c,
                COALESCE(AVG(CASE WHEN efficiency_pct > 0 THEN efficiency_pct END), 0) AS avg_eff,
                COALESCE(MAX(total_kwh), 0) AS total_kwh_end
            FROM readings
            WHERE date_local = ? AND is_simulated = ?
            """,
            (date_local, is_sim_int),
        ).fetchone()
        if not row or row["samples"] == 0:
            conn.execute(
                "DELETE FROM daily_summary WHERE date_local = ? AND is_simulated = ?",
                (date_local, is_sim_int),
            )
            return
        conn.execute(
            """
            INSERT INTO daily_summary (
                date_local, is_simulated, samples, energy_kwh, purchase_kwh, feed_in_kwh, consumption_kwh,
                peak_power_w, avg_power_w, min_grid_v, max_grid_v, avg_temp_c, max_temp_c,
                avg_efficiency_pct, total_kwh_end
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date_local, is_simulated) DO UPDATE SET
                samples = excluded.samples,
                energy_kwh = excluded.energy_kwh,
                purchase_kwh = excluded.purchase_kwh,
                feed_in_kwh = excluded.feed_in_kwh,
                consumption_kwh = excluded.consumption_kwh,
                peak_power_w = excluded.peak_power_w,
                avg_power_w = excluded.avg_power_w,
                min_grid_v = excluded.min_grid_v,
                max_grid_v = excluded.max_grid_v,
                avg_temp_c = excluded.avg_temp_c,
                max_temp_c = excluded.max_temp_c,
                avg_efficiency_pct = excluded.avg_efficiency_pct,
                total_kwh_end = excluded.total_kwh_end
            """,
            (
                date_local,
                is_sim_int,
                int(row["samples"]),
                round(float(row["energy_kwh"]), 3),
                round(float(row["purchase_kwh"]), 3),
                round(float(row["feed_in_kwh"]), 3),
                round(float(row["consumption_kwh"]), 3),
                round(float(row["peak_power_w"]), 1),
                round(float(row["avg_power_w"]), 1),
                round(float(row["min_grid_v"]), 1),
                round(float(row["max_grid_v"]), 1),
                round(float(row["avg_temp_c"]), 1),
                round(float(row["max_temp_c"]), 1),
                round(float(row["avg_eff"]), 2),
                round(float(row["total_kwh_end"]), 2),
            ),
        )

    def insert_reading(
        self,
        timestamp: str,
        profile_id: str,
        is_simulated: bool,
        summary: dict[str, object],
        metrics: list[dict[str, object]],
        dt_utc: datetime | None = None,
    ) -> int:
        if dt_utc is None:
            dt_utc = datetime.now(timezone.utc)
        ts_utc = dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        ts_epoch = dt_utc.timestamp()
        date_local = timestamp[:10]
        is_sim_int = 1 if is_simulated else 0

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR REPLACE INTO readings (
                    timestamp, ts_utc, ts_epoch, date_local, profile_id, is_simulated,
                    power_w, dc_power_w, pv1_w, pv2_w, pv1_v, pv1_a, pv2_v, pv2_a,
                    efficiency_pct, load_w, feed_in_w, purchase_w,
                    daily_kwh, daily_purchase_kwh, daily_feed_in_kwh, daily_consumption_kwh,
                    total_kwh, grid_v, grid_hz, grid_a, temp_c, state, has_meter, metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    ts_utc,
                    ts_epoch,
                    date_local,
                    profile_id,
                    is_sim_int,
                    float(summary.get("power_w", 0.0)),
                    float(summary.get("dc_power_w", 0.0)),
                    float(summary.get("pv1_w", 0.0)),
                    float(summary.get("pv2_w", 0.0)),
                    float(summary.get("pv1_v", 0.0)),
                    float(summary.get("pv1_a", 0.0)),
                    float(summary.get("pv2_v", 0.0)),
                    float(summary.get("pv2_a", 0.0)),
                    float(summary.get("efficiency_pct", 0.0)),
                    float(summary.get("load_w", 0.0)),
                    float(summary.get("feed_in_w", 0.0)),
                    float(summary.get("purchase_w", 0.0)),
                    float(summary.get("daily_kwh", 0.0)),
                    float(summary.get("daily_purchase_kwh", 0.0)),
                    float(summary.get("daily_feed_in_kwh", 0.0)),
                    float(summary.get("daily_consumption_kwh", 0.0)),
                    float(summary.get("total_kwh", 0.0)),
                    float(summary.get("grid_v", 0.0)),
                    float(summary.get("grid_hz", 0.0)),
                    float(summary.get("grid_a", 0.0)),
                    float(summary.get("temp_c", 0.0)),
                    str(summary.get("state", "")),
                    1 if summary.get("has_meter") else 0,
                    json.dumps(metrics),
                ),
            )
            self._refresh_daily_rollup(conn, date_local, is_sim_int)
            return int(cur.lastrowid or 0)

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, object]:
        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "ts_utc": row["ts_utc"],
            "ts_epoch": row["ts_epoch"],
            "date_local": row["date_local"],
            "profile_id": row["profile_id"],
            "is_simulated": bool(row["is_simulated"]),
            "summary": {
                "power_w": row["power_w"],
                "dc_power_w": row["dc_power_w"],
                "pv1_w": row["pv1_w"],
                "pv2_w": row["pv2_w"],
                "pv1_v": row["pv1_v"],
                "pv1_a": row["pv1_a"],
                "pv2_v": row["pv2_v"],
                "pv2_a": row["pv2_a"],
                "efficiency_pct": row["efficiency_pct"],
                "load_w": row["load_w"],
                "feed_in_w": row["feed_in_w"],
                "purchase_w": row["purchase_w"],
                "daily_kwh": row["daily_kwh"],
                "daily_purchase_kwh": row["daily_purchase_kwh"],
                "daily_feed_in_kwh": row["daily_feed_in_kwh"],
                "daily_consumption_kwh": row["daily_consumption_kwh"],
                "total_kwh": row["total_kwh"],
                "grid_v": row["grid_v"],
                "grid_hz": row["grid_hz"],
                "grid_a": row["grid_a"],
                "temp_c": row["temp_c"],
                "state": row["state"],
                "has_meter": bool(row["has_meter"]),
            },
            "metrics": json.loads(row["metrics_json"]),
        }

    def get_latest(self, include_demo: bool = False) -> dict[str, object] | None:
        with self._lock, self._connect() as conn:
            if include_demo:
                row = conn.execute("SELECT * FROM readings ORDER BY ts_epoch DESC, id DESC LIMIT 1").fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM readings WHERE is_simulated = 0 ORDER BY ts_epoch DESC, id DESC LIMIT 1"
                ).fetchone()
            return self._row_to_dict(row) if row else None

    def get_history(
        self,
        range_key: str = "24h",
        include_demo: bool = False,
        limit: int = 2000,
    ) -> list[dict[str, object]]:
        delta = RANGE_DELTAS.get(range_key, RANGE_DELTAS["24h"])
        params: list[object] = []
        clauses: list[str] = []

        if delta is not None:
            since_epoch = (datetime.now(timezone.utc) - delta).timestamp()
            clauses.append("ts_epoch >= ?")
            params.append(since_epoch)
        if not include_demo:
            clauses.append("is_simulated = 0")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM readings {where_sql} ORDER BY ts_epoch DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_dict(r) for r in reversed(rows)]

    def get_daily_rollups(self, days: int | None = 30, include_demo: bool = False) -> list[dict[str, object]]:
        clauses: list[str] = []
        params: list[object] = []
        if not include_demo:
            clauses.append("is_simulated = 0")
        if days is not None and days > 0:
            since_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
            clauses.append("date_local >= ?")
            params.append(since_date)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    date_local,
                    SUM(samples) AS samples,
                    MAX(energy_kwh) AS energy_kwh,
                    MAX(purchase_kwh) AS purchase_kwh,
                    MAX(feed_in_kwh) AS feed_in_kwh,
                    MAX(consumption_kwh) AS consumption_kwh,
                    MAX(peak_power_w) AS peak_power_w,
                    AVG(avg_power_w) AS avg_power_w,
                    MIN(NULLIF(min_grid_v, 0)) AS min_grid_v,
                    MAX(max_grid_v) AS max_grid_v,
                    AVG(NULLIF(avg_temp_c, 0)) AS avg_temp_c,
                    MAX(max_temp_c) AS max_temp_c,
                    AVG(NULLIF(avg_efficiency_pct, 0)) AS avg_efficiency_pct,
                    MAX(total_kwh_end) AS total_kwh_end
                FROM daily_summary
                {where_sql}
                GROUP BY date_local
                ORDER BY date_local ASC
                """,
                params,
            ).fetchall()

        return [
            {
                "date": r["date_local"],
                "samples": int(r["samples"] or 0),
                "energy_kwh": round(float(r["energy_kwh"] or 0.0), 2),
                "purchase_kwh": round(float(r["purchase_kwh"] or 0.0), 2),
                "feed_in_kwh": round(float(r["feed_in_kwh"] or 0.0), 2),
                "consumption_kwh": round(float(r["consumption_kwh"] or 0.0), 2),
                "peak_power_w": round(float(r["peak_power_w"] or 0.0), 1),
                "avg_power_w": round(float(r["avg_power_w"] or 0.0), 1),
                "min_grid_v": round(float(r["min_grid_v"] or 0.0), 1),
                "max_grid_v": round(float(r["max_grid_v"] or 0.0), 1),
                "avg_temp_c": round(float(r["avg_temp_c"] or 0.0), 1),
                "max_temp_c": round(float(r["max_temp_c"] or 0.0), 1),
                "avg_efficiency_pct": round(float(r["avg_efficiency_pct"] or 0.0), 2),
                "total_kwh_end": round(float(r["total_kwh_end"] or 0.0), 2),
            }
            for r in rows
        ]

    def get_operation_stats(self, config: dict[str, object], include_demo: bool = False) -> dict[str, object]:
        """Compute running days, lifetime production in MWh, CO2 reduction, and equivalent trees."""
        co2_factor = float(config.get("co2_factor_kg_per_kwh", 0.71) or 0.71)
        tree_factor = float(config.get("tree_co2_kg_per_year", 21.77) or 21.77)
        install_date_str = str(config.get("install_date") or "").strip()

        where = "" if include_demo else "WHERE is_simulated = 0"
        with self._lock, self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT
                    COUNT(DISTINCT date_local) AS active_days,
                    COALESCE(MAX(total_kwh_end), 0) AS max_total_kwh,
                    COALESCE(SUM(energy_kwh), 0) AS sum_daily_kwh,
                    MIN(date_local) AS first_date
                FROM daily_summary
                {where}
                """
            ).fetchone()

        active_days = int(row["active_days"] or 0) if row else 0
        running_days = active_days
        if install_date_str:
            try:
                inst = date.fromisoformat(install_date_str)
                running_days = max(active_days, (date.today() - inst).days + 1)
            except ValueError:
                pass

        max_total_kwh = float(row["max_total_kwh"] or 0.0) if row else 0.0
        sum_daily_kwh = float(row["sum_daily_kwh"] or 0.0) if row else 0.0
        total_kwh = max(max_total_kwh, sum_daily_kwh)
        total_mwh = round(total_kwh / 1000.0, 3)
        co2_kg = round(total_kwh * co2_factor, 1)
        co2_tons = round(co2_kg / 1000.0, 3)
        trees_planted = round(co2_kg / max(tree_factor, 1.0), 1)

        return {
            "running_days": running_days,
            "active_days": active_days,
            "total_production_kwh": round(total_kwh, 2),
            "total_production_mwh": total_mwh,
            "co2_reduction_kg": co2_kg,
            "co2_reduction_tons": co2_tons,
            "trees_planted": trees_planted,
            "co2_factor_kg_per_kwh": co2_factor,
            "first_recorded_date": row["first_date"] if row else None,
        }

    def get_report_data(
        self,
        mode: str = "day",
        ref_date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        include_demo: bool = False,
    ) -> dict[str, object]:
        """Flexible period report across Day, Month, Year, Total, and Custom X->Y cycles."""
        today = date.today()
        mode_clean = mode.lower().strip()
        if mode_clean not in ("day", "month", "year", "total", "custom"):
            mode_clean = "day"

        sim_clause = "" if include_demo else "AND is_simulated = 0"
        sim_where = "" if include_demo else "WHERE is_simulated = 0"

        series: list[dict[str, object]] = []
        unit = "kWh"
        chart_type = "bar"
        period_label = ""
        totals = {
            "production_kwh": 0.0,
            "consumption_kwh": 0.0,
            "feed_in_kwh": 0.0,
            "purchase_kwh": 0.0,
        }

        with self._lock, self._connect() as conn:
            if mode_clean == "day":
                target_day = ref_date[:10] if ref_date else today.isoformat()
                period_label = target_day
                unit = "W"
                chart_type = "area"
                rows = conn.execute(
                    f"""
                    SELECT timestamp, power_w, load_w, feed_in_w, purchase_w,
                           daily_kwh, daily_consumption_kwh, daily_feed_in_kwh, daily_purchase_kwh
                    FROM readings
                    WHERE date_local = ? {sim_clause}
                    ORDER BY ts_epoch ASC
                    """,
                    (target_day,),
                ).fetchall()
                step = max(1, len(rows) // 60)
                sampled = rows[::step] if rows else []
                if rows and sampled[-1] is not rows[-1]:
                    sampled.append(rows[-1])
                for r in sampled:
                    series.append(
                        {
                            "label": r["timestamp"][11:16],
                            "solar": round(float(r["power_w"] or 0.0), 1),
                            "consumption": round(float(r["load_w"] or 0.0), 1),
                            "feed_in": round(float(r["feed_in_w"] or 0.0), 1),
                            "purchase": round(float(r["purchase_w"] or 0.0), 1),
                        }
                    )
                if rows:
                    totals = {
                        "production_kwh": round(max(float(r["daily_kwh"] or 0.0) for r in rows), 2),
                        "consumption_kwh": round(max(float(r["daily_consumption_kwh"] or 0.0) for r in rows), 2),
                        "feed_in_kwh": round(max(float(r["daily_feed_in_kwh"] or 0.0) for r in rows), 2),
                        "purchase_kwh": round(max(float(r["daily_purchase_kwh"] or 0.0) for r in rows), 2),
                    }

            elif mode_clean == "month":
                target_month = (ref_date[:7] if ref_date and len(ref_date) >= 7 else today.strftime("%Y-%m"))
                period_label = target_month
                rows = conn.execute(
                    f"""
                    SELECT date_local,
                           MAX(energy_kwh) AS solar,
                           MAX(consumption_kwh) AS consumption,
                           MAX(feed_in_kwh) AS feed_in,
                           MAX(purchase_kwh) AS purchase
                    FROM daily_summary
                    WHERE date_local LIKE ? {sim_clause}
                    GROUP BY date_local
                    ORDER BY date_local ASC
                    """,
                    (f"{target_month}%",),
                ).fetchall()
                for r in rows:
                    s_v = round(float(r["solar"] or 0.0), 2)
                    c_v = round(float(r["consumption"] or 0.0), 2)
                    f_v = round(float(r["feed_in"] or 0.0), 2)
                    p_v = round(float(r["purchase"] or 0.0), 2)
                    series.append(
                        {"label": r["date_local"][8:10], "solar": s_v, "consumption": c_v, "feed_in": f_v, "purchase": p_v}
                    )
                    totals["production_kwh"] += s_v
                    totals["consumption_kwh"] += c_v
                    totals["feed_in_kwh"] += f_v
                    totals["purchase_kwh"] += p_v

            elif mode_clean == "year":
                target_year = (ref_date[:4] if ref_date and len(ref_date) >= 4 else str(today.year))
                period_label = target_year
                rows = conn.execute(
                    f"""
                    SELECT substr(date_local, 1, 7) AS ym,
                           SUM(energy_kwh) AS solar,
                           SUM(consumption_kwh) AS consumption,
                           SUM(feed_in_kwh) AS feed_in,
                           SUM(purchase_kwh) AS purchase
                    FROM (
                        SELECT date_local,
                               MAX(energy_kwh) AS energy_kwh,
                               MAX(consumption_kwh) AS consumption_kwh,
                               MAX(feed_in_kwh) AS feed_in_kwh,
                               MAX(purchase_kwh) AS purchase_kwh
                        FROM daily_summary
                        WHERE date_local LIKE ? {sim_clause}
                        GROUP BY date_local
                    )
                    GROUP BY ym
                    ORDER BY ym ASC
                    """,
                    (f"{target_year}%",),
                ).fetchall()
                for r in rows:
                    s_v = round(float(r["solar"] or 0.0), 2)
                    c_v = round(float(r["consumption"] or 0.0), 2)
                    f_v = round(float(r["feed_in"] or 0.0), 2)
                    p_v = round(float(r["purchase"] or 0.0), 2)
                    series.append(
                        {"label": r["ym"], "solar": s_v, "consumption": c_v, "feed_in": f_v, "purchase": p_v}
                    )
                    totals["production_kwh"] += s_v
                    totals["consumption_kwh"] += c_v
                    totals["feed_in_kwh"] += f_v
                    totals["purchase_kwh"] += p_v

            elif mode_clean == "total":
                period_label = "All Years"
                rows = conn.execute(
                    f"""
                    SELECT substr(date_local, 1, 4) AS yr,
                           SUM(energy_kwh) AS solar,
                           SUM(consumption_kwh) AS consumption,
                           SUM(feed_in_kwh) AS feed_in,
                           SUM(purchase_kwh) AS purchase
                    FROM (
                        SELECT date_local,
                               MAX(energy_kwh) AS energy_kwh,
                               MAX(consumption_kwh) AS consumption_kwh,
                               MAX(feed_in_kwh) AS feed_in_kwh,
                               MAX(purchase_kwh) AS purchase_kwh
                        FROM daily_summary
                        {sim_where}
                        GROUP BY date_local
                    )
                    GROUP BY yr
                    ORDER BY yr ASC
                    """
                ).fetchall()
                for r in rows:
                    s_v = round(float(r["solar"] or 0.0), 2)
                    c_v = round(float(r["consumption"] or 0.0), 2)
                    f_v = round(float(r["feed_in"] or 0.0), 2)
                    p_v = round(float(r["purchase"] or 0.0), 2)
                    series.append(
                        {"label": r["yr"], "solar": s_v, "consumption": c_v, "feed_in": f_v, "purchase": p_v}
                    )
                    totals["production_kwh"] += s_v
                    totals["consumption_kwh"] += c_v
                    totals["feed_in_kwh"] += f_v
                    totals["purchase_kwh"] += p_v

            else:  # custom cycle from date_from to date_to
                d_to = date_to[:10] if date_to else today.isoformat()
                d_from = date_from[:10] if date_from else (today - timedelta(days=29)).isoformat()
                if d_from > d_to:
                    d_from, d_to = d_to, d_from
                period_label = f"{d_from} to {d_to}"
                rows = conn.execute(
                    f"""
                    SELECT date_local,
                           MAX(energy_kwh) AS solar,
                           MAX(consumption_kwh) AS consumption,
                           MAX(feed_in_kwh) AS feed_in,
                           MAX(purchase_kwh) AS purchase
                    FROM daily_summary
                    WHERE date_local >= ? AND date_local <= ? {sim_clause}
                    GROUP BY date_local
                    ORDER BY date_local ASC
                    """,
                    (d_from, d_to),
                ).fetchall()
                for r in rows:
                    s_v = round(float(r["solar"] or 0.0), 2)
                    c_v = round(float(r["consumption"] or 0.0), 2)
                    f_v = round(float(r["feed_in"] or 0.0), 2)
                    p_v = round(float(r["purchase"] or 0.0), 2)
                    series.append(
                        {"label": r["date_local"][5:], "solar": s_v, "consumption": c_v, "feed_in": f_v, "purchase": p_v}
                    )
                    totals["production_kwh"] += s_v
                    totals["consumption_kwh"] += c_v
                    totals["feed_in_kwh"] += f_v
                    totals["purchase_kwh"] += p_v

        totals = {k: round(v, 2) for k, v in totals.items()}
        return {
            "mode": mode_clean,
            "period_label": period_label,
            "unit": unit,
            "chart_type": chart_type,
            "totals": totals,
            "series": series,
        }

    def get_archive_health(self, include_demo: bool = False) -> dict[str, object]:
        today_str = datetime.now().strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            where = "" if include_demo else "WHERE is_simulated = 0"
            agg = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS cnt,
                    MIN(timestamp) AS oldest,
                    MAX(timestamp) AS newest,
                    MIN(ts_epoch) AS min_ep,
                    MAX(ts_epoch) AS max_ep,
                    COALESCE(MAX(power_w), 0) AS lifetime_peak
                FROM readings {where}
                """
            ).fetchone()
            demo_count = conn.execute("SELECT COUNT(*) FROM readings WHERE is_simulated = 1").fetchone()[0]
            rollup_where = "" if include_demo else "WHERE is_simulated = 0"
            rollup_count = conn.execute(
                f"SELECT COUNT(DISTINCT date_local) FROM daily_summary {rollup_where}"
            ).fetchone()[0]
            today_where = (
                "WHERE date_local = ?" if include_demo else "WHERE date_local = ? AND is_simulated = 0"
            )
            peak_today_row = conn.execute(
                f"SELECT COALESCE(MAX(power_w), 0) FROM readings {today_where}",
                (today_str,),
            ).fetchone()
            integrity = conn.execute("PRAGMA quick_check;").fetchone()[0]

        min_ep = agg["min_ep"]
        max_ep = agg["max_ep"]
        span_days = round((max_ep - min_ep) / 86400.0, 2) if (min_ep and max_ep and max_ep >= min_ep) else 0.0
        db_size_kb = round(os.path.getsize(self.db_path) / 1024, 1) if self.db_path.is_file() else 0.0

        return {
            "integrity_ok": integrity == "ok",
            "integrity_message": str(integrity),
            "total_readings": int(agg["cnt"] or 0),
            "demo_readings": int(demo_count or 0),
            "daily_rollups": int(rollup_count or 0),
            "oldest_timestamp": agg["oldest"],
            "newest_timestamp": agg["newest"],
            "span_days": span_days,
            "peak_power_today_w": round(float(peak_today_row[0] or 0.0), 1),
            "lifetime_peak_w": round(float(agg["lifetime_peak"] or 0.0), 1),
            "db_size_kb": db_size_kb,
        }

    def export_csv(
        self,
        range_key: str = "all",
        granularity: str = "raw",
        include_demo: bool = False,
    ) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)

        if granularity == "daily":
            days_map = {"7d": 7, "30d": 30, "1y": 365, "all": None, "24h": 2, "6h": 1, "1h": 1}
            rows = self.get_daily_rollups(days=days_map.get(range_key), include_demo=include_demo)
            writer.writerow(
                [
                    "date",
                    "samples",
                    "energy_kwh",
                    "consumption_kwh",
                    "feed_in_kwh",
                    "purchase_kwh",
                    "peak_power_w",
                    "avg_power_w",
                    "min_grid_v",
                    "max_grid_v",
                    "avg_temp_c",
                    "max_temp_c",
                    "avg_efficiency_pct",
                    "total_kwh_end",
                ]
            )
            for r in rows:
                writer.writerow(
                    [
                        r["date"],
                        r["samples"],
                        r["energy_kwh"],
                        r["consumption_kwh"],
                        r["feed_in_kwh"],
                        r["purchase_kwh"],
                        r["peak_power_w"],
                        r["avg_power_w"],
                        r["min_grid_v"],
                        r["max_grid_v"],
                        r["avg_temp_c"],
                        r["max_temp_c"],
                        r["avg_efficiency_pct"],
                        r["total_kwh_end"],
                    ]
                )
            return buf.getvalue()

        delta = RANGE_DELTAS.get(range_key)
        clauses: list[str] = []
        params: list[object] = []
        if delta is not None:
            clauses.append("ts_epoch >= ?")
            params.append((datetime.now(timezone.utc) - delta).timestamp())
        if not include_demo:
            clauses.append("is_simulated = 0")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock, self._connect() as conn:
            if granularity == "hourly":
                rows = conn.execute(
                    f"""
                    SELECT
                        substr(ts_utc, 1, 13) || ':00:00Z' AS hour_utc,
                        COUNT(*) AS samples,
                        ROUND(AVG(power_w), 2) AS avg_power_w,
                        ROUND(MAX(power_w), 2) AS peak_power_w,
                        ROUND(AVG(dc_power_w), 2) AS avg_dc_power_w,
                        ROUND(AVG(load_w), 2) AS avg_load_w,
                        ROUND(AVG(feed_in_w), 2) AS avg_feed_in_w,
                        ROUND(AVG(purchase_w), 2) AS avg_purchase_w,
                        ROUND(AVG(CASE WHEN efficiency_pct > 0 THEN efficiency_pct END), 2) AS avg_efficiency_pct,
                        ROUND(MAX(daily_kwh), 3) AS daily_kwh,
                        ROUND(MAX(total_kwh), 2) AS total_kwh,
                        ROUND(AVG(NULLIF(grid_v, 0)), 2) AS avg_grid_v,
                        ROUND(AVG(NULLIF(grid_hz, 0)), 3) AS avg_grid_hz,
                        ROUND(AVG(NULLIF(temp_c, 0)), 2) AS avg_temp_c
                    FROM readings
                    {where_sql}
                    GROUP BY hour_utc
                    ORDER BY hour_utc ASC
                    """,
                    params,
                ).fetchall()
                writer.writerow(
                    [
                        "hour_utc",
                        "samples",
                        "avg_power_w",
                        "peak_power_w",
                        "avg_dc_power_w",
                        "avg_load_w",
                        "avg_feed_in_w",
                        "avg_purchase_w",
                        "avg_efficiency_pct",
                        "daily_kwh",
                        "total_kwh",
                        "avg_grid_v",
                        "avg_grid_hz",
                        "avg_temp_c",
                    ]
                )
                for r in rows:
                    writer.writerow([r[k] for k in r.keys()])
                return buf.getvalue()

            rows = conn.execute(
                f"SELECT * FROM readings {where_sql} ORDER BY ts_epoch ASC",
                params,
            ).fetchall()

        writer.writerow(
            [
                "timestamp_local",
                "timestamp_utc",
                "unix_epoch",
                "profile_id",
                "mode",
                "power_w",
                "dc_power_w",
                "pv1_w",
                "pv2_w",
                "pv1_v",
                "pv1_a",
                "pv2_v",
                "pv2_a",
                "efficiency_pct",
                "load_w",
                "feed_in_w",
                "purchase_w",
                "daily_kwh",
                "daily_consumption_kwh",
                "daily_feed_in_kwh",
                "daily_purchase_kwh",
                "total_kwh",
                "grid_v",
                "grid_hz",
                "grid_a",
                "temp_c",
                "state",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r["timestamp"],
                    r["ts_utc"],
                    round(float(r["ts_epoch"]), 3),
                    r["profile_id"],
                    "demo" if r["is_simulated"] else "live",
                    r["power_w"],
                    r["dc_power_w"],
                    r["pv1_w"],
                    r["pv2_w"],
                    r["pv1_v"],
                    r["pv1_a"],
                    r["pv2_v"],
                    r["pv2_a"],
                    r["efficiency_pct"],
                    r["load_w"],
                    r["feed_in_w"],
                    r["purchase_w"],
                    r["daily_kwh"],
                    r["daily_consumption_kwh"],
                    r["daily_feed_in_kwh"],
                    r["daily_purchase_kwh"],
                    r["total_kwh"],
                    r["grid_v"],
                    r["grid_hz"],
                    r["grid_a"],
                    r["temp_c"],
                    r["state"],
                ]
            )
        return buf.getvalue()

    def export_ndjson(self, range_key: str = "all", include_demo: bool = False) -> str:
        delta = RANGE_DELTAS.get(range_key)
        clauses: list[str] = []
        params: list[object] = []
        if delta is not None:
            clauses.append("ts_epoch >= ?")
            params.append((datetime.now(timezone.utc) - delta).timestamp())
        if not include_demo:
            clauses.append("is_simulated = 0")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        lines: list[str] = []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM readings {where_sql} ORDER BY ts_epoch ASC",
                params,
            ).fetchall()
            for r in rows:
                record = {
                    "timestamp_local": r["timestamp"],
                    "timestamp_utc": r["ts_utc"],
                    "unix_epoch": round(float(r["ts_epoch"]), 3),
                    "profile_id": r["profile_id"],
                    "mode": "demo" if r["is_simulated"] else "live",
                    "power_w": r["power_w"],
                    "dc_power_w": r["dc_power_w"],
                    "pv1_w": r["pv1_w"],
                    "pv2_w": r["pv2_w"],
                    "pv1_v": r["pv1_v"],
                    "pv1_a": r["pv1_a"],
                    "pv2_v": r["pv2_v"],
                    "pv2_a": r["pv2_a"],
                    "efficiency_pct": r["efficiency_pct"],
                    "load_w": r["load_w"],
                    "feed_in_w": r["feed_in_w"],
                    "purchase_w": r["purchase_w"],
                    "daily_kwh": r["daily_kwh"],
                    "daily_consumption_kwh": r["daily_consumption_kwh"],
                    "daily_feed_in_kwh": r["daily_feed_in_kwh"],
                    "daily_purchase_kwh": r["daily_purchase_kwh"],
                    "total_kwh": r["total_kwh"],
                    "grid_v": r["grid_v"],
                    "grid_hz": r["grid_hz"],
                    "grid_a": r["grid_a"],
                    "temp_c": r["temp_c"],
                    "state": r["state"],
                    "registers": json.loads(r["metrics_json"]),
                }
                lines.append(json.dumps(record, separators=(",", ":")))
        return "\n".join(lines) + ("\n" if lines else "")

    def create_sqlite_backup_bytes(self) -> bytes:
        """Create an atomic online SQLite backup snapshot safe during live writes."""
        fd, tmp_name = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            with self._lock, self._connect() as src:
                dst = sqlite3.connect(str(tmp_path))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            return tmp_path.read_bytes()
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def import_records(self, fmt: str, content: str) -> dict[str, int]:
        """Import and deduplicate records from RayPacket CSV or NDJSON archives."""
        records: list[dict[str, object]] = []
        fmt_clean = fmt.lower().strip()
        if fmt_clean == "ndjson":
            for line in content.splitlines():
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    records.append(obj)
        elif fmt_clean == "csv":
            reader = csv.DictReader(io.StringIO(content))
            for row in reader:
                records.append(dict(row))
        else:
            raise ValueError("Unsupported import format. Use 'csv' or 'ndjson'.")

        inserted = 0
        skipped = 0
        touched_days: set[tuple[str, int]] = set()

        with self._lock, self._connect() as conn:
            for rec in records:
                ts_local = str(rec.get("timestamp_local") or rec.get("timestamp") or "").strip()
                ts_utc = str(rec.get("timestamp_utc") or rec.get("ts_utc") or "").strip()
                if not ts_local and not ts_utc:
                    skipped += 1
                    continue
                if not ts_utc:
                    ts_utc = ts_local + "Z"
                if not ts_local:
                    ts_local = ts_utc.replace("Z", "")[:19]

                raw_ep = rec.get("unix_epoch") or rec.get("ts_epoch")
                if raw_ep not in (None, ""):
                    ts_epoch = float(raw_ep)
                else:
                    try:
                        parsed_dt = datetime.fromisoformat(ts_utc.replace("Z", "+00:00"))
                        ts_epoch = parsed_dt.timestamp()
                    except ValueError:
                        skipped += 1
                        continue

                date_local = ts_local[:10]
                profile_id = str(rec.get("profile_id") or "sofar_ktlx")
                mode_val = str(rec.get("mode", "live")).lower()
                is_sim_int = 1 if mode_val == "demo" else 0

                regs = rec.get("registers", [])
                metrics_json = json.dumps(regs) if isinstance(regs, list) else "[]"

                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO readings (
                        timestamp, ts_utc, ts_epoch, date_local, profile_id, is_simulated,
                        power_w, dc_power_w, pv1_w, pv2_w, pv1_v, pv1_a, pv2_v, pv2_a,
                        efficiency_pct, load_w, feed_in_w, purchase_w,
                        daily_kwh, daily_purchase_kwh, daily_feed_in_kwh, daily_consumption_kwh,
                        total_kwh, grid_v, grid_hz, grid_a, temp_c, state, has_meter, metrics_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ts_local,
                        ts_utc,
                        ts_epoch,
                        date_local,
                        profile_id,
                        is_sim_int,
                        float(rec.get("power_w") or 0.0),
                        float(rec.get("dc_power_w") or 0.0),
                        float(rec.get("pv1_w") or 0.0),
                        float(rec.get("pv2_w") or 0.0),
                        float(rec.get("pv1_v") or 0.0),
                        float(rec.get("pv1_a") or 0.0),
                        float(rec.get("pv2_v") or 0.0),
                        float(rec.get("pv2_a") or 0.0),
                        float(rec.get("efficiency_pct") or 0.0),
                        float(rec.get("load_w") or 0.0),
                        float(rec.get("feed_in_w") or 0.0),
                        float(rec.get("purchase_w") or 0.0),
                        float(rec.get("daily_kwh") or 0.0),
                        float(rec.get("daily_purchase_kwh") or 0.0),
                        float(rec.get("daily_feed_in_kwh") or 0.0),
                        float(rec.get("daily_consumption_kwh") or 0.0),
                        float(rec.get("total_kwh") or 0.0),
                        float(rec.get("grid_v") or 0.0),
                        float(rec.get("grid_hz") or 0.0),
                        float(rec.get("grid_a") or 0.0),
                        float(rec.get("temp_c") or 0.0),
                        str(rec.get("state") or ""),
                        1 if float(rec.get("load_w") or 0.0) > 0 else 0,
                        metrics_json,
                    ),
                )
                if cur.rowcount and cur.rowcount > 0:
                    inserted += 1
                    touched_days.add((date_local, is_sim_int))
                else:
                    skipped += 1

            for d_str, sim_i in touched_days:
                self._refresh_daily_rollup(conn, d_str, sim_i)

        return {"inserted": inserted, "skipped": skipped}

    def vacuum(self) -> dict[str, float]:
        before_kb = round(os.path.getsize(self.db_path) / 1024, 1) if self.db_path.is_file() else 0.0
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.execute("VACUUM;")
            finally:
                conn.close()
        after_kb = round(os.path.getsize(self.db_path) / 1024, 1) if self.db_path.is_file() else 0.0
        return {"before_kb": before_kb, "after_kb": after_kb}

    def clear_readings(self, only_demo: bool = True) -> int:
        with self._lock, self._connect() as conn:
            if only_demo:
                cur = conn.execute("DELETE FROM readings WHERE is_simulated = 1")
                conn.execute("DELETE FROM daily_summary WHERE is_simulated = 1")
            else:
                cur = conn.execute("DELETE FROM readings")
                conn.execute("DELETE FROM daily_summary")
            return int(cur.rowcount or 0)
