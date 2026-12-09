"""Read-only Solarman V5, Modbus TCP, and Modbus RTU-over-TCP protocols plus LAN discovery."""

from __future__ import annotations

import concurrent.futures
import ipaddress
import socket
import struct
import time
from dataclasses import dataclass


ALLOWED_FUNCTION_CODES = (0x03, 0x04)  # Strictly read-only: Holding & Input Registers

SUPPORTED_TRANSPORTS = ("solarman_v5", "modbus_tcp", "modbus_rtu_tcp")

TRANSPORT_LABELS = {
    "solarman_v5": "Solarman V5 (Modbus RTU)",
    "modbus_tcp": "Modbus TCP (Read-Only)",
    "modbus_rtu_tcp": "Modbus RTU over TCP (Read-Only)",
}

UDP_DISCOVERY_PROBES: tuple[tuple[bytes, str], ...] = (
    (b"WIFIKIT-214028-READ", "udp-48899 (WIFIKIT)"),
    (b"HF-A11ASSISTHREAD", "udp-48899 (HF-A11)"),
)

MODBUS_EXCEPTIONS = {
    0x01: "Illegal Function",
    0x02: "Illegal Data Address",
    0x03: "Illegal Data Value",
    0x04: "Inverter Device Failure",
    0x05: "Acknowledge",
    0x06: "Inverter Busy",
    0x0A: "Gateway Path Unavailable",
    0x0B: "Gateway Target Failed to Respond",
}


class ProtocolError(Exception):
    """Raised when a Solarman V5 or Modbus frame is invalid or rejected."""


def modbus_crc16(data: bytes) -> int:
    """Compute standard Modbus RTU CRC-16 (polynomial 0xA001, initial 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def _validate_read_args(slave_id: int, function_code: int, start_register: int, count: int) -> None:
    if function_code not in ALLOWED_FUNCTION_CODES:
        raise ValueError(f"Only read-only Modbus function codes {ALLOWED_FUNCTION_CODES} are permitted.")
    if not (1 <= slave_id <= 247):
        raise ValueError("slave_id must be between 1 and 247.")
    if not (0 <= start_register <= 0xFFFF):
        raise ValueError("start_register must be between 0x0000 and 0xFFFF.")
    if not (1 <= count <= 125):
        raise ValueError("count must be between 1 and 125 registers per request.")


def build_modbus_read_request(
    slave_id: int,
    function_code: int,
    start_register: int,
    count: int,
) -> bytes:
    """Build a strictly read-only Modbus RTU register request frame (8 bytes)."""
    _validate_read_args(slave_id, function_code, start_register, count)
    payload = struct.pack(">BBHH", slave_id, function_code, start_register, count)
    crc = modbus_crc16(payload)
    return payload + struct.pack("<H", crc)


def build_modbus_tcp_request(
    transaction_id: int,
    slave_id: int,
    function_code: int,
    start_register: int,
    count: int,
) -> bytes:
    """Build a strictly read-only Modbus TCP MBAP request frame (12 bytes)."""
    _validate_read_args(slave_id, function_code, start_register, count)
    pdu = struct.pack(">BHH", function_code, start_register, count)
    mbap = struct.pack(">HHHB", transaction_id & 0xFFFF, 0x0000, len(pdu) + 1, slave_id)
    return mbap + pdu


def unwrap_modbus_rtu_reply(modbus_reply: bytes) -> tuple[bytes, bytes]:
    """Validate a raw Modbus RTU reply frame and return (modbus_reply, raw_register_bytes)."""
    if len(modbus_reply) < 5:
        raise ProtocolError(f"Modbus RTU reply too short ({len(modbus_reply)} bytes).")

    data_without_crc = modbus_reply[:-2]
    received_crc = struct.unpack("<H", modbus_reply[-2:])[0]
    computed_crc = modbus_crc16(data_without_crc)
    if computed_crc != received_crc:
        raise ProtocolError(
            f"Modbus CRC mismatch (got 0x{received_crc:04x}, expected 0x{computed_crc:04x})."
        )

    func_code = modbus_reply[1]
    if func_code & 0x80:
        exc_code = modbus_reply[2]
        exc_name = MODBUS_EXCEPTIONS.get(exc_code, "Unknown Exception")
        raise ProtocolError(f"Inverter returned Modbus exception 0x{exc_code:02x}: {exc_name}.")

    if func_code not in ALLOWED_FUNCTION_CODES:
        raise ProtocolError(f"Unexpected Modbus function code 0x{func_code:02x} in reply.")

    byte_count = modbus_reply[2]
    register_bytes = modbus_reply[3 : 3 + byte_count]
    if len(register_bytes) != byte_count:
        raise ProtocolError(
            f"Modbus byte count mismatch (declared {byte_count}, received {len(register_bytes)})."
        )

    return modbus_reply, register_bytes


def unwrap_modbus_tcp_reply(reply: bytes, expected_tx_id: int | None = None) -> tuple[bytes, bytes]:
    """Validate a Modbus TCP MBAP reply and return (pdu, raw_register_bytes)."""
    if len(reply) < 9:
        raise ProtocolError(f"Modbus TCP reply too short ({len(reply)} bytes).")

    tx_id, proto_id, length, _unit_id = struct.unpack(">HHHB", reply[:7])
    if proto_id != 0x0000:
        raise ProtocolError(f"Invalid Modbus TCP protocol ID 0x{proto_id:04x}.")
    if expected_tx_id is not None and tx_id != (expected_tx_id & 0xFFFF):
        raise ProtocolError(f"Modbus TCP transaction ID mismatch (got {tx_id}, expected {expected_tx_id & 0xFFFF}).")
    if len(reply) < 6 + length:
        raise ProtocolError(f"Truncated Modbus TCP reply (expected {6 + length} bytes, got {len(reply)}).")

    pdu = reply[7 : 6 + length]
    if len(pdu) < 2:
        raise ProtocolError("Modbus TCP PDU too short.")

    func_code = pdu[0]
    if func_code & 0x80:
        exc_code = pdu[1]
        exc_name = MODBUS_EXCEPTIONS.get(exc_code, "Unknown Exception")
        raise ProtocolError(f"Inverter returned Modbus exception 0x{exc_code:02x}: {exc_name}.")

    if func_code not in ALLOWED_FUNCTION_CODES:
        raise ProtocolError(f"Unexpected Modbus function code 0x{func_code:02x} in TCP reply.")

    byte_count = pdu[1]
    register_bytes = pdu[2 : 2 + byte_count]
    if len(register_bytes) != byte_count:
        raise ProtocolError(
            f"Modbus TCP byte count mismatch (declared {byte_count}, received {len(register_bytes)})."
        )

    return pdu, register_bytes


def build_solarman_v5_frame(
    serial_number: int,
    modbus_frame: bytes,
    sequence: int = 1,
) -> bytes:
    """Wrap a Modbus RTU request in a Solarman V5 TCP frame."""
    if not (1 <= serial_number <= 0xFFFFFFFF):
        raise ValueError("serial_number must be a valid positive 32-bit integer.")

    start = b"\xa5"
    payload_prefix = struct.pack("<BHIII", 0x02, 0, 0, 0, 0)
    payload = payload_prefix + modbus_frame

    header_body = struct.pack("<HHHI", len(payload), 0x4510, sequence & 0xFFFF, serial_number)
    body = header_body + payload

    checksum = sum(body) & 0xFF
    return start + body + bytes([checksum, 0x15])


def unwrap_solarman_v5_reply(v5_reply: bytes) -> tuple[bytes, bytes]:
    """Validate a Solarman V5 reply and return (modbus_reply, raw_register_bytes)."""
    if len(v5_reply) < 14:
        raise ProtocolError(f"Reply too short ({len(v5_reply)} bytes).")
    if v5_reply[0] != 0xA5 or v5_reply[-1] != 0x15:
        raise ProtocolError("Invalid Solarman V5 start (0xA5) or end (0x15) marker.")

    expected_checksum = sum(v5_reply[1:-2]) & 0xFF
    if v5_reply[-2] != expected_checksum:
        raise ProtocolError(
            f"Solarman V5 checksum mismatch (got 0x{v5_reply[-2]:02x}, expected 0x{expected_checksum:02x})."
        )

    if len(v5_reply) < 29:
        raise ProtocolError("Solarman V5 reply does not contain an embedded Modbus response.")

    modbus_reply = v5_reply[25:-2]
    return unwrap_modbus_rtu_reply(modbus_reply)


def build_simulated_v5_reply(
    serial_number: int,
    register_values: list[int],
    slave_id: int = 1,
    function_code: int = 0x03,
    sequence: int = 1,
) -> bytes:
    """Build a valid Solarman V5 response frame for unit tests and Demo Mode."""
    raw_registers = b"".join(struct.pack(">H", val & 0xFFFF) for val in register_values)
    modbus_body = struct.pack(">BBB", slave_id, function_code, len(raw_registers)) + raw_registers
    modbus_reply = modbus_body + struct.pack("<H", modbus_crc16(modbus_body))

    v5_payload = struct.pack("<BBIII", 0x02, 0x01, 0, 0, 0) + modbus_reply
    v5_header = struct.pack("<HHHI", len(v5_payload), 0x1510, sequence & 0xFFFF, serial_number)
    body = v5_header + v5_payload
    return b"\xa5" + body + bytes([sum(body) & 0xFF, 0x15])


def build_simulated_modbus_tcp_reply(
    register_values: list[int],
    transaction_id: int = 1,
    slave_id: int = 1,
    function_code: int = 0x03,
) -> bytes:
    """Build a valid Modbus TCP response frame for unit tests."""
    raw_registers = b"".join(struct.pack(">H", val & 0xFFFF) for val in register_values)
    pdu = struct.pack(">BB", function_code, len(raw_registers)) + raw_registers
    mbap = struct.pack(">HHHB", transaction_id & 0xFFFF, 0x0000, len(pdu) + 1, slave_id)
    return mbap + pdu


@dataclass
class ReadBlockResult:
    start_register: int
    registers: dict[int, int]
    request_hex: str
    response_hex: str
    latency_ms: float


def _unpack_register_words(start_register: int, reg_bytes: bytes) -> dict[int, int]:
    words: dict[int, int] = {}
    num_words = len(reg_bytes) // 2
    for idx in range(num_words):
        val = struct.unpack(">H", reg_bytes[idx * 2 : idx * 2 + 2])[0]
        words[start_register + idx] = val
    return words


def _tcp_exchange(
    host: str,
    port: int,
    timeout: float,
    payload: bytes,
    retries: int = 1,
    retry_delay: float = 1.2,
) -> tuple[bytes, float]:
    """Send a read-only request over TCP and retry once on transient Wi-Fi stick resets/timeouts."""
    last_err: Exception | None = None
    attempts = max(1, retries + 1)

    for attempt in range(attempts):
        if attempt > 0:
            time.sleep(retry_delay)
        t0 = time.perf_counter()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            sock.connect((host, port))
            sock.sendall(payload)
            chunks = bytearray()
            first = sock.recv(2048)
            if first:
                chunks.extend(first)
                # If a Solarman V5 frame (0xA5 ... 0x15) arrived split across TCP segments, read remainder briefly
                if chunks[0] == 0xA5 and len(chunks) >= 3:
                    expected_total = 13 + struct.unpack("<H", chunks[1:3])[0]
                    if len(chunks) < expected_total:
                        sock.settimeout(min(1.0, timeout))
                        while len(chunks) < expected_total:
                            try:
                                more = sock.recv(2048)
                            except socket.timeout:
                                break
                            if not more:
                                break
                            chunks.extend(more)
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            if not chunks:
                raise ProtocolError("Device closed the TCP connection without sending a reply.")
            return bytes(chunks), latency_ms
        except (OSError, ProtocolError) as err:
            last_err = err
            continue
        finally:
            sock.close()

    if last_err is not None:
        raise last_err
    raise ProtocolError("TCP exchange failed.")


def _tcp_reachability(host: str, port: int, timeout: float) -> dict[str, object]:
    t0 = time.perf_counter()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        latency = round((time.perf_counter() - t0) * 1000, 1)
        return {"reachable": True, "latency_ms": latency, "error": None}
    except socket.timeout:
        return {"reachable": False, "latency_ms": None, "error": "Connection timed out."}
    except ConnectionRefusedError:
        return {
            "reachable": False,
            "latency_ms": None,
            "error": f"Connection refused on port {port}.",
        }
    except OSError as err:
        return {"reachable": False, "latency_ms": None, "error": str(err)}
    finally:
        sock.close()


class SolarmanV5Client:
    """Synchronous TCP client for read-only Solarman V5 inverter communication."""

    transport = "solarman_v5"

    def __init__(
        self,
        host: str,
        serial_number: int,
        port: int = 8899,
        slave_id: int = 1,
        timeout: float = 5.0,
    ) -> None:
        self.host = host.strip()
        self.serial_number = int(serial_number)
        self.port = int(port)
        self.slave_id = int(slave_id)
        self.timeout = float(timeout)
        self._sequence = 1

    def _next_sequence(self) -> int:
        seq = self._sequence
        self._sequence = (self._sequence % 0xFFFF) + 1
        return seq

    def test_connection(self) -> dict[str, object]:
        return _tcp_reachability(self.host, self.port, self.timeout)

    def read_registers(
        self,
        start_register: int,
        count: int,
        function_code: int = 0x03,
    ) -> ReadBlockResult:
        """Read a contiguous block of 16-bit registers wrapped in Solarman V5."""
        modbus_req = build_modbus_read_request(
            slave_id=self.slave_id,
            function_code=function_code,
            start_register=start_register,
            count=count,
        )
        v5_req = build_solarman_v5_frame(
            serial_number=self.serial_number,
            modbus_frame=modbus_req,
            sequence=self._next_sequence(),
        )
        raw_reply, latency_ms = _tcp_exchange(self.host, self.port, self.timeout, v5_req)
        _, reg_bytes = unwrap_solarman_v5_reply(raw_reply)
        return ReadBlockResult(
            start_register=start_register,
            registers=_unpack_register_words(start_register, reg_bytes),
            request_hex=v5_req.hex(" "),
            response_hex=raw_reply.hex(" "),
            latency_ms=latency_ms,
        )


class ModbusTcpClient:
    """Synchronous read-only Modbus TCP client (standard MBAP framing, typically port 502)."""

    transport = "modbus_tcp"

    def __init__(
        self,
        host: str,
        port: int = 502,
        slave_id: int = 1,
        timeout: float = 5.0,
    ) -> None:
        self.host = host.strip()
        self.port = int(port)
        self.slave_id = int(slave_id)
        self.timeout = float(timeout)
        self._tx_id = 1

    def _next_tx_id(self) -> int:
        tx = self._tx_id
        self._tx_id = (self._tx_id % 0xFFFF) + 1
        return tx

    def test_connection(self) -> dict[str, object]:
        return _tcp_reachability(self.host, self.port, self.timeout)

    def read_registers(
        self,
        start_register: int,
        count: int,
        function_code: int = 0x03,
    ) -> ReadBlockResult:
        """Read a contiguous block of 16-bit registers using standard Modbus TCP."""
        tx_id = self._next_tx_id()
        req = build_modbus_tcp_request(
            transaction_id=tx_id,
            slave_id=self.slave_id,
            function_code=function_code,
            start_register=start_register,
            count=count,
        )
        raw_reply, latency_ms = _tcp_exchange(self.host, self.port, self.timeout, req)
        _, reg_bytes = unwrap_modbus_tcp_reply(raw_reply, expected_tx_id=tx_id)
        return ReadBlockResult(
            start_register=start_register,
            registers=_unpack_register_words(start_register, reg_bytes),
            request_hex=req.hex(" "),
            response_hex=raw_reply.hex(" "),
            latency_ms=latency_ms,
        )


class ModbusRtuOverTcpClient:
    """Synchronous read-only Modbus RTU-over-TCP client for RS485 bridges (Waveshare, Elfin EW11)."""

    transport = "modbus_rtu_tcp"

    def __init__(
        self,
        host: str,
        port: int = 502,
        slave_id: int = 1,
        timeout: float = 5.0,
    ) -> None:
        self.host = host.strip()
        self.port = int(port)
        self.slave_id = int(slave_id)
        self.timeout = float(timeout)

    def test_connection(self) -> dict[str, object]:
        return _tcp_reachability(self.host, self.port, self.timeout)

    def read_registers(
        self,
        start_register: int,
        count: int,
        function_code: int = 0x03,
    ) -> ReadBlockResult:
        """Read a contiguous block of 16-bit registers over raw Modbus RTU-over-TCP."""
        req = build_modbus_read_request(
            slave_id=self.slave_id,
            function_code=function_code,
            start_register=start_register,
            count=count,
        )
        raw_reply, latency_ms = _tcp_exchange(self.host, self.port, self.timeout, req)
        _, reg_bytes = unwrap_modbus_rtu_reply(raw_reply)
        return ReadBlockResult(
            start_register=start_register,
            registers=_unpack_register_words(start_register, reg_bytes),
            request_hex=req.hex(" "),
            response_hex=raw_reply.hex(" "),
            latency_ms=latency_ms,
        )


def create_inverter_client(cfg: dict[str, object]) -> SolarmanV5Client | ModbusTcpClient | ModbusRtuOverTcpClient:
    """Instantiate the configured strictly read-only local transport client."""
    transport = str(cfg.get("transport", "solarman_v5")).strip().lower()
    host = str(cfg.get("logger_ip", "")).strip()
    slave_id = int(cfg.get("slave_id", 1))
    timeout = float(cfg.get("timeout_seconds", 5.0))

    if transport == "modbus_tcp":
        port = int(cfg.get("logger_port", 502) or 502)
        return ModbusTcpClient(host=host, port=port, slave_id=slave_id, timeout=timeout)
    if transport == "modbus_rtu_tcp":
        port = int(cfg.get("logger_port", 502) or 502)
        return ModbusRtuOverTcpClient(host=host, port=port, slave_id=slave_id, timeout=timeout)

    port = int(cfg.get("logger_port", 8899) or 8899)
    serial = int(cfg.get("logger_serial", 0) or 0)
    return SolarmanV5Client(host=host, serial_number=serial, port=port, slave_id=slave_id, timeout=timeout)


def get_local_ipv4() -> str | None:
    """Determine the primary local LAN IPv4 address without external network calls."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        return ip if ip and not ip.startswith("127.") else None
    except OSError:
        return None
    finally:
        sock.close()


def parse_udp_discovery_reply(
    text: str,
    fallback_ip: str,
    method: str = "udp-48899",
) -> dict[str, object] | None:
    """Parse comma-separated Solarman / Hi-Flying UDP 48899 discovery response."""
    cleaned = text.strip().strip("\r\n\x00")
    if not cleaned or cleaned in ("WIFIKIT-214028-READ", "HF-A11ASSISTHREAD"):
        return None
    parts = [p.strip() for p in cleaned.split(",")]
    if len(parts) < 2:
        return None

    ip = parts[0] or fallback_ip
    try:
        ipaddress.IPv4Address(ip)
    except ValueError:
        ip = fallback_ip

    mac = parts[1] if len(parts) >= 2 else ""
    serial: int | None = None
    model = ""
    if len(parts) >= 3 and parts[2]:
        if parts[2].isdigit():
            serial = int(parts[2])
        else:
            model = parts[2]

    return {
        "ip": ip,
        "mac": mac,
        "serial": serial,
        "model": model,
        "port": 8899,
        "method": method,
    }


def discover_udp_loggers(timeout: float = 2.0) -> list[dict[str, object]]:
    """Broadcast Solarman V5 and Hi-Flying local discovery probes on UDP port 48899."""
    found: dict[str, dict[str, object]] = {}
    targets = ["255.255.255.255"]
    local_ip = get_local_ipv4()
    if local_ip:
        try:
            net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
            targets.append(str(net.broadcast_address))
        except ValueError:
            pass

    per_probe_timeout = max(0.6, timeout / len(UDP_DISCOVERY_PROBES))
    for probe_bytes, method_label in UDP_DISCOVERY_PROBES:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.35)
        try:
            for target in set(targets):
                try:
                    sock.sendto(probe_bytes, (target, 48899))
                except OSError:
                    continue

            deadline = time.monotonic() + per_probe_timeout
            while time.monotonic() < deadline:
                try:
                    data, addr = sock.recvfrom(512)
                except socket.timeout:
                    continue
                except OSError:
                    break

                text = data.decode("ascii", errors="ignore")
                parsed = parse_udp_discovery_reply(text, fallback_ip=addr[0], method=method_label)
                if not parsed:
                    continue
                ip = str(parsed["ip"])
                existing = found.get(ip)
                if existing is None:
                    found[ip] = parsed
                else:
                    # Prefer preserving a numeric serial if either probe returned one
                    if existing.get("serial") is None and parsed.get("serial") is not None:
                        existing["serial"] = parsed["serial"]
                        existing["method"] = method_label
                    if not existing.get("mac") and parsed.get("mac"):
                        existing["mac"] = parsed["mac"]
                    if not existing.get("model") and parsed.get("model"):
                        existing["model"] = parsed["model"]
        finally:
            sock.close()

    return list(found.values())


def _probe_tcp_port(ip: str, port: int, timeout: float) -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        if sock.connect_ex((ip, port)) == 0:
            return ip
        return None
    except OSError:
        return None
    finally:
        sock.close()


def discover_tcp_loggers(port: int = 8899, timeout: float = 0.3) -> list[dict[str, object]]:
    """Fast parallel scan of the local /24 subnet for devices listening on TCP port."""
    local_ip = get_local_ipv4()
    if not local_ip:
        return []

    net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
    hosts = [str(h) for h in net.hosts() if str(h) != local_ip]

    results: list[dict[str, object]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        futures = {pool.submit(_probe_tcp_port, host, port, timeout): host for host in hosts}
        for future in concurrent.futures.as_completed(futures):
            hit = future.result()
            if hit:
                results.append(
                    {
                        "ip": hit,
                        "mac": "",
                        "serial": None,
                        "model": "",
                        "port": port,
                        "method": f"tcp-{port}",
                    }
                )
    return results


def discover_loggers(include_tcp_scan: bool = True) -> dict[str, object]:
    """Run local multi-probe UDP discovery and optional TCP port 8899 subnet scan."""
    local_ip = get_local_ipv4()
    by_ip: dict[str, dict[str, object]] = {}

    for dev in discover_udp_loggers(timeout=1.8):
        by_ip[str(dev["ip"])] = dev

    if include_tcp_scan:
        for dev in discover_tcp_loggers(port=8899, timeout=0.3):
            ip = str(dev["ip"])
            if ip not in by_ip:
                by_ip[ip] = dev

    return {
        "local_ip": local_ip,
        "devices": sorted(by_ip.values(), key=lambda d: str(d["ip"])),
    }
