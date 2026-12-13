"""Two-player UDP state exchange. Call send and poll every tick on both sides.

Set peer=None on the host. A guest sends a hello and echoes a fresh host nonce
before the host accepts its first state. Each direction has a sequence counter.
Use a random, private key per party. HMAC authenticates packets without hiding
their contents. No relay, retransmission or clock synchronization is required.
"""

import hmac
import secrets
import socket
import struct
from time import monotonic

MAX_PAYLOAD = 1024
TIMEOUT = 3.0
_HEADER = struct.Struct("!4sc16s16sQ")  # protocol, role, sender, recipient, sequence
_MAGIC = b"VS2\x01"
_EMPTY = bytes(16)
_TAG = 16
_MAX_PACKET = _HEADER.size + MAX_PAYLOAD + _TAG


class Link:
    def __init__(self, bind: tuple[str, int], peer: tuple[str, int] | None, key: str):
        if not key.strip():
            raise ValueError("A private session key is required")
        self._key = key.encode("utf-8")
        self._host = peer is None
        self.peer = None if self._host else (socket.gethostbyname(peer[0]), peer[1])
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.bind(bind)
            self._sock.setblocking(False)
            self.address = self._sock.getsockname()
        except OSError:
            self._sock.close()
            raise
        self._reset()

    def _reset(self):
        if self._host:
            self.peer = None
        self._nonce = secrets.token_bytes(16)
        self._remote = _EMPTY
        self._sent = self._received = 0
        self._deadline = None

    @property
    def connected(self) -> bool:
        return self._received > 0 and monotonic() < self._deadline

    def _expire(self):
        if self._deadline is not None and monotonic() >= self._deadline:
            self._reset()

    def _tag(self, packet: bytes) -> bytes:
        return hmac.digest(self._key, packet, "sha256")[:_TAG]

    def _emit(self, address, target, seq=0, body=b""):
        role = b"H" if self._host else b"G"
        packet = _HEADER.pack(_MAGIC, role, self._nonce, target, seq) + body
        try:
            self._sock.sendto(packet + self._tag(packet), address)
        except (BlockingIOError, ConnectionResetError, ConnectionRefusedError):
            pass  # UDP peer offline or socket busy. Next tick carries fresh state.

    def send(self, payload: bytes) -> None:
        if len(payload) > MAX_PAYLOAD:
            raise ValueError(f"State exceeds {MAX_PAYLOAD} bytes")
        self._expire()
        if self.peer is None:
            return
        if self._remote == _EMPTY:
            self._emit(self.peer, _EMPTY)  # guest hello
        else:
            self._sent += 1
            self._emit(self.peer, self._remote, self._sent, payload)

    def poll(self) -> bytes | None:
        """Return only the newest fresh state seen in this bounded drain."""
        self._expire()
        newest = None
        for _ in range(128):
            try:
                data, addr = self._sock.recvfrom(_MAX_PACKET + 1)
            except (BlockingIOError, ConnectionResetError, ConnectionRefusedError):
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) == 10040:  # oversized datagram
                    continue
                raise
            if self.peer is not None and addr != self.peer:
                continue
            if not _HEADER.size + _TAG <= len(data) <= _MAX_PACKET:
                continue
            packet = data[:-_TAG]
            if not hmac.compare_digest(self._tag(packet), data[-_TAG:]):
                continue
            magic, role, source, target, seq = _HEADER.unpack_from(packet)
            if magic != _MAGIC or role != (b"G" if self._host else b"H") or source == _EMPTY:
                continue
            if seq == 0:  # hello or challenge cannot displace an active peer
                if len(packet) != _HEADER.size or self._remote != _EMPTY:
                    continue
                if self._host and target == _EMPTY:
                    if self._deadline is None:
                        self._deadline = monotonic() + TIMEOUT
                    self._emit(addr, source)
                elif not self._host and target == self._nonce:
                    self._remote = source
                    self._deadline = monotonic() + TIMEOUT
                continue
            if target != self._nonce or seq <= self._received:
                continue
            if source != self._remote and not (self._host and self.peer is None):
                continue
            self.peer, self._remote = addr, source
            self._received = seq
            self._deadline = monotonic() + TIMEOUT
            newest = packet[_HEADER.size:]
        return newest

    def close(self) -> None:
        self._sock.close()
        self._reset()
