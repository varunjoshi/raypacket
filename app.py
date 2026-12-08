"""RayPacket entrypoint: local-first solar telemetry reader and lifetime archive."""

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from raypacket import APP_NAME, __version__
from raypacket.protocol import get_local_ipv4
from raypacket.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="RayPacket: Local-first solar telemetry reader and lifetime archive."
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("RAYPACKET_HOST", "0.0.0.0"),
        help="Bind address (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("RAYPACKET_PORT", "8080")),
        help="HTTP port (default: 8080)",
    )
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("RAYPACKET_DATA_DIR", "data"),
        help="Directory for local config and SQLite archive (default: data)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open RayPacket in your default web browser",
    )
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    try:
        server, poller = create_server(args.host, args.port, data_dir)
    except OSError as err:
        print(
            f"Error: Could not bind to {args.host}:{args.port} ({err}).\n"
            f"Another process is already using port {args.port}. Stop the old server or run with --port 8081.",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1)

    local_url = f"http://127.0.0.1:{args.port}"
    lan_ip = get_local_ipv4()
    print(f"{APP_NAME} v{__version__} running (100% local, zero cloud dependencies).", flush=True)
    print(f"  Local URL : {local_url}", flush=True)
    if lan_ip and args.host == "0.0.0.0":
        print(f"  LAN URL   : http://{lan_ip}:{args.port}", flush=True)
    print(f"  Archive   : {data_dir / 'raypacket.db'}", flush=True)
    print("Open the Local URL above in your browser. Press Ctrl+C to stop.", flush=True)

    if args.open:
        webbrowser.open(local_url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\nStopping {APP_NAME}...", flush=True)
        poller.stop()
        server.server_close()


if __name__ == "__main__":
    main()
