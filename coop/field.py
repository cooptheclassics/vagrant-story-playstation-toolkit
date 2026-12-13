"""USA field rendering. Only the local emulator supplies pointers and code."""

from dataclasses import dataclass
from hashlib import sha256
from struct import Struct, pack, unpack_from

# Physical offsets, as exposed by RETRO_MEMORY_SYSTEM_RAM.
ACTOR = 0x11F9F0
MODEL = 0x1203A4
CALL = 0xAF22C
DRAW = 0xB28A8
ROOT = 0xB07DC
HOOK = 0xBF00
ENABLE = 0xBFF0
COPY = 0xC000
SIZE = 0x1900
BONES = 24
ORIGINAL = 0x0C000000 | (DRAW >> 2)
PATCHED = 0x0C000000 | (HOOK >> 2)
_SIGNATURE = '0810450ba67fda6452c01243d29332c2933d364854d063b475e1600603217335'
_WORD = Struct("<I")
_TRIPLE = Struct("<3h")
_POSE = Struct("<3hH3h" + "3h" * BONES)


def word(ram, offset):
    return _WORD.unpack_from(ram, offset)[0]


def battle_loaded(ram):
    if len(ram) != 0x200000 or word(ram, CALL) not in (ORIGINAL, PATCHED):
        return False
    digest = sha256()
    for a, b in ((0xAF200, CALL), (CALL+4, 0xAF240), (ROOT, ROOT+32),
                 (DRAW, DRAW+32), (0x798F0, 0x79910)):
        digest.update(ram[a:b])
    return digest.hexdigest() == _SIGNATURE


def room(ram):
    # Map bytes change *before* the old room is unloaded. Test transition and
    # reachability as well as the ID. Menus keep the visit but suppress drawing.
    if not battle_loaded(ram) or word(ram, 0xF1A48) or word(ram, 0xF1AA0):
        return None
    if word(ram, 0xF1928) != 0x80000000 + ACTOR or word(ram, 0xF19FC) != 0x80000000 + ACTOR:
        return None
    if word(ram, 0xF196C) in (0, 3):
        return None
    return (ram[0xF1AB0], ram[0xF1AB1])


def active(ram):
    return (word(ram, 0xF196C) in (1, 2) and word(ram, 0xF190C) == 1
            and word(ram, ACTOR + 0x44) == 0x80000000 + MODEL
            and word(ram, 0xF4538) == 0x80000000 + MODEL
            and word(ram, MODEL + 0x68) == 0x80122890
            and ram[MODEL] == BONES and not (word(ram, MODEL + 8) & 0x2001)
            and unpack_from('<H', ram, MODEL + 0x183C)[0] == 0x71C)


@dataclass(frozen=True)
class Pose:
    position: tuple[int, int, int]
    yaw: int
    root: tuple[int, int, int]
    angles: tuple[int, ...]

    @classmethod
    def capture(cls, ram):
        # Skip each record's fourth halfword (local animation bookkeeping).
        bones = tuple(v for i in range(BONES)
                      for v in _TRIPLE.unpack_from(ram, MODEL + 0x704 + 8*i))
        return cls(_TRIPLE.unpack_from(ram, MODEL+0x1C),
                   unpack_from('<H', ram, MODEL+0x26)[0] & 4095,
                   _TRIPLE.unpack_from(ram, MODEL+0x84C), bones)

    def encode(self):
        return _POSE.pack(*self.position, self.yaw, *self.root, *self.angles)

    @classmethod
    def decode(cls, data):
        if len(data) != _POSE.size:
            return None
        v = _POSE.unpack(data)
        if v[3] >= 4096 or any(abs(n) > 2048 for n in v[4:7]):
            return None
        return cls(v[:3], v[3], v[4:7], v[7:])


def _routine():
    # R3000A, little endian. Only wrap the local body draw. Other models jump
    # straight to the game's renderer with their original arguments and ra.
    code = [
        0x3C088012, 0x350803A4,  # t0 = local model
        0x14880000, 0x3C098000,  # bne a0,t0,original / lui t1,0x8000
        0x35290000 | ENABLE, 0x8D290000,  # t1 = *enable
        0x00000000, 0x11200000, 0x00000000,  # load delay, beqz t1,original, nop
        0x27BDFFD8, 0xAFBF0024,  # sp -= 40, save ra and incoming arguments
        0xAFA40010, 0xAFA50014,
        0x3C081F80, 0x8D0903B0, 0x8D0A03B4,  # local world origin in scratchpad
        0xAFA90018, 0xAFAA001C,
        0x3C048000, 0x3484C000,  # a0 = &copy
        0x8C89084C, 0x8C8A0850,  # scaled root offset
        0xAD0903B0, 0xAD0A03B4,
        0x0C000000 | (ROOT >> 2), 0,  # rotate offset and add peer XYZ
        0x3C048000, 0x3484C000,  # a0 = &copy
        0x8FA50014, 0x00003021,  # a1 = local camera, a2 = 0
        ORIGINAL, 0,             # draw peer first into local ordering table
        0x3C081F80, 0x8FA90018, 0x8FAA001C,
        0xAD0903B0, 0xAD0A03B4,  # restore local origin
        0x8FA40010, 0x8FA50014, 0x8FBF0024,
        0x00003021, 0x27BD0028,  # a2 = 0, restore sp
    ]
    for branch in (2, 7):
        code[branch] |= len(code) - branch - 1
    code += [0x08000000 | (DRAW >> 2), 0]  # tail call
    return pack(f"<{len(code)}I", *code)


ROUTINE = _routine()


class Puppet:
    """Only install into unused RAM after verifying the overlay and actor."""

    def __init__(self):
        self.installed = False
        self.visible = False

    def hide(self, ram):
        self.visible = False
        if self.installed:
            if ram[HOOK:HOOK+len(ROUTINE)] != ROUTINE:
                raise RuntimeError("Draw hook memory changed. Stopping this session.")
            _WORD.pack_into(ram, ENABLE, 0)

    def draw(self, ram, peer):
        self.hide(ram)
        if peer is None or room(ram) is None or not active(ram):
            return
        here = _TRIPLE.unpack_from(ram, MODEL+0x1C)
        if any(abs(a-b) > 1200 for a, b in zip(here, peer.position)):
            return
        if not self.installed:
            if word(ram, CALL) != ORIGINAL or any(ram[HOOK:COPY+SIZE]):
                raise RuntimeError("Unsupported draw site or occupied scratch RAM")
            ram[HOOK:HOOK+len(ROUTINE)] = ROUTINE
            self.installed = True

        # This is a render-only snapshot. Never insert it in either actor list.
        # All asset, mesh and texture references originate from the local game.
        ram[COPY:COPY+SIZE] = ram[MODEL:MODEL+SIZE]
        _TRIPLE.pack_into(ram, COPY+0x1C, *peer.position)
        _TRIPLE.pack_into(ram, COPY+0x24, 0, peer.yaw, 0)
        _TRIPLE.pack_into(ram, COPY+0x84C, *(int((v >> 1)*0x71C/4096) for v in peer.root))
        for i in range(BONES):
            _TRIPLE.pack_into(ram, COPY+0x704+8*i, *peer.angles[i*3:i*3+3])
        ram[COPY+0x6F0:COPY+0x6F3] = bytes((27, 13, 253))  # cool tint
        _WORD.pack_into(ram, ENABLE, 1)
        if word(ram, CALL) == ORIGINAL:
            _WORD.pack_into(ram, CALL, PATCHED)
        self.visible = True
