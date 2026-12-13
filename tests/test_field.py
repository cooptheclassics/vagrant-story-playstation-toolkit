import struct
import unittest
from unittest.mock import Mock, patch

from coop import field
from coop.session import FRESH, Session, State


def stage():
    # Synthetic RAM contains no game code. The tests stub only the revision check.
    ram = bytearray(0x200000)
    for address, value in (
        (0xF1928, 0x8011F9F0), (0xF19FC, 0x8011F9F0),
        (0xF196C, 1), (0xF190C, 1), (field.CALL, field.ORIGINAL),
        (field.ACTOR+0x44, 0x801203A4), (0xF4538, 0x801203A4),
        (field.MODEL+0x68, 0x80122890), (field.MODEL+0x183C, 0x71C),
        (field.MODEL, field.BONES), (0xF1AB0, 9),
    ):
        struct.pack_into('<I', ram, address, value)
    return ram


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.ram = stage()
        self.link = Mock(connected=True)
        self.link.poll.return_value = None
        self.session = Session(self.link)
        self.pose = field.Pose((200, -10, 20), 512, (5, -602, 0), tuple(range(72)))

    def message(self, room=(9, 0), echo=None, pose=True):
        return State(room, 4, self.session.visit if echo is None else echo,
                     self.pose if pose else None, b"").encode()

    def tick(self, data=None):
        self.link.poll.return_value = data
        self.session.tick(self.ram)
        return self.session.puppet.visible

    def test_wrong_overlay_untouched(self):
        before = self.ram[:]
        self.assertFalse(self.tick(self.message()))
        self.assertEqual(before, self.ram)
        self.assertIsNone(field.room(self.ram[:100]))

    def test_wire_format(self):
        packet = self.message()
        self.assertEqual(State.decode(packet).pose, self.pose)
        self.assertIsNone(State.decode(packet + b"!"))
        self.assertIsNone(State.decode(packet[:-1]))
        self.assertIsNone(State.decode(b""))
        bad = bytearray(packet)
        bad[18] = 3
        self.assertIsNone(State.decode(bad))
        self.assertIsNone(field.Pose.decode(b"\xff"*len(self.pose.encode())))

    @patch("coop.field.battle_loaded", return_value=True)
    def test_same_visit_only(self, _):
        self.assertFalse(self.tick())
        old = self.message()
        self.assertFalse(self.tick(self.message(echo=0)))
        self.assertTrue(self.tick(old))
        self.assertFalse(self.tick(self.message(room=(9, 3))))
        self.ram[0xF1A48] = 1
        self.assertFalse(self.tick(old))
        self.ram[0xF1A48] = 0
        self.assertFalse(self.tick(old))
        self.assertTrue(self.tick(self.message()))
        self.assertFalse(self.tick(self.message(pose=False)))
        self.assertEqual(field.word(self.ram, field.ENABLE), 0)

    @patch("coop.field.battle_loaded", return_value=True)
    def test_patch_uses_private_clone_and_original_asset_pointer(self, _):
        before = self.ram[:]
        self.tick()
        self.assertTrue(self.tick(self.message()))
        self.assertEqual(field.word(self.ram, field.CALL), field.PATCHED)
        self.assertLess(field.HOOK+len(field.ROUTINE), field.ENABLE)
        self.assertEqual(self.ram[:field.HOOK], before[:field.HOOK])
        self.assertEqual(self.ram[field.COPY+field.SIZE:field.CALL],
                         before[field.COPY+field.SIZE:field.CALL])
        self.assertEqual(self.ram[field.CALL+4:], before[field.CALL+4:])
        self.assertEqual(field.word(self.ram, field.COPY+0x68), 0x80122890)
        self.assertEqual(struct.unpack_from("<3h", self.ram, field.COPY+0x1C), self.pose.position)

    @patch("coop.field.battle_loaded", return_value=True)
    def test_no_writes_into_occupied_ram(self, _):
        self.ram[field.COPY+42] = 3
        self.tick()
        with self.assertRaises(RuntimeError):
            self.tick(self.message())
        self.assertEqual(field.word(self.ram, field.CALL), field.ORIGINAL)

    @patch("coop.field.battle_loaded", return_value=True)
    def test_stale_peer_menu_and_lost_link(self, _):
        with patch("coop.session.monotonic", return_value=1) as clock:
            self.tick()
            self.assertTrue(self.tick(self.message()))
            clock.return_value += FRESH + .01
            self.assertFalse(self.tick())
            self.assertTrue(self.tick(self.message()))
            self.ram[0xF196C] = 5
            self.assertFalse(self.tick())
            self.ram[0xF196C] = 1
            self.link.connected = False
            self.assertFalse(self.tick(self.message()))
