import unittest
from unittest.mock import patch

import yt_dlp

from utils import ytdl_source


class FakeYoutubeDL:
    instances = []

    def __init__(self, options):
        self.options = options
        self.extract_calls = []
        FakeYoutubeDL.instances.append(self)

    def extract_info(self, url, download=False):
        self.extract_calls.append((url, download))
        return {
            "entries": [
                {
                    "title": "First",
                    "webpage_url": "https://www.youtube.com/watch?v=first",
                },
                None,
            ]
        }


class YtDlpConfigurationTests(unittest.TestCase):
    def setUp(self):
        FakeYoutubeDL.instances.clear()

    def test_outdated_player_client_is_not_hardcoded(self):
        options = ytdl_source.build_ytdl_options()
        clients = options.get("extractor_args", {}).get("youtube", {}).get("player_client", [])
        self.assertNotIn("android", clients)
        self.assertNotIn("web", clients)
        self.assertIn("default", clients)
        self.assertIn("-visionos", clients)
        self.assertIn("js_runtimes", options)

    def test_each_extraction_uses_a_fresh_instance(self):
        import asyncio
        from unittest.mock import patch as mock_patch

        with mock_patch.object(ytdl_source.yt_dlp, "YoutubeDL", FakeYoutubeDL):
            first = asyncio.run(ytdl_source.YTDLSource.search("one"))
            second = asyncio.run(ytdl_source.YTDLSource.search("two"))

        self.assertEqual(len(FakeYoutubeDL.instances), 2)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0]["webpage_url"], "https://www.youtube.com/watch?v=first")
        self.assertTrue(
            FakeYoutubeDL.instances[0].extract_calls[0][0].startswith("ytsearch15:one")
        )
        self.assertTrue(
            FakeYoutubeDL.instances[1].extract_calls[0][0].startswith("ytsearch15:two")
        )

    def test_download_error_returns_none_instead_of_raising(self):
        import asyncio

        class FailingDL(FakeYoutubeDL):
            def extract_info(self, url, download=False):
                raise yt_dlp.utils.DownloadError("HTTP Error 403: Forbidden")

        with patch.object(ytdl_source.yt_dlp, "YoutubeDL", FailingDL):
            result = asyncio.run(
                ytdl_source.YTDLSource.extract_info(
                    "https://www.youtube.com/watch?v=test"
                )
            )
        self.assertIsNone(result)


class PlaylistExtractionTests(unittest.IsolatedAsyncioTestCase):
    class PlaylistDL(FakeYoutubeDL):
        def extract_info(self, url, download=False):
            self.extract_calls.append((url, download))
            return {
                "entries": (
                    entry for entry in [
                        {
                            "title": "Full",
                            "webpage_url": "https://www.youtube.com/watch?v=full",
                            "duration": 125,
                        },
                        {
                            "_type": "url",
                            "title": "Flat",
                            "id": "flatid",
                            "ie_key": "Youtube",
                            "url": "flatid",
                        },
                    ]
                )
            }

    async def test_extract_playlist_is_flat_and_limited(self):
        FakeYoutubeDL.instances.clear()
        with patch.object(ytdl_source.yt_dlp, "YoutubeDL", self.PlaylistDL):
            entries = await ytdl_source.YTDLSource.extract_playlist(
                "https://www.youtube.com/playlist?list=PL123", limit=5
            )

        self.assertEqual(len(FakeYoutubeDL.instances), 1)
        options = FakeYoutubeDL.instances[0].options
        self.assertEqual(options["extract_flat"], "in_playlist")
        self.assertFalse(options["noplaylist"])
        self.assertEqual(options["playlistend"], 5)
        self.assertEqual(
            [entry["title"] for entry in entries], ["Full", "Flat"]
        )
        self.assertEqual(
            entries[1]["webpage_url"],
            "https://www.youtube.com/watch?v=flatid",
        )

    def test_playlist_url_detection(self):
        self.assertTrue(ytdl_source.is_playlist_url(
            "https://www.youtube.com/playlist?list=PL123"
        ))
        self.assertTrue(ytdl_source.is_playlist_url(
            "https://www.youtube.com/watch?v=abc&list=PL123"
        ))
        self.assertTrue(ytdl_source.is_playlist_url(
            "https://soundcloud.com/artist/sets/album"
        ))
        self.assertFalse(ytdl_source.is_playlist_url(
            "https://www.youtube.com/watch?v=abc"
        ))
        self.assertFalse(ytdl_source.is_playlist_url(
            "https://soundcloud.com/artist/single-track"
        ))

    def test_video_id_extraction_variants(self):
        for url in (
            "https://www.youtube.com/watch?v=abcDEF12345",
            "https://youtu.be/abcDEF12345",
            "https://www.youtube.com/shorts/abcDEF12345",
            "https://www.youtube.com/embed/abcDEF12345",
            "https://music.youtube.com/watch?v=abcDEF12345",
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    ytdl_source._extract_video_id(url), "abcDEF12345"
                )


if __name__ == "__main__":
    unittest.main()
