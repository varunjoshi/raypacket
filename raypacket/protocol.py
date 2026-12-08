"""Read-only Solarman V5 + Modbus RTU protocol and local network discovery."""

from __future__ import annotations

import concurrent.futures
import ipaddress
import socket
import struct
import time
from dataclasses import dataclass


ALLOWED_FUNCTION_CODES = (0x03, 0x04)  # Strictly read-only: Holding & Input Registers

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
    """Raised when a Solarman V5 or Modbus RTU frame is invalid or rejected."""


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


def build_modbus_read_request(
    slave_id: int,
    function_code: int,
    start_register: int,
    count: int,
) -> bytes:
    """Build a strictly read-only Modbus RTU register request frame (8 bytes)."""
    if function_code not in ALLOWED_FUNCTION_CODES:
        raise ValueError(f"Only read-only Modbus function codes {ALLOWED_FUNCTION_CODES} are permitted.")
    if not (1 <= slave_id <= 247):
        raise ValueError("slave_id must be between 1 and 247.")
    if not (0 <= start_register <= 0xFFFF):
        raise ValueError("start_register must be between 0x0000 and 0xFFFF.")
    if not (1 <= count <= 125):
        raise ValueError("count must be between 1 and 125 registers per request.")

    payload = struct.pack(">BBHH", slave_id, function_code, start_register, count)
    crc = modbus_crc16(payload)
    return payload + struct.pack("<H", crc)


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
    if len(modbus_reply) < 5:
        raise ProtocolError(f"Embedded Modbus reply too short ({len(modbus_reply)} bytes).")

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

    byte_count = modbus_reply[2]
    register_bytes = modbus_reply[3 : 3 + byte_count]
    if len(register_bytes) != byte_count:
        raise ProtocolError(
            f"Modbus byte count mismatch (declared {byte_count}, received {len(register_bytes)})."
        )

    return modbus_reply, register_bytes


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


@dataclass
class ReadBlockResult:
    start_register: int
    registers: dict[int, int]
    request_hex: str
    response_hex: str
    latency_ms: float


class SolarmanV5Client:
    """Synchronous TCP client for read-only Solarman V5 inverter communication."""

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
        """Check TCP reachability to the logger port."""
        t0 = time.perf_counter()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.host, self.port))
            latency = round((time.perf_counter() - t0) * 1000, 1)
            return {"reachable": True, "latency_ms": latency, "error": None}
        except socket.timeout:
            return {"reachable": False, "latency_ms": None, "error": "Connection timed out."}
        except ConnectionRefusedError:
            return {
                "reachable": False,
                "latency_ms": None,
                "error": f"Connection refused on port {self.port}.",
            }
        except OSError as err:
            return {"reachable": False, "latency_ms": None, "error": str(err)}
        finally:
            sock.close()

    def read_registers(
        self,
        start_register: int,
        count: int,
        function_code: int = 0x03,
    ) -> ReadBlockResult:
        """Read a contiguous block of 16-bit registers from the inverter."""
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

        t0 = time.perf_counter()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.host, self.port))
            sock.sendall(v5_req)
            raw_reply = sock.recv(2048)
        finally:
            sock.close()

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        if not raw_reply:
            raise ProtocolError("Logger closed the connection without sending a reply.")

        _, reg_bytes = unwrap_solarman_v5_reply(raw_reply)
        words: dict[int, int] = {}
        num_words = len(reg_bytes) // 2
        for idx in range(num_words):
            val = struct.unpack(">H", reg_bytes[idx * 2 : idx * 2 + 2])[0]
            words[start_register + idx] = val

        return ReadBlockResult(
            start_register=start_register,
            registers=words,
            request_hex=v5_req.hex(" "),
            response_hex=raw_reply.hex(" "),
            latency_ms=latency_ms,
        )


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


def discover_udp_loggers(timeout: float = 2.0) -> list[dict[str, object]]:
    """Broadcast the Solarman/Hi-Flying local discovery probe on UDP port 48899."""
    found: dict[str, dict[str, object]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.4)

    probe = b"WIFIKIT-214028-READ"
    targets = ["255.255.255.255"]
    local_ip = get_local_ipv4()
    if local_ip:
        try:
            net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
            targets.append(str(net.broadcast_address))
        except ValueError:
            pass

    try:
        for target in set(targets):
            try:
                sock.sendto(probe, (target, 48899))
            except OSError:
                continue

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break

            text = data.decode("ascii", errors="ignore").strip()
            parts = [p.strip() for p in text.split(",")]
            if len(parts) >= 3 and parts[2].isdigit():
                ip = parts[0] or addr[0]
                found[ip] = {
                    "ip": ip,
                    "mac": parts[1],
                    "serial": int(parts[2]),
                    "port": 8899,
                    "method": "udp-48899",
                }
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
    """Fast parallel scan of the local /24 subnet for devices listening on TCP port 8899."""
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
                        "port": port,
                        "method": f"tcp-{port}",
                    }
                )
    return results


def discover_loggers(include_tcp_scan: bool = True) -> dict[str, object]:
    """Run local UDP discovery and optional TCP port 8899 subnet scan."""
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
