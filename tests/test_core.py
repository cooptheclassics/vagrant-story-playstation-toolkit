"""No BIOS, disc or native dependencies required."""

import ctypes as C
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from coop.core import Core, _CARD_SIZE, _read_card


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.core = Core.__new__(Core)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = self.core._path = Path(folder.name) / "vagrant-story.mcr"
        self.card = C.create_string_buffer(b"MC", _CARD_SIZE)
        self.core._card = C.addressof(self.card)
        self.core._saved = None

    def test_card_round_trip(self):
        self.core._flush()
        self.assertEqual(_read_card(self.path), self.card.raw)
        self.card[-1] = b"a"
        self.core._flush()
        self.assertEqual(_read_card(self.path), self.card.raw)

    def test_unrecognized_file_protected(self):
        for content in (b"MC", b"?" * _CARD_SIZE):
            self.path.write_bytes(content)
            with self.assertRaises(ValueError):
                self.core._flush()
            self.assertEqual(self.path.read_bytes(), content)

    def test_concurrent_save_preserved(self):
        self.core._flush()
        self.card[-1] = b"a"
        external = self.path.read_bytes()[:-1] + b"b"
        self.path.write_bytes(external)
        with self.assertRaisesRegex(RuntimeError, "changed externally"):
            self.core._flush()
        self.assertEqual(self.path.read_bytes(), external)

    def test_callback_error_deferred_until_native_return(self):
        self.core._fault = None
        self.core._callbacks = []
        self.core._dll = Mock()
        broken = Mock(side_effect=ValueError("frame failed"))
        self.core._bind("audio_sample_batch", broken, C.c_size_t, C.c_void_p, C.c_size_t)
        self.assertEqual(self.core._callbacks[0](None, 1), 0)
        with self.assertRaisesRegex(ValueError, "frame failed"):
            self.core._check()


if __name__ == "__main__":
    unittest.main()
