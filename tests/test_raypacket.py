"""Unit and integration tests for RayPacket protocol, analytics, archive, and HTTP API."""

from __future__ import annotations

import json
import socket
import sqlite3
import struct
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from raypacket.analytics import compute_distribution, compute_solar_position, compute_window_analytics
from raypacket.poller import TelemetryPoller
from raypacket.profiles import (
    PROFILES,
    RegisterDef,
    coalesce_read_blocks,
    decode_ascii_registers,
    decode_bitmask,
    decode_profile_registers,
    detect_profile_from_client,
    encode_ascii_registers,
    generate_demo_registers,
    get_profile,
)
from raypacket.protocol import (
    ModbusRtuOverTcpClient,
    ModbusTcpClient,
    ProtocolError,
    ReadBlockResult,
    SolarmanV5Client,
    build_modbus_read_request,
    build_modbus_tcp_request,
    build_simulated_modbus_tcp_reply,
    build_simulated_v5_reply,
    build_solarman_v5_frame,
    create_inverter_client,
    modbus_crc16,
    parse_udp_discovery_reply,
    unwrap_modbus_tcp_reply,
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

    def test_modbus_tcp_and_rtu_transports_read_only(self) -> None:
        tcp_req = build_modbus_tcp_request(transaction_id=7, slave_id=1, function_code=0x03, start_register=10, count=2)
        self.assertEqual(len(tcp_req), 12)
        with self.assertRaises(ValueError):
            build_modbus_tcp_request(7, 1, 0x06, 10, 1)
        with self.assertRaises(ValueError):
            build_modbus_tcp_request(7, 1, 0x10, 10, 1)

        tcp_rep = build_simulated_modbus_tcp_reply([5000, 2315], transaction_id=7, slave_id=1, function_code=0x03)
        _, reg_bytes = unwrap_modbus_tcp_reply(tcp_rep, expected_tx_id=7)
        self.assertEqual(reg_bytes.hex(" "), "13 88 09 0b")

        with self.assertRaises(ProtocolError):
            unwrap_modbus_tcp_reply(tcp_rep, expected_tx_id=99)

        self.assertIsInstance(
            create_inverter_client({"transport": "solarman_v5", "logger_ip": "127.0.0.1", "logger_serial": 123}),
            SolarmanV5Client,
        )
        self.assertIsInstance(
            create_inverter_client({"transport": "modbus_tcp", "logger_ip": "127.0.0.1", "logger_port": 502}),
            ModbusTcpClient,
        )
        self.assertIsInstance(
            create_inverter_client({"transport": "modbus_rtu_tcp", "logger_ip": "127.0.0.1", "logger_port": 502}),
            ModbusRtuOverTcpClient,
        )

    def test_multi_probe_udp_discovery_parser(self) -> None:
        r1 = parse_udp_discovery_reply("192.168.1.50,AABBCCDDEEFF,2900012345", "192.168.1.50", "udp-48899 (WIFIKIT)")
        self.assertIsNotNone(r1)
        self.assertEqual(r1["serial"], 2900012345)  # type: ignore[index]
        self.assertEqual(r1["method"], "udp-48899 (WIFIKIT)")  # type: ignore[index]

        r2 = parse_udp_discovery_reply("192.168.1.51,112233445566,HF-LPB100", "192.168.1.51", "udp-48899 (HF-A11)")
        self.assertIsNotNone(r2)
        self.assertIsNone(r2["serial"])  # type: ignore[index]
        self.assertEqual(r2["model"], "HF-LPB100")  # type: ignore[index]

        self.assertIsNone(parse_udp_discovery_reply("HF-A11ASSISTHREAD", "192.168.1.1", "udp-48899 (HF-A11)"))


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
        self.assertGreaterEqual(len(PROFILES), 8)
        for pid in PROFILES:
            profile = get_profile(pid)
            raw = generate_demo_registers(pid, solar_factor=0.75)
            decoded = decode_profile_registers(profile, raw)
            self.assertIn("summary", decoded)
            self.assertGreater(len(decoded["metrics"]), 0)

    def test_ascii_bitmask_coalescing_and_auto_detection(self) -> None:
        words = encode_ascii_registers("DY2208DEMO", 5)
        reg_map = {3 + i: w for i, w in enumerate(words)}
        self.assertEqual(decode_ascii_registers(reg_map, 3, 5), "DY2208DEMO")

        self.assertEqual(decode_bitmask(0, {0: "Over-Voltage"}), "None")
        self.assertEqual(decode_bitmask(0b101, {0: "Over-Voltage", 2: "Over-Freq"}), "Over-Voltage, Over-Freq")

        regs = [
            RegisterDef(key="a", label="A", address=10),
            RegisterDef(key="b", label="B", address=15),
            RegisterDef(key="c", label="C", address=200, size=2),
        ]
        blocks = coalesce_read_blocks(regs, default_function_code=0x03, max_gap=16, max_span=60)
        self.assertEqual(len(blocks), 2)
        self.assertEqual((blocks[0].start, blocks[0].count), (10, 6))
        self.assertEqual((blocks[1].start, blocks[1].count), (200, 2))

        # Mock client returning Deye 3-phase registers + ASCII SN
        demo_3p = generate_demo_registers("deye_sunsynk_3p", solar_factor=0.7)

        class _FakeClient:
            def read_registers(self, start_register: int, count: int, function_code: int = 0x03) -> ReadBlockResult:
                if function_code != 0x03:
                    raise ProtocolError("Not FC04")
                sub = {a: demo_3p[a] for a in range(start_register, start_register + count) if a in demo_3p}
                if not sub:
                    raise ProtocolError("No regs")
                return ReadBlockResult(start_register, sub, "", "", 1.0)

        det = detect_profile_from_client(_FakeClient())
        self.assertTrue(det["ok"])
        self.assertEqual(det["matched_profile_id"], "deye_sunsynk_3p")
        self.assertEqual(det["inverter_sn"], "DY3P24DEMO")
        self.assertEqual(det["confidence"], "high")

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
                health_resp = opener.open(f"{base}/api/health")
                self.assertEqual(health_resp.headers.get("Access-Control-Allow-Origin"), "*")
                health = json.loads(health_resp.read())
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["app"], "RayPacket")

                opt_req = urllib.request.Request(f"{base}/api/status", method="OPTIONS")
                with opener.open(opt_req) as opt_resp:
                    self.assertEqual(opt_resp.status, 204)
                    self.assertEqual(opt_resp.headers.get("Access-Control-Allow-Origin"), "*")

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

                # Test Devices API & Detect Profile API
                devs = json.loads(opener.open(f"{base}/api/devices").read())
                self.assertIn("inverter", devs)
                self.assertIn("logger", devs)
                self.assertIn("serial_number", devs["inverter"])
                self.assertIn("serial_number", devs["logger"])

                req_det = urllib.request.Request(
                    f"{base}/api/detect-profile", data=b"{}", headers={"Content-Type": "application/json"}
                )
                det_res = json.loads(opener.open(req_det).read())
                self.assertTrue(det_res["ok"])
                self.assertIn("matched_profile_id", det_res)

                req_tr = urllib.request.Request(
                    f"{base}/api/config",
                    data=json.dumps({"transport": "modbus_tcp", "logger_port": 502}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                tr_res = json.loads(opener.open(req_tr).read())
                self.assertTrue(tr_res["ok"])
                self.assertEqual(tr_res["config"]["transport"], "modbus_tcp")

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

    def test_open_pv1_bleed_3phase_and_optional_block_caching(self) -> None:
        # 1. Verify open PV1 terminal capacitive bleed (86.6V, 0.02A) stays 0.0W when hardware pv1_power (0x000A) is 0
        sofar = get_profile("sofar_ktlx")
        raw = generate_demo_registers("sofar_ktlx", solar_factor=0.75)
        raw[0x0006] = 866   # 86.6 V
        raw[0x0007] = 2     # 0.02 A
        raw[0x000A] = 0     # 0 W explicitly reported by inverter
        decoded = decode_profile_registers(sofar, raw)
        self.assertEqual(decoded["summary"]["pv1_w"], 0.0)
        self.assertGreater(decoded["summary"]["pv2_w"], 1000.0)

        # Verify L1, L2, L3 3-phase grid metrics are all decoded from the 28-register block
        metric_keys = {m["key"] for m in decoded["metrics"]}
        self.assertTrue({"grid_voltage", "grid_current", "grid_voltage_l2", "grid_current_l2", "grid_voltage_l3", "grid_current_l3"}.issubset(metric_keys))

        # Meanwhile profiles without dedicated pv1_w (Growatt) still derive pv1_w = V * I
        growatt = get_profile("growatt_min_spf")
        g_decoded = decode_profile_registers(growatt, generate_demo_registers("growatt_min_spf", solar_factor=0.7))
        self.assertGreater(g_decoded["summary"]["pv1_w"], 500.0)

        # 2. Verify transient TCP reset retry + caching of unsupported optional block (0x2002)
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        port = srv.getsockname()[1]
        conn_log: list[int] = []
        dropped_first = {"done": False}
        stop_flag = {"stop": False}

        def _mock_stick() -> None:
            srv.settimeout(0.3)
            while not stop_flag["stop"]:
                try:
                    c, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with c:
                    req = c.recv(1024)
                    if len(req) < 34:
                        continue
                    start_addr = struct.unpack(">H", req[28:30])[0]
                    conn_log.append(start_addr)
                    if not dropped_first["done"]:
                        dropped_first["done"] = True
                        # Simulate transient Wi-Fi stick reset (empty reply)
                        continue
                    if start_addr == 8194:
                        # Simulate Modbus exception 0x02 (Illegal Data Address) on optional SN block
                        exc_pdu = bytes([1, 0x83, 0x02])
                        modbus_err = exc_pdu + struct.pack("<H", modbus_crc16(exc_pdu))
                        v5_payload = struct.pack("<BBIII", 0x02, 0x01, 0, 0, 0) + modbus_err
                        v5_hdr = struct.pack("<HHHI", len(v5_payload), 0x1510, 1, 1234567890)
                        body = v5_hdr + v5_payload
                        c.sendall(b"\xa5" + body + bytes([sum(body) & 0xFF, 0x15]))
                    else:
                        vals = [raw.get(i, 0) for i in range(28)]
                        c.sendall(build_simulated_v5_reply(1234567890, vals, slave_id=1, function_code=0x03))

        t = threading.Thread(target=_mock_stick, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp)
                cfg = ConfigStore(p / "config.json")
                cfg.update(
                    {
                        "logger_ip": "127.0.0.1",
                        "logger_port": port,
                        "logger_serial": 1234567890,
                        "profile_id": "sofar_ktlx",
                        "timeout_seconds": 1.5,
                        "demo_mode": False,
                    }
                )
                store = TelemetryStore(p / "rp.db")
                poller = TelemetryPoller(cfg, store)

                # Poll 1: recovers from transient drop on 0x0000, tries 0x2002 (fails + caches skip)
                r1 = poller.poll_once()
                self.assertTrue(r1["ok"])
                self.assertIn(8194, conn_log)

                # Poll 2: must ONLY query 0x0000 (1 single TCP connection, 8194 skipped from cache!)
                conn_log.clear()
                r2 = poller.poll_once()
                self.assertTrue(r2["ok"])
                self.assertEqual(conn_log, [0])
        finally:
            stop_flag["stop"] = True
            srv.close()
            t.join(timeout=1.5)


if __name__ == "__main__":
    unittest.main()
