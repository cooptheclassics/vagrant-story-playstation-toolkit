"""Loopback only. Run from the project root with unittest discover -s tests."""

import unittest
from unittest.mock import patch

from coop.link import Link, MAX_PAYLOAD, TIMEOUT

LOCAL = ("127.0.0.1", 0)


class LinkTests(unittest.TestCase):
    def endpoint(self, peer=None, key="test-party", bind=LOCAL):
        link = Link(bind, peer, key)
        self.addCleanup(link.close)
        return link

    def setUp(self):
        self.clock = self.enter_clock()
        self.host = self.endpoint()
        self.guest = self.endpoint(self.host.address)

    def enter_clock(self):
        clock = patch("coop.link.monotonic", return_value=10.0)
        self.addCleanup(clock.stop)
        return clock.start()

    def connect(self):
        self.host.send(b"no peer")
        self.guest.send(b"hello")
        self.assertIsNone(self.host.poll())
        self.assertIsNone(self.host.peer)
        self.assertIsNone(self.guest.poll())
        self.guest.send(b"guest")
        self.assertEqual(self.host.poll(), b"guest")
        self.assertEqual(self.host.peer, self.guest.address)
        self.host.send(b"host")
        self.assertEqual(self.guest.poll(), b"host")
        self.assertTrue(self.host.connected and self.guest.connected)

    def capture_guest_state(self):
        self.guest.send(b"captured")
        return self.host._sock.recvfrom(2048)[0]

    def test_bidirectional_and_newest_only(self):
        self.connect()
        for state in (b"a", b"b", b"c"):
            self.host.send(state)
        self.assertEqual(self.guest.poll(), b"c")
        self.assertIsNone(self.guest.poll())
        self.guest.send(b"")
        self.assertEqual(self.host.poll(), b"")

    def test_limits(self):
        with self.assertRaises(ValueError):
            self.endpoint(key=" ")
        self.connect()
        self.guest.send(bytes(MAX_PAYLOAD))
        self.assertEqual(self.host.poll(), bytes(MAX_PAYLOAD))
        with self.assertRaises(ValueError):
            self.guest.send(bytes(MAX_PAYLOAD + 1))

    def test_wrong_key_and_other_guest(self):
        other = self.endpoint(self.host.address, key="different")
        for _ in range(3):
            other.send(b"bad")
            self.assertIsNone(self.host.poll())
            self.assertIsNone(other.poll())
        self.assertIsNone(self.host.peer)
        self.connect()
        extra = self.endpoint(self.host.address)
        extra.send(b"try to join")
        self.assertIsNone(self.host.poll())
        self.assertIsNone(extra.poll())
        self.assertEqual(self.host.peer, self.guest.address)

    def test_malformed_tampered_reordered_and_replayed(self):
        self.connect()
        wire = self.capture_guest_state()
        tampered = bytearray(wire)
        tampered[-17] ^= 1
        for data in (b"x", bytes(4096), tampered):
            self.guest._sock.sendto(data, self.host.address)
        self.assertIsNone(self.host.poll())
        self.guest.send(b"new")
        self.guest._sock.sendto(wire, self.host.address)
        self.assertEqual(self.host.poll(), b"new")
        self.guest._sock.sendto(wire, self.host.address)
        self.assertIsNone(self.host.poll())

    def test_timeout_old_session_and_reconnect(self):
        self.connect()
        wire = self.capture_guest_state()
        self.clock.return_value += TIMEOUT
        self.assertFalse(self.host.connected or self.guest.connected)
        self.guest._sock.sendto(wire, self.host.address)
        self.assertIsNone(self.host.poll())
        self.connect()
        self.guest._sock.sendto(wire, self.host.address)
        self.assertIsNone(self.host.poll())

    def test_restart_with_new_guest_port(self):
        self.connect()
        self.guest.close()
        self.guest = self.endpoint(self.host.address)
        self.clock.return_value += TIMEOUT + 1
        self.connect()

    def test_restart_with_same_host_port(self):
        self.connect()
        address = self.host.address
        self.host.close()
        self.host = self.endpoint(bind=address)
        self.guest.send(b"old state")
        self.assertIsNone(self.host.poll())
        self.clock.return_value += TIMEOUT + 1
        self.connect()


if __name__ == "__main__":
    unittest.main()
