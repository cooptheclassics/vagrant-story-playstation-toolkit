import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import disc


class DiscTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cue = Path(folder.name) / "sample.cue"
        self.track = self.cue.with_suffix(".bin")
        self.track.write_bytes(b"synthetic")
        self.cue.write_text('FILE "sample.bin" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n')

    def test_identity(self):
        with patch.object(disc, "DISC_SHA256", hashlib.sha256(b"synthetic").hexdigest()):
            disc.inspect(self.cue)
            self.track.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                disc.inspect(self.cue)

    def test_invalid_layout(self):
        for text in (self.cue.read_text().replace("sample", "../sample"),
                     self.cue.read_text() + "TRACK 02 AUDIO"):
            self.cue.write_text(text)
            with self.assertRaises(ValueError):
                disc.inspect(self.cue)
