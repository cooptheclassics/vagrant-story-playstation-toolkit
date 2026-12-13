"""Room visits must be acknowledged before either side can affect the other."""

from dataclasses import dataclass
import secrets
from struct import Struct
from time import monotonic

from . import combat, field

_FRAME = Struct("<BBQQB")  # zone, map, visit token, echoed partner token, HP record count
FRESH = 0.35


@dataclass(frozen=True)
class State:
    room: tuple[int, int]
    visit: int
    echo: int
    pose: field.Pose | None
    losses: bytes

    def encode(self):
        header = _FRAME.pack(*self.room, self.visit, self.echo, len(self.losses)//combat.SAMPLE_SIZE)
        return header + self.losses + (self.pose.encode() if self.pose else b"")

    @classmethod
    def decode(cls, data):
        if len(data) < _FRAME.size:
            return None
        zone, room, visit, echo, count = _FRAME.unpack_from(data)
        size = count * combat.SAMPLE_SIZE
        if not visit or count > 2 or len(data) < _FRAME.size + size:
            return None
        body = data[_FRAME.size:]
        losses, body = body[:size], body[size:]
        pose = field.Pose.decode(body)
        if body and pose is None:
            return None
        return cls((zone, room), visit, echo, pose, losses)


class Session:
    def __init__(self, link, shared_damage=False):
        self.link = link
        self.shared_damage = shared_damage
        self.puppet = field.Puppet()
        self.room = self.peer = None
        self.visit = self.received = 0
        self.damage = combat.Damage()
        self.pair = None
        self.online = False
        self.applied = 0

    def tick(self, ram):
        """Run on the emulation thread between frames. No guest-supplied addresses."""
        here = field.room(ram)
        if here != self.room:
            self.room = here
            self.visit = secrets.randbits(64) or 1
            self.peer = None

        now = monotonic()
        incoming = self.link.poll()
        if incoming is not None:
            latest = State.decode(incoming)
            self.peer, self.received = latest, now
        if not self.link.connected or now - self.received > FRESH:
            self.peer = None
        # Preserve high-water marks through brief packet loss. A new room
        # token on either side creates a fresh pair, including on reconnect.
        if self.online and not self.link.connected:
            self.visit = secrets.randbits(64) or 1
            self.pair = None
        self.online = self.link.connected

        if here is None:
            self.link.send(b"")
            self.puppet.hide(ram)
            return

        same = self.peer and self.peer.room == here
        ready = same and self.peer.echo == self.visit
        playable = field.active(ram)
        if same and self.pair != (self.visit, self.peer.visit):
            self.pair = (self.visit, self.peer.visit)
            self.damage = combat.Damage()
        losses = self.damage.observe(ram) if same and self.shared_damage else b""
        self.link.send(State(here, self.visit, self.peer.visit if same else 0,
                             field.Pose.capture(ram) if playable else None, losses).encode())

        self.puppet.draw(ram, self.peer.pose if ready and playable else None)
        if ready and self.shared_damage and playable:
            if self.damage.receive(ram, self.peer.losses):
                self.applied += 1

    def status(self):
        if not self.link.connected:
            return "Waiting for partner"
        if not self.room or not self.peer:
            return "Connected | waiting for field"
        zone, number = self.room
        if self.peer.room != self.room:
            return f"Room {zone}/{number} | separate rooms"
        label = "Together" if self.puppet.visible else "Waiting for partner in field"
        return f"Room {zone}/{number} | {label}"
