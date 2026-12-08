"""Unit and integration tests for RayPacket protocol, analytics, archive, and HTTP API."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from raypacket.analytics import compute_distribution, compute_solar_position, compute_window_analytics
from raypacket.poller import TelemetryPoller
from raypacket.profiles import decode_profile_registers, generate_demo_registers, get_profile
from raypacket.protocol import (
    ProtocolError,
    build_modbus_read_request,
    build_simulated_v5_reply,
    build_solarman_v5_frame,
    modbus_crc16,
    unwrap_solarman_v5_reply,
)
from raypacket.server import create_server
from raypacket.storage import ConfigStore, TelemetryStore


class ProtocolTests(unittest.TestCase):
    def test_modbus_read_request_and_crc(self) -> None:
        frame = build_modbus_read_request(slave_id=1, function_code=0x03, start_register=0x0000, count=1)
        self.assertEqual(frame.hex(" "), "01 03 00 00 00 01 84 0a")
        self.assertEqual(modbus_crc16(bytes.fromhex("01 03 00 00 00 01")), 0x0A84)

    def test_read_only_enforcement(self) -> None:
        with self.assertRaises(ValueError):
            build_modbus_read_request(1, 0x06, 0x0000, 1)
        with self.assertRaises(ValueError):
            build_modbus_read_request(1, 0x10, 0x0000, 1)

    def test_v5_roundtrip_and_error_detection(self) -> None:
        modbus = build_modbus_read_request(1, 0x03, 0x0000, 2)
        v5_req = build_solarman_v5_frame(1234567890, modbus, sequence=1)
        self.assertEqual(len(v5_req), 36)
        self.assertEqual(v5_req[0], 0xA5)
        self.assertEqual(v5_req[-1], 0x15)

        reply = build_simulated_v5_reply(1234567890, [3456, 825], slave_id=1, function_code=0x03)
        _, reg_bytes = unwrap_solarman_v5_reply(reply)
        self.assertEqual(reg_bytes.hex(" "), "0d 80 03 39")

        bad_checksum = bytearray(reply)
        bad_checksum[-2] ^= 0xFF
        with self.assertRaises(ProtocolError):
            unwrap_solarman_v5_reply(bytes(bad_checksum))


class AnalyticsTests(unittest.TestCase):
    def test_distribution_percentiles_and_std(self) -> None:
        dist = compute_distribution([10.0, 20.0, 30.0, 40.0, 50.0])
        self.assertEqual(dist["min"], 10.0)
        self.assertEqual(dist["p50"], 30.0)
        self.assertEqual(dist["mean"], 30.0)
        self.assertEqual(dist["max"], 50.0)
        self.assertGreater(dist["std"], 15.0)

    def test_noaa_solar_position_midday(self) -> None:
        # Equator at solar noon on March equinox (approx 12:07 UTC at lon 0)
        dt = datetime(2026, 3, 20, 12, 7, 0, tzinfo=timezone.utc)
        pos = compute_solar_position(0.0, 0.0, dt_utc=dt)
        self.assertTrue(pos["configured"])
        self.assertTrue(pos["is_daylight"])
        self.assertGreater(pos["elevation_deg"], 85.0)
        self.assertGreater(pos["clear_sky_ghi_wm2"], 950.0)


class ArchiveAndApiTests(unittest.TestCase):
    def test_all_profiles_decode_efficiency_and_dc_power(self) -> None:
        for pid in ("sofar_ktlx", "deye_sunsynk", "growatt_min_spf", "generic_solarman"):
            profile = get_profile(pid)
            raw = generate_demo_registers(pid, solar_factor=0.75)
            decoded = decode_profile_registers(profile, raw)
            self.assertIn("summary", decoded)
            self.assertGreater(len(decoded["metrics"]), 0)

    def test_lifetime_archive_export_import_dedupe_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            cfg = ConfigStore(p / "config.json")
            store = TelemetryStore(p / "raypacket.db")
            poller = TelemetryPoller(cfg, store)

            # Zero personal defaults
            self.assertEqual(cfg.get()["logger_ip"], "")
            self.assertEqual(cfg.get()["logger_serial"], 0)

            cfg.update({"demo_mode": True, "rated_kwp": 8.8, "latitude": 28.6, "longitude": 77.2})
            seeded = poller.seed_demo_history()
            self.assertGreater(seeded, 30)

            # Daily rollups populated
            rollups = store.get_daily_rollups(days=30, include_demo=True)
            self.assertGreaterEqual(len(rollups), 6)

            # Exports work in raw CSV, hourly CSV, daily CSV, NDJSON, and atomic SQLite backup
            raw_csv = store.export_csv("all", "raw", include_demo=True)
            self.assertIn("timestamp_utc", raw_csv)
            self.assertIn("efficiency_pct", raw_csv)
            self.assertIn("hour_utc", store.export_csv("all", "hourly", include_demo=True))
            self.assertIn("energy_kwh", store.export_csv("all", "daily", include_demo=True))
            ndjson = store.export_ndjson("all", include_demo=True)
            self.assertGreater(len(ndjson.strip().splitlines()), 30)

            backup_bytes = store.create_sqlite_backup_bytes()
            backup_file = p / "backup_check.db"
            backup_file.write_bytes(backup_bytes)
            conn = sqlite3.connect(str(backup_file))
            try:
                cnt = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
                self.assertEqual(cnt, seeded)
            finally:
                conn.close()

            # Import deduplication test: re-importing identical NDJSON skips all duplicates
            imp1 = store.import_records("ndjson", ndjson)
            self.assertEqual(imp1["inserted"], 0)
            self.assertEqual(imp1["skipped"], seeded)

            # Import into a fresh DB restores every record cleanly
            store2 = TelemetryStore(p / "restored.db")
            imp2 = store2.import_records("ndjson", ndjson)
            self.assertEqual(imp2["inserted"], seeded)

            # Window analytics computes trapezoidal kWh & percentiles
            hist = store.get_history("24h", include_demo=True)
            an = compute_window_analytics(hist, cfg.get())
            self.assertGreater(an["sample_count"], 20)
            self.assertGreater(an["energy"]["integrated_kwh"], 0.0)
            self.assertTrue(an["solar_geometry"]["configured"])

            # Vacuum succeeds
            vac = store.vacuum()
            self.assertGreater(vac["after_kb"], 0.0)

    def test_http_server_all_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server, poller = create_server("127.0.0.1", 0, Path(tmp))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                health = json.loads(opener.open(f"{base}/api/health").read())
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["app"], "RayPacket")

                html = opener.open(f"{base}/").read().decode("utf-8")
                self.assertIn("RayPacket", html)
                self.assertIn('<div id="root">', html)

                req_seed = urllib.request.Request(
                    f"{base}/api/demo/seed", data=b"{}", headers={"Content-Type": "application/json"}
                )
                seed_res = json.loads(opener.open(req_seed).read())
                self.assertTrue(seed_res["ok"])
                poller.stop()

                hist_res = json.loads(opener.open(f"{base}/api/history?range=24h&granularity=5m").read())
                self.assertIn("analytics", hist_res)
                self.assertGreater(len(hist_res["readings"]), 5)

                daily_res = json.loads(opener.open(f"{base}/api/daily?days=30").read())
                self.assertGreaterEqual(len(daily_res["rollups"]), 5)

                # Test flexible Reports API across all 5 period modes
                for mode in ("day", "month", "year", "total", "custom"):
                    rep = json.loads(opener.open(f"{base}/api/report?mode={mode}").read())
                    self.assertEqual(rep["mode"], mode)
                    self.assertIn("totals", rep)
                    self.assertIn("operation", rep)
                    self.assertGreater(rep["operation"]["running_days"], 0)
                    self.assertGreater(rep["operation"]["total_production_mwh"], 0)
                    self.assertGreater(rep["operation"]["co2_reduction_kg"], 0)
                    self.assertGreater(rep["operation"]["trees_planted"], 0)

                # Test Devices API
                devs = json.loads(opener.open(f"{base}/api/devices").read())
                self.assertIn("inverter", devs)
                self.assertIn("logger", devs)
                self.assertIn("serial_number", devs["inverter"])
                self.assertIn("serial_number", devs["logger"])

                openui_res = json.loads(opener.open(f"{base}/api/openui/spec?range=24h").read())
                self.assertEqual(openui_res["topic"], "overview")
                self.assertIn("root = Stack(", openui_res["spec"])
                self.assertIn("AreaChart(", openui_res["spec"])
                self.assertIn("Table(", openui_res["spec"])

                for q_str, expected_topic in (
                    ("pv string balance", "pv"),
                    ("grid voltage", "grid"),
                    ("thermal efficiency", "thermal"),
                    ("daily yield", "yield"),
                    ("archive health", "archive"),
                ):
                    q_res = json.loads(
                        opener.open(f"{base}/api/openui/spec?range=24h&q={q_str.replace(' ', '%20')}").read()
                    )
                    self.assertEqual(q_res["topic"], expected_topic)
                    self.assertIn("root = Stack(", q_res["spec"])

                csv_out = opener.open(f"{base}/api/export.csv?range=all&granularity=raw").read().decode("utf-8")
                self.assertIn("timestamp_utc", csv_out)

                ndjson_out = opener.open(f"{base}/api/export.ndjson?range=all").read().decode("utf-8")
                self.assertIn('"registers":', ndjson_out)

                db_bytes = opener.open(f"{base}/api/backup.db").read()
                self.assertTrue(db_bytes.startswith(b"SQLite format 3"))
            finally:
                poller.stop()
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
