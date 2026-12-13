import struct
import unittest
from hashlib import sha256
from unittest.mock import patch

from coop import combat


BAT = 0x164000
HP = BAT + 0x68


def encounter(hp=39, bat=BAT):
    ram = bytearray(0x200000)
    ram[0xF1AB0:0xF1AB2] = bytes((9, 3))
    for address, value in (
        (0xF196C, 1), (0xF190C, 1),
        (0xF19FC, 0x8011F9F0), (0xF1928, 0x8011F9F0),
        (0x11F9F0, 0x80000000 + bat), (0xF1930, 0x80000000 + bat),
        (bat + 4, 2), (bat + 0x3C, 0x80000000 + bat + 0x50),
    ):
        struct.pack_into("<I", ram, address, value)
    ram[bat + 0x27] = 1
    struct.pack_into("<HH", ram, bat + 0x68, hp, 39)
    ram[0x798F0:0x79910] = bytes(range(32))
    ram[bat + 0x50:bat + 0x68] = bytes(range(24))
    return ram


class CombatTests(unittest.TestCase):
    def setUp(self):
        synthetic = sha256(bytes(range(32)) + bytes(range(24))).digest()
        identity = patch.dict(combat._ENCOUNTERS, {3: {2: (1, synthetic)}})
        identity.start()
        self.addCleanup(identity.stop)
        self.zero = combat.Damage().observe(encounter(0))
        self.assertEqual(len(self.zero), combat.SAMPLE_SIZE)

    def test_cross_heap_hit_only_changes_hp_and_is_not_echoed(self):
        local, remote = combat.Damage(), combat.Damage()
        ram = memoryview(encounter())
        local.observe(ram)
        remote.observe(encounter())
        packet = remote.observe(encounter(17, bat=0x182000))
        self.assertTrue(local.receive(ram, packet))
        self.assertEqual(ram, encounter(17))
        self.assertEqual(local.observe(ram), b"")
        self.assertFalse(local.receive(ram, packet))
        ram[HP] += 1
        self.assertFalse(local.receive(ram, packet))
        self.assertEqual(ram[HP], 18)
        self.assertTrue(local.receive(ram, self.zero))
        self.assertEqual(ram, encounter(0))

    def test_simultaneous_hits_and_randomized_maximum(self):
        a, b = combat.Damage(), combat.Damage()
        small, big = encounter(38), encounter()
        small[HP+2] = 38
        self.assertEqual(a.observe(small), b.observe(big))
        small[HP] -= 10
        big[HP] -= 5
        pa, pb = a.observe(small), b.observe(big)
        self.assertTrue(a.receive(small, pb))
        self.assertTrue(b.receive(big, pa))
        self.assertEqual((small[HP], big[HP]), (23, 24))
        self.assertEqual(a.observe(small), pa)
        self.assertEqual(b.observe(big), pb)

    def test_death_is_published_during_combat_but_writes_wait(self):
        ram = encounter()
        ram[0xF196C] = 2
        local = combat.Damage()
        self.assertFalse(local.receive(ram, self.zero))
        self.assertEqual(ram[HP], 39)
        ram[0xF196C] = 1
        self.assertTrue(local.receive(ram, b""))
        self.assertEqual(ram[HP], 0)
        ram[0xF196C] = 2
        self.assertEqual(local.observe(ram), self.zero)
        struct.pack_into("<I", ram, 0x11F9F0, 0)
        self.assertEqual(local.observe(ram), self.zero)
        self.assertEqual(combat.sample(ram), {})

    def test_reject_inactive_or_wrong_actor(self):
        for address in (
            0xF1AB0, 0xF1AB1, 0xF196C, 0xF190C, 0xF1A48, 0xF1AA0,
            0xF19FC, 0xF1928, 0xF1930, 0x798F0,
            BAT, BAT + 4, BAT + 0x27, BAT + 0x3C, BAT + 0x50, HP + 1, HP + 2,
        ):
            with self.subTest(address=hex(address)):
                ram = encounter()
                ram[address] ^= 1
                self.assertEqual(combat.sample(ram), {})
                self.assertFalse(combat.Damage().receive(ram, self.zero))
                self.assertEqual(ram[HP], 39)

    def test_invalid_pointers_and_short_memory(self):
        self.assertEqual(combat.sample(bytearray(100)), {})
        for node in (0, 0x8011F9F0, 0x80164001, 0x801FFFF0, 0xFFFFFFFF):
            ram = encounter()
            for address in (0x11F9F0, 0xF1930):
                struct.pack_into("<I", ram, address, node)
            self.assertEqual(combat.sample(ram), {})
            self.assertFalse(combat.Damage().receive(ram, self.zero))

    def test_ignore_malformed_or_unrelated_packets(self):
        ram = encounter()
        bad = bytes([self.zero[0] ^ 1]) + self.zero[1:]
        for packet in (b"", bad, self.zero[:-1], self.zero+b"x"):
            self.assertFalse(combat.Damage().receive(ram, packet))
        self.assertEqual(ram, encounter())

    def test_multiple_targets_do_not_share_damage_or_follow_cycles(self):
        ram = encounter()
        ram[0xF1AB1] = 5
        other = BAT+0x3000
        slots = {}
        for index, actor in enumerate((BAT, other)):
            slot = 3+index
            struct.pack_into("<I", ram, 0xF1928+4*slot, 0x80000000+actor)
            struct.pack_into("<I", ram, actor+4, slot)
            struct.pack_into("<I", ram, actor+0x3C, 0x80000000+actor+0x50)
            struct.pack_into("<HH", ram, actor+0x68, 160, 160)
            ram[actor+0x27] = index+1
            ram[actor+0x50] = index
            identity = sha256(ram[0x798F0:0x79910]+ram[actor+0x50:actor+0x68]).digest()
            slots[slot] = (index+1, identity)
        struct.pack_into("<I", ram, BAT, 0x80000000+other)
        with patch.dict(combat._ENCOUNTERS, {5: slots}):
            local, remote = combat.Damage(), combat.Damage()
            source = ram[:]
            remote.observe(source)
            source[HP] -= 30
            partial = remote.observe(source)
            source[other+0x68] = 0
            total = remote.observe(source)
            self.assertTrue(local.receive(ram, total))
            self.assertEqual((ram[HP], ram[other+0x68]), (130, 0))
            self.assertFalse(local.receive(ram, partial))
            struct.pack_into("<I", ram, other, 0x80000000+BAT)
            self.assertEqual(combat.sample(ram), {})


if __name__ == "__main__":
    unittest.main()
