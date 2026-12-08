"""Local HTTP server providing the RayPacket web interface and JSON API."""

from __future__ import annotations

import json
import mimetypes
import os
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import APP_NAME, __version__
from .analytics import compute_window_analytics, downsample_readings
from .openui_lang import build_openui_telemetry_spec
from .poller import TelemetryPoller
from .profiles import get_profile, list_profiles
from .protocol import TRANSPORT_LABELS, create_inverter_client, discover_loggers
from .storage import ConfigStore, TelemetryStore

WEB_DIR = Path(__file__).parent / "web"

FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    b'<rect width="32" height="32" rx="6" fill="#c2410c"/>'
    b'<circle cx="16" cy="16" r="5" fill="none" stroke="#fff" stroke-width="2.4"/>'
    b'<path d="M16 4v4M16 24v4M4 16h4M24 16h4" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>'
    b"</svg>"
)


class RayPacketHTTPServer(ThreadingHTTPServer):
    """Prevents silent SO_REUSEADDR port hijacking on Windows."""

    allow_reuse_address = os.name != "nt"


def create_handler(
    config_store: ConfigStore,
    telemetry_store: TelemetryStore,
    poller: TelemetryPoller,
):
    class RayPacketHandler(BaseHTTPRequestHandler):
        def _send_cors_headers(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(
            self,
            data: bytes,
            content_type: str,
            filename: str | None = None,
        ) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(data)

        def _send_file(self, file_path: Path) -> None:
            if not file_path.is_file():
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            content_type = mime or "application/octet-stream"
            if content_type.startswith(("text/", "application/javascript")):
                content_type += "; charset=utf-8"
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self, max_bytes: int = 10_000_000) -> dict[str, object]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            if length > max_bytes:
                raise ValueError("Request body exceeds maximum size.")
            raw = self.rfile.read(length)
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("Expected a JSON object.")
            return parsed

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/api/health":
                st = poller.get_status()
                self._send_json(
                    {
                        "status": "ok",
                        "app": APP_NAME,
                        "version": __version__,
                        "poller_state": st["state"],
                        "uptime_seconds": st["uptime_seconds"],
                    }
                )
                return

            if path == "/api/status":
                cfg = config_store.get()
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                self._send_json(
                    {
                        "app": APP_NAME,
                        "version": __version__,
                        "config": cfg,
                        "poller": poller.get_status(),
                        "latest": telemetry_store.get_latest(include_demo=include_demo),
                        "archive": telemetry_store.get_archive_health(include_demo=include_demo),
                        "operation": telemetry_store.get_operation_stats(cfg, include_demo=include_demo),
                        "profiles": list_profiles(),
                    }
                )
                return

            if path == "/api/report":
                cfg = config_store.get()
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                mode = qs.get("mode", ["day"])[0]
                ref_date = qs.get("date", [None])[0]
                date_from = qs.get("from", [None])[0]
                date_to = qs.get("to", [None])[0]
                report = telemetry_store.get_report_data(
                    mode=mode,
                    ref_date=ref_date,
                    date_from=date_from,
                    date_to=date_to,
                    include_demo=include_demo,
                )
                operation = telemetry_store.get_operation_stats(cfg, include_demo=include_demo)
                self._send_json({**report, "operation": operation})
                return

            if path == "/api/devices":
                cfg = config_store.get()
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                profile = get_profile(str(cfg.get("profile_id", "sofar_ktlx")))
                latest = telemetry_store.get_latest(include_demo=include_demo)
                poller_st = poller.get_status()
                op = telemetry_store.get_operation_stats(cfg, include_demo=include_demo)
                latest_sum = (latest.get("summary") or {}) if isinstance(latest, dict) else {}
                demo = bool(cfg.get("demo_mode", False))
                transport = str(cfg.get("transport", "solarman_v5"))
                logger_type_map = {
                    "solarman_v5": "Solarman V5 Wi-Fi Data Logger",
                    "modbus_tcp": "Modbus TCP Gateway",
                    "modbus_rtu_tcp": "RS485 Modbus RTU-over-TCP Bridge",
                }
                detected_inv_sn = str(latest_sum.get("inverter_sn", "") or "").strip()
                inv_sn = str(cfg.get("inverter_sn") or "").strip() or detected_inv_sn or ("DEMO-INV-001" if demo else "Not set")
                self._send_json(
                    {
                        "inverter": {
                            "name": profile.name,
                            "brand": profile.brand,
                            "profile_id": profile.id,
                            "serial_number": inv_sn,
                            "rated_kwp": float(cfg.get("rated_kwp", 0.0) or 0.0),
                            "slave_id": int(cfg.get("slave_id", 1) or 1),
                            "supports_meter": profile.supports_meter or demo,
                            "state": str(latest_sum.get("state") or ("Offline" if not latest else "Online")),
                            "temp_c": float(latest_sum.get("temp_c", 0.0) or 0.0),
                            "power_w": float(latest_sum.get("power_w", 0.0) or 0.0),
                            "total_production_mwh": op["total_production_mwh"],
                            "running_days": op["running_days"],
                        },
                        "logger": {
                            "type": logger_type_map.get(transport, "Solarman V5 Wi-Fi Data Logger"),
                            "serial_number": (
                                str(cfg.get("logger_serial"))
                                if int(cfg.get("logger_serial", 0) or 0) > 0
                                else (
                                    "Not required"
                                    if transport in ("modbus_tcp", "modbus_rtu_tcp")
                                    else ("DEMO-LOG-001" if demo else "Not set")
                                )
                            ),
                            "ip": str(cfg.get("logger_ip") or ("127.0.0.1 (Demo)" if demo else "Not configured")),
                            "port": int(cfg.get("logger_port", 8899) or 8899),
                            "protocol": TRANSPORT_LABELS.get(transport, "Solarman V5 (Modbus RTU)"),
                            "status": poller_st["state"],
                            "running": poller_st["running"],
                            "latency_ms": poller_st["last_latency_ms"],
                            "last_poll_at": poller_st["last_poll_at"],
                            "last_error": poller_st["last_error"],
                        },
                    }
                )
                return

            if path == "/api/history":
                cfg = config_store.get()
                range_key = qs.get("range", ["24h"])[0]
                granularity = qs.get("granularity", ["raw"])[0]
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                rows = telemetry_store.get_history(range_key=range_key, include_demo=include_demo)
                analytics = compute_window_analytics(rows, cfg)
                series = downsample_readings(rows, granularity=granularity)
                self._send_json(
                    {
                        "range": range_key,
                        "granularity": granularity,
                        "include_demo": include_demo,
                        "readings": series,
                        "analytics": analytics,
                    }
                )
                return

            if path == "/api/daily":
                cfg = config_store.get()
                raw_days = qs.get("days", ["30"])[0]
                days = None if raw_days == "all" else max(1, int(raw_days))
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                rollups = telemetry_store.get_daily_rollups(days=days, include_demo=include_demo)
                self._send_json({"days": raw_days, "rollups": rollups})
                return

            if path == "/api/openui/spec":
                cfg = config_store.get()
                range_key = qs.get("range", ["24h"])[0]
                query = qs.get("q", [""])[0]
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                latest = telemetry_store.get_latest(include_demo=include_demo)
                rows = telemetry_store.get_history(range_key=range_key, include_demo=include_demo)
                analytics = compute_window_analytics(rows, cfg)
                rollups = telemetry_store.get_daily_rollups(days=30, include_demo=include_demo)
                archive = telemetry_store.get_archive_health(include_demo=include_demo)
                res = build_openui_telemetry_spec(
                    config=cfg,
                    latest=latest,
                    history=rows,
                    analytics=analytics,
                    daily_rollups=rollups,
                    archive=archive,
                    range_key=range_key,
                    query=query,
                )
                self._send_json({"range": range_key, "query": query, **res})
                return

            if path == "/api/export.csv":
                cfg = config_store.get()
                range_key = qs.get("range", ["all"])[0]
                granularity = qs.get("granularity", ["raw"])[0]
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                csv_bytes = telemetry_store.export_csv(
                    range_key=range_key, granularity=granularity, include_demo=include_demo
                ).encode("utf-8")
                stamp = datetime.now().strftime("%Y%m%d")
                self._send_bytes(
                    csv_bytes,
                    "text/csv; charset=utf-8",
                    filename=f"raypacket_{granularity}_{range_key}_{stamp}.csv",
                )
                return

            if path == "/api/export.ndjson":
                cfg = config_store.get()
                range_key = qs.get("range", ["all"])[0]
                include_demo = bool(cfg.get("demo_mode", False)) or (qs.get("include_demo", ["0"])[0] == "1")
                ndjson_bytes = telemetry_store.export_ndjson(
                    range_key=range_key, include_demo=include_demo
                ).encode("utf-8")
                stamp = datetime.now().strftime("%Y%m%d")
                self._send_bytes(
                    ndjson_bytes,
                    "application/x-ndjson; charset=utf-8",
                    filename=f"raypacket_{range_key}_{stamp}.ndjson",
                )
                return

            if path == "/api/backup.db":
                db_bytes = telemetry_store.create_sqlite_backup_bytes()
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                self._send_bytes(
                    db_bytes,
                    "application/vnd.sqlite3",
                    filename=f"raypacket_backup_{stamp}.db",
                )
                return

            if path == "/favicon.ico":
                ico_file = WEB_DIR / "favicon.ico"
                if ico_file.is_file():
                    self._send_file(ico_file)
                else:
                    self._send_bytes(FAVICON_SVG, "image/svg+xml")
                return

            if path in ("/", "/index.html"):
                index_file = WEB_DIR / "index.html"
                if index_file.is_file():
                    self._send_file(index_file)
                else:
                    fallback = (
                        b"<!DOCTYPE html><html><head><meta charset='utf-8'><title>RayPacket</title></head>"
                        b"<body style='font-family:sans-serif;padding:2rem;max-width:640px;margin:auto'>"
                        b"<h1>RayPacket Backend Running</h1>"
                        b"<p>The web UI bundle has not been built yet. Run:</p>"
                        b"<pre>npm install --prefix frontend\nnpm run build --prefix frontend</pre>"
                        b"<p>Then reload this page (or use <code>docker compose up -d --build</code>).</p>"
                        b"</body></html>"
                    )
                    self._send_bytes(fallback, "text/html; charset=utf-8")
                return

            rel = path.lstrip("/")
            candidate = (WEB_DIR / rel).resolve()
            if WEB_DIR.resolve() in candidate.parents and candidate.is_file():
                self._send_file(candidate)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
            except (ValueError, json.JSONDecodeError) as err:
                self._send_json({"ok": False, "error": str(err)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/config":
                try:
                    updated = config_store.update(body)
                    self._send_json({"ok": True, "config": updated})
                except ValueError as err:
                    self._send_json({"ok": False, "error": str(err)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/test-connection":
                host = str(body.get("logger_ip", "")).strip()
                transport = str(body.get("transport", "solarman_v5")).strip().lower()
                default_port = 502 if transport in ("modbus_tcp", "modbus_rtu_tcp") else 8899
                port = int(body.get("logger_port", default_port) or default_port)
                timeout = float(body.get("timeout_seconds", 3.0) or 3.0)
                if not host:
                    self._send_json(
                        {"ok": False, "error": "Enter a device IP address first."},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                client = create_inverter_client(
                    {
                        "transport": transport,
                        "logger_ip": host,
                        "logger_port": port,
                        "logger_serial": 1,
                        "timeout_seconds": timeout,
                    }
                )
                result = client.test_connection()
                self._send_json({"ok": True, **result})
                return

            if path == "/api/detect-profile":
                result = poller.detect_profile(body)
                status = HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST
                self._send_json(result, status=status)
                return

            if path == "/api/discover":
                include_tcp = bool(body.get("include_tcp_scan", True))
                result = discover_loggers(include_tcp_scan=include_tcp)
                self._send_json({"ok": True, **result})
                return

            if path == "/api/poll/start":
                poller.start()
                self._send_json({"ok": True, "poller": poller.get_status()})
                return

            if path == "/api/poll/stop":
                poller.stop()
                self._send_json({"ok": True, "poller": poller.get_status()})
                return

            if path == "/api/poll/once":
                result = poller.poll_once()
                self._send_json(result)
                return

            if path == "/api/demo/seed":
                config_store.update({"demo_mode": True})
                inserted = poller.seed_demo_history()
                poller.poll_once()
                poller.start()
                self._send_json({"ok": True, "seeded": inserted})
                return

            if path == "/api/probe":
                try:
                    start_reg = int(str(body.get("start_register", "0x0000")).strip(), 0)
                    count = int(body.get("count", 16))
                    fc = int(str(body.get("function_code", "0x03")).strip(), 0)
                    result = poller.probe_registers(start_register=start_reg, count=count, function_code=fc)
                    self._send_json(result)
                except ValueError as err:
                    self._send_json({"ok": False, "error": str(err)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/import":
                try:
                    fmt = str(body.get("format", "csv")).strip()
                    content = str(body.get("content", ""))
                    if not content.strip():
                        raise ValueError("Archive file is empty.")
                    res = telemetry_store.import_records(fmt=fmt, content=content)
                    self._send_json({"ok": True, **res})
                except (ValueError, json.JSONDecodeError) as err:
                    self._send_json({"ok": False, "error": str(err)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/archive/vacuum":
                res = telemetry_store.vacuum()
                self._send_json({"ok": True, **res})
                return

            if path == "/api/data/clear":
                only_demo = bool(body.get("only_demo", True))
                deleted = telemetry_store.clear_readings(only_demo=only_demo)
                self._send_json({"ok": True, "deleted": deleted})
                return

            self._send_json({"ok": False, "error": "Unknown endpoint"}, status=HTTPStatus.NOT_FOUND)

        def log_message(self, format: str, *args) -> None:
            pass

    return RayPacketHandler


def create_server(host: str, port: int, data_dir: Path) -> tuple[ThreadingHTTPServer, TelemetryPoller]:
    config_store = ConfigStore(data_dir / "config.json")
    telemetry_store = TelemetryStore(data_dir / "raypacket.db")
    poller = TelemetryPoller(config_store, telemetry_store)
    handler_cls = create_handler(config_store, telemetry_store, poller)
    server = RayPacketHTTPServer((host, port), handler_cls)
    return server, poller
