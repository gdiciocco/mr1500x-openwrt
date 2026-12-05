#!/usr/bin/env python3
"""Wait for an MR1500X recovery bootloader to serve TFTP again.

After tftp_push.py has sent its last firmware block, the bootloader may still
be erasing and writing flash.  This helper sends only fixed, harmless RFC1350
read requests for probe.bin and waits for proof that the recovery TFTP loop is
available again.

usage: python tftp_wait_ready.py 192.168.1.1 [--timeout SECONDS]

Only RRQ (opcode 1) packets are sent, to the target's UDP port 69.  A reply is
accepted only when it comes from the resolved target IPv4 address and a port
from 2098 through 2129, and is either DATA block 1 or a complete RFC1350 ERROR
packet.  The helper never sends WRQ, DATA, or ACK packets and does not save a
response payload.

Exit status: 0 when the TFTP recovery loop answers, 1 when it does not answer
within the timeout, and 2 for command-line or target-resolution errors.

Success proves only that the TFTP recovery loop is available.  It is NOT flash
readback or verification.
"""
import argparse
import math
import socket
import sys
import time

OP_RRQ = 1
OP_DATA = 3
OP_ERROR = 5

PROBE_NAME = b"probe.bin"
RRQ_PACKET = (
    OP_RRQ.to_bytes(2, "big") + PROBE_NAME + b"\0" + b"octet\0"
)

TFTP_PORT = 69
SERVER_PORT_RANGE = (2098, 2129)
RETRY_INTERVAL = 1.0
MAX_DATAGRAM = 65535
MAX_DATA_PAYLOAD = 512


def resolve_single_ipv4(host):
    """Resolve host to exactly one IPv4 address, or raise ValueError."""
    if not host or "\0" in host:
        raise ValueError("target must be a non-empty IPv4 address or hostname")
    try:
        infos = socket.getaddrinfo(
            host,
            TFTP_PORT,
            family=socket.AF_INET,
            type=socket.SOCK_DGRAM,
            proto=socket.IPPROTO_UDP,
        )
    except OSError as exc:
        raise ValueError(f"cannot resolve {host!r}: {exc}") from exc

    addresses = []
    for info in infos:
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    if len(addresses) != 1:
        found = ", ".join(addresses) if addresses else "none"
        raise ValueError(
            f"{host!r} resolves to {len(addresses)} IPv4 addresses ({found}); "
            "give a single target IPv4 address"
        )
    return addresses[0]


def _printable(data):
    """Render untrusted TFTP error text without terminal control characters."""
    return "".join(
        chr(byte) if 32 <= byte < 127 else f"\\x{byte:02x}"
        for byte in data
    )


def validate_response(
    packet,
    peer,
    target_ip,
    server_port_range=SERVER_PORT_RANGE,
):
    """Return a readiness result, or None for an unacceptable packet.

    Results are ("data", payload_length) for a valid DATA block 1, or
    ("error", code, printable_message) for a complete ERROR packet.
    """
    try:
        peer_ip, peer_port = peer[0], peer[1]
        low, high = server_port_range
    except (IndexError, TypeError, ValueError):
        return None

    try:
        peer_matches = peer_ip == target_ip and low <= peer_port <= high
    except TypeError:
        return None
    if not peer_matches:
        return None
    if not isinstance(packet, (bytes, bytearray, memoryview)):
        return None
    if len(packet) < 4:
        return None

    opcode = int.from_bytes(packet[:2], "big")
    if opcode == OP_DATA:
        if len(packet) > 4 + MAX_DATA_PAYLOAD:
            return None
        block = int.from_bytes(packet[2:4], "big")
        if block != 1:
            return None
        return ("data", len(packet) - 4)

    if opcode == OP_ERROR:
        # RFC1350: opcode(16), error code(16), message, NUL.
        if len(packet) < 5 or packet[-1] != 0:
            return None
        message = packet[4:-1]
        if b"\0" in message:
            return None
        code = int.from_bytes(packet[2:4], "big")
        return ("error", code, _printable(message))

    return None


def _wait_ready(
    target_ip,
    timeout,
    *,
    destination_port,
    server_port_range,
    socket_factory=None,
    clock=time.monotonic,
):
    """Internal worker; destination/ports are fixed by wait_for_ready().

    The keyword seam lets tests use an ephemeral local UDP server.  It is not
    exposed by the command line, so normal operation always uses UDP69 and the
    bootloader's fixed source-port range.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number")

    deadline = clock() + timeout
    sock = (socket_factory or (lambda: socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    )))()
    try:
        while True:
            remaining = deadline - clock()
            if remaining <= 0:
                return None
            sock.settimeout(min(RETRY_INTERVAL, remaining))
            sock.sendto(RRQ_PACKET, (target_ip, destination_port))

            while True:
                remaining = deadline - clock()
                if remaining <= 0:
                    return None
                sock.settimeout(min(RETRY_INTERVAL, remaining))
                try:
                    packet, peer = sock.recvfrom(MAX_DATAGRAM)
                except (socket.timeout, ConnectionResetError):
                    # Windows can surface an ICMP port-unreachable as a UDP
                    # reset while the bootloader's port is still coming back.
                    break
                result = validate_response(
                    packet, peer, target_ip, server_port_range
                )
                if result is not None:
                    return result
    finally:
        sock.close()


def wait_for_ready(
    target_ip,
    timeout=120.0,
    *,
    socket_factory=None,
    clock=time.monotonic,
):
    """Wait for the fixed probe RRQ to be answered by the recovery loop."""
    return _wait_ready(
        target_ip,
        timeout,
        destination_port=TFTP_PORT,
        server_port_range=SERVER_PORT_RANGE,
        socket_factory=socket_factory,
        clock=clock,
    )


def _positive_timeout(value):
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise argparse.ArgumentTypeError("must be positive and finite")
    return timeout


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Wait for the MR1500X recovery bootloader to serve TFTP again "
            "after a firmware push. Only harmless RRQs for probe.bin are sent."
        ),
        epilog=(
            "Success means the TFTP recovery loop is available. It is NOT "
            "flash readback or verification. Exit status: 0 ready, "
            "1 not ready/timeout, 2 command-line or target-resolution error."
        ),
    )
    parser.add_argument(
        "target",
        help="device IPv4 address or hostname resolving to one IPv4 address",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_timeout,
        default=120.0,
        metavar="SECONDS",
        help="total wait time in seconds (default: 120)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        target_ip = resolve_single_ipv4(args.target)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(
        f"waiting up to {args.timeout:g}s for {target_ip}:{TFTP_PORT} "
        "to answer RRQ for probe.bin (octet)"
    )
    try:
        result = wait_for_ready(target_ip, args.timeout)
    except (OSError, ValueError) as exc:
        print(f"error: could not wait for the bootloader: {exc}", file=sys.stderr)
        return 1

    if result is None:
        print(
            f"NOT READY: no valid recovery TFTP reply from {target_ip} "
            f"within {args.timeout:g}s."
        )
        print(
            "This is not flash readback or verification; retry later before "
            "power-cycling."
        )
        return 1

    if result[0] == "data":
        print(f"reply: DATA block 1 ({result[1]} payload bytes, not saved)")
    else:
        print(f"reply: TFTP ERROR {result[1]}: {result[2]}")
    print("READY: the recovery TFTP loop is available again.")
    print(
        "NOTICE: this confirms TFTP availability only; it is NOT flash "
        "readback or verification."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
