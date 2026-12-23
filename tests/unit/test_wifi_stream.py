"""Tests for WIFIStream socket write semantics."""

import socket
import struct
import threading
import time

from carveracontroller.protocols.framing import PTYPE_FILE_DATA, build_frame
from carveracontroller.WIFIStream import TCP_PORT, MachineDetector, WIFIStream, split_host_port
from carveracontroller.XMODEM import XMODEM


class DeterministicShortWriteSocket:
    """Socket double that accepts only a prefix from each ``send`` call."""

    def __init__(self, short_write_size):
        self.short_write_size = short_write_size
        self.send_calls = 0
        self.sendall_calls = 0
        self.wire = bytearray()

    def send(self, data):
        self.send_calls += 1
        accepted = min(self.short_write_size, len(data))
        self.wire.extend(data[:accepted])
        return accepted

    def sendall(self, data):
        self.sendall_calls += 1
        self.wire.extend(data)


def test_split_host_port_keeps_an_explicit_port():
    assert split_host_port("192.168.1.31:2223") == ("192.168.1.31", 2223)
    assert split_host_port("carvera.local") == ("carvera.local", TCP_PORT)


def test_busy_check_does_not_treat_host_port_as_a_hostname(monkeypatch):
    seen = {}

    def fake_connect(address, timeout=None):
        seen["address"] = address
        seen["timeout"] = timeout
        raise OSError("stop")

    monkeypatch.setattr(socket, "create_connection", fake_connect)
    assert MachineDetector().is_machine_busy("192.168.1.31:2223") is True
    assert seen["address"] == ("192.168.1.31", 2223)


def _discovery_detector(sock):
    """MachineDetector wired to a fake discovery socket, inside the scan window."""
    detector = MachineDetector()
    detector.sock = sock
    now = time.time()
    detector.t = detector.tr = now
    return detector


class _QueueSocket:
    """Fake non-blocking UDP socket that yields queued datagrams then raises."""

    def __init__(self, packets):
        self.packets = list(packets)

    def recvfrom(self, size):
        if not self.packets:
            raise BlockingIOError
        return self.packets.pop(0), ("192.168.1.1", 5555)

    def close(self):
        pass


def test_machine_discovery_drains_every_pending_datagram():
    """One poll collects all queued machines, not just the first datagram."""
    detector = _discovery_detector(
        _QueueSocket(
            [
                b"Carvera-A,192.168.1.10,2222,0",
                b"Carvera-B,192.168.1.11,2222,1",
                b"Carvera-A,192.168.1.10,2222,0",  # duplicate name is ignored
            ]
        )
    )
    assert detector.check_for_responses() is None
    assert [machine["machine"] for machine in detector.machine_list] == ["Carvera-A", "Carvera-B"]
    assert detector.machine_list[0]["ip"] == "192.168.1.10"
    assert detector.machine_list[1]["busy"] is True


def test_machine_discovery_skips_a_malformed_datagram():
    """A packet that fails to parse must not abort the drain of the rest."""
    detector = _discovery_detector(
        _QueueSocket(
            [
                b"\xff\xfe bad",  # invalid UTF-8
                b"Carvera-C,192.168.1.12,not-a-port,0",  # non-numeric port
                b"Carvera-D,192.168.1.13,2222,0",
            ]
        )
    )
    detector.check_for_responses()
    assert [machine["machine"] for machine in detector.machine_list] == ["Carvera-D"]
    assert "Carvera-C" not in detector.machine_name_list


def _xmodem8k_frame():
    modem = XMODEM(lambda _size, _timeout=0.5: None, lambda data, _timeout=0.5: len(data))
    payload = b"x" * 8192
    framed_payload = bytes([len(payload) >> 8, len(payload) & 0xFF]) + payload
    return bytes(modem._make_send_header(8192, 1) + framed_payload + modem._make_send_checksum(1, framed_payload))


def _makera_file_data_frame():
    """Full Makera FILE_DATA frame as emitted by XMODEM.send() via putc."""
    seq = struct.pack(">I", 1)
    file_data = b"x" * 8192
    return build_frame(PTYPE_FILE_DATA, seq + file_data)


def _assert_putc_writes_complete_frame(frame):
    stream = WIFIStream.__new__(WIFIStream)
    stream.socket = DeterministicShortWriteSocket(short_write_size=2048)

    result = stream.putc(frame)

    assert len(stream.socket.wire) == len(frame)
    assert bytes(stream.socket.wire) == frame
    assert stream.socket.send_calls == 0
    assert stream.socket.sendall_calls == 1
    assert result == len(frame)


def test_putc_sends_the_complete_xmodem_frame_and_returns_its_length():
    frame = _xmodem8k_frame()
    assert len(frame) == 8199, "fixture must model a complete xmodem8k frame"
    _assert_putc_writes_complete_frame(frame)


def test_putc_sends_the_complete_makera_file_data_frame_and_returns_its_length():
    frame = _makera_file_data_frame()
    assert len(frame) == 8205, "fixture must model a complete Makera FILE_DATA frame"
    _assert_putc_writes_complete_frame(frame)


def test_open_sets_tcp_nodelay():
    """open() should disable Nagle's algorithm via TCP_NODELAY."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _accept():
        conn, _ = srv.accept()
        conn.close()

    thread = threading.Thread(target=_accept, daemon=True)
    thread.start()

    stream = WIFIStream()
    stream.open(f"127.0.0.1:{port}")
    try:
        assert stream.socket.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0
    finally:
        stream.close()
        thread.join(timeout=2.0)
        srv.close()
