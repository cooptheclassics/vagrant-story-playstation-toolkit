"""Optional shared damage for two verified Wine Cellar encounters.

The caller supplies a fresh peer sample from the same room visit. Run between
frames. Both games keep their own AI and resolve attacks independently.
"""

from hashlib import sha256
from struct import Struct

_U16 = Struct("<H")
_U32 = Struct("<I")
_BASE = 0x80000000
_ASHLEY = 0x11F9F0
_SLOTS = 0xF1928
# Map -> local slot -> (actor tag, SHA-256 of zone load code + name field).
# The slot numbers and all pointers are resolved locally, never sent by a peer.
_ENCOUNTERS = {
    3: {2: (1, bytes.fromhex("62bdecc7e0ad91a75bc29d9230cea13303d2a001d85bbabcd95a03d794f737a5"))},
    5: {
        3: (1, bytes.fromhex("bf43dbaebe7cd0950601cd71375549908e8262c933068f7a7fa1ae5be4c16f73")),
        4: (2, bytes.fromhex("65d34e8bff42c87021817f88884202e0d965353b7aad7ddd9646fde2fd0be9af")),
    },
}
_RECORD = Struct("<8sH")
SAMPLE_SIZE = _RECORD.size
DEAD = 0xFFFF


def _targets(ram, *, writing=False):
    """Revalidate the entire linked list before touching an HP field."""
    if len(ram) != 0x200000 or ram[0xF1AB0] != 9:
        return {}
    allowed = _ENCOUNTERS.get(ram[0xF1AB1])
    if not allowed:
        return {}

    def word(at):
        return _U32.unpack_from(ram, at)[0]

    # The destination map appears before the screen fades and actors unload.
    if word(0xF1A48) or word(0xF1AA0) or word(0xF190C) != 1:
        return {}
    mode = word(0xF196C)
    if mode != 1 and (writing or mode != 2):
        return {}
    if word(0xF19FC) != _BASE + _ASHLEY or word(_SLOTS) != _BASE + _ASHLEY:
        return {}

    # Unlinked crates and story actors can have HP as well. Never scan the
    # whole table for a numeric match. A malformed list invalidates the visit.
    found = {}
    node = word(_ASHLEY)
    while node:
        actor = node - _BASE
        if actor % 4 or not _ASHLEY + 0xA00 <= actor <= len(ram) - 0xA00:
            return {}
        slot = word(actor + 4)
        if slot not in allowed or node != word(_SLOTS + slot*4) or word(actor+0x3C) != node+0x50:
            return {}
        tag, expected = allowed[slot]
        maximum = _U16.unpack_from(ram, actor + 0x6A)[0]
        if ram[actor + 0x27] != tag or not 1 <= maximum <= 255:
            return {}
        identity = sha256(ram[0x798F0:0x79910])
        identity.update(ram[actor + 0x50:actor + 0x68])
        if identity.digest() != expected or _U16.unpack_from(ram, actor + 0x68)[0] > maximum:
            return {}
        key = expected[:8]
        if key in found:
            return {}
        found[key] = actor + 0x68
        node = word(actor)
    return found


def sample(ram):
    """Current HP by identity. Absence is not evidence of death."""
    return {key: ram[hp] for key, hp in _targets(ram).items()}


class Damage:
    """Cumulative contributions per peer. A repeated packet never hits twice."""

    def __init__(self):
        self.last = {}
        self.sent = {}
        self.received = {}
        self.consumed = {}

    def observe(self, ram):
        # Only decreases since our previous local observation count. A heal
        # raises the baseline for the next hit. Random initial HP is irrelevant.
        for key, hp in sample(ram).items():
            delta = max(0, self.last.get(key, hp) - hp)
            self.last[key] = hp
            previous = self.sent.get(key, 0)
            if hp == 0:
                self.sent[key] = DEAD
            elif previous != DEAD and delta:
                self.sent[key] = min(DEAD-1, previous + delta)
        # Keep sending the final total even after the game frees the actor.
        return b"".join(_RECORD.pack(key, count) for key, count in self.sent.items())

    def receive(self, ram, packet):
        """Apply each peer's new contribution once, only in free movement."""
        if len(packet) not in (0, SAMPLE_SIZE, 2*SAMPLE_SIZE):
            return False
        allowed = _ENCOUNTERS.get(ram[0xF1AB1], {}) if len(ram) == 0x200000 else {}
        for key, count in _RECORD.iter_unpack(packet):
            if any(key == digest[:8] for _, digest in allowed.values()):
                self.received[key] = max(self.received.get(key, 0), count)
        if self.received == self.consumed:
            return False
        changed = False
        for key, offset in _targets(ram, writing=True).items():
            count = self.received.get(key, 0)
            delta = count - self.consumed.get(key, 0)
            if delta <= 0:
                continue
            hp = ram[offset]
            target = 0 if count == DEAD else max(0, hp - delta)
            self.consumed[key] = count
            if target < hp:
                _U16.pack_into(ram, offset, target)
                self.last[key] = target  # do not echo the incoming hit
                changed = True
        return changed
