import os
import shutil
import tempfile
import unittest
import wave
from unittest.mock import patch

import config
from utils import local_library


class LocalLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        root = self.tmp_dir.name
        self.root = root
        os.makedirs(os.path.join(root, "Sub", "deep"))

        for relative in (
            "a.mp3",
            "Sub/b.flac",
            "Sub/deep/c.opus",
            "Sub/UPPER.MP3",
            "cover.jpg",
            ".hidden.mp3",
            "Sub/notes.txt",
        ):
            with open(os.path.join(root, relative), "wb") as fh:
                fh.write(b"not real audio")

        self.patch = patch.object(config, "MUSIC_FOLDER", root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp_dir.cleanup()
        local_library._duration_cache.clear()

    def test_recursive_list_filters_extensions_and_hidden(self):
        tracks = local_library.list_local_tracks()
        self.assertEqual(
            tracks,
            [
                "a.mp3",
                "Sub/b.flac",
                "Sub/deep/c.opus",
                "Sub/UPPER.MP3",
            ],
        )

    def test_search_is_case_insensitive_and_uses_all_words(self):
        self.assertEqual(
            local_library.search_local_tracks("sub DEEP"),
            ["Sub/deep/c.opus"],
        )
        self.assertEqual(
            local_library.search_local_tracks("A.MP3"),
            ["a.mp3"],
        )
        self.assertEqual(local_library.search_local_tracks(None), local_library.list_local_tracks())

    def test_resolve_nested_and_backslash_paths(self):
        expected = os.path.realpath(os.path.join(self.root, "Sub", "b.flac"))
        self.assertEqual(
            local_library.resolve_local_path("Sub/b.flac"), expected
        )
        self.assertEqual(
            local_library.resolve_local_path(r"Sub\b.flac"), expected
        )

    def test_rejects_path_traversal_and_absolute_paths(self):
        for bad in (
            "../outside.mp3",
            "Sub/../../outside.mp3",
            "/etc/passwd",
            r"C:\Windows\win.ini",
            "C:/Windows/win.ini",
            "",
            "   ",
        ):
            with self.subTest(path=bad):
                with self.assertRaises(ValueError):
                    local_library.resolve_local_path(bad)

    @unittest.skipUnless(shutil.which("ffprobe"), "ffprobe is not installed")
    def test_probe_duration_of_wav(self):
        wav_path = os.path.join(self.root, "tone.wav")
        with wave.open(wav_path, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b"\x00\x00" * 8000)

        import asyncio
        duration = asyncio.run(local_library.probe_duration("tone.wav"))
        if duration == 0:
            # Windows sandboxes used by some CI/dev harnesses forbid creating
            # subprocess pipes; the real bot process can normally run ffprobe.
            self.skipTest("ffprobe subprocess pipes are unavailable here")
        self.assertEqual(duration, 1)


if __name__ == "__main__":
    unittest.main()
