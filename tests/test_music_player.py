import asyncio
import os
import shlex
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import config
from utils import music_player as mp
from cogs import help_menu as help_menu_module
from cogs.help_menu import HelpMenuCog


class FakeSource:
    def __init__(self, name):
        self.name = name
        self.cleaned = False

    def cleanup(self):
        self.cleaned = True


class FakeVoiceClient:
    def __init__(self):
        self.connected = True
        self.playing = False
        self.paused = False
        self.source = None
        self.after = None
        self.stop_calls = 0
        self.play_error = None
        self.channel = None

    def is_connected(self):
        return self.connected

    def is_playing(self):
        return self.playing

    def is_paused(self):
        return self.paused

    def play(self, source, after=None):
        if self.play_error is not None:
            raise self.play_error
        if self.playing or self.paused:
            raise RuntimeError("already playing")
        self.playing = True
        self.source = source
        self.after = after

    def stop(self):
        self.stop_calls += 1
        self.playing = False
        self.paused = False
        self.source = None
        self.after = None

    def pause(self):
        self.paused = True
        self.playing = False

    def resume(self):
        self.paused = False
        self.playing = True

    async def move_to(self, channel):
        return None

    async def disconnect(self, force=False):
        self.connected = False


class FakeGuild:
    def __init__(self, voice_client):
        self.id = 1
        self.name = "Test Guild"
        self.voice_client = voice_client


class FakeBot:
    def __init__(self, loop):
        self.loop = loop


class FakeResponse:
    def __init__(self):
        self.deferred = False
        self.messages = []

    def is_done(self):
        return self.deferred

    async def defer(self, **kwargs):
        self.deferred = True

    async def send_message(self, *args, **kwargs):
        self.messages.append((args, kwargs))


class FakeFollowup:
    def __init__(self):
        self.sent = []

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return FakeMessage()


class FakeMessage:
    def __init__(self):
        self.deleted = False
        self.edits = []

    async def delete(self):
        self.deleted = True

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


class FakeInteraction:
    def __init__(self, guild):
        self.guild = guild
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.user = SimpleNamespace(
            voice=SimpleNamespace(channel="voice-channel")
        )
        self.channel = "text-channel"


class MusicPlayerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        mp.queues.clear()
        mp.playback_timers.clear()
        mp.radio_pause_states.clear()
        mp.last_player_messages.clear()
        mp.last_played_items.clear()
        mp.last_played_titles.clear()
        mp.repeat_states.clear()
        mp.volume_states.clear()
        mp.autoplay_history.clear()
        mp.local_autoplay_history.clear()
        mp.playback_epoch.clear()
        mp._chain_play_cache.clear()

        self.loop = asyncio.get_running_loop()
        self.bot = FakeBot(self.loop)
        self.vc = FakeVoiceClient()
        self.guild = FakeGuild(self.vc)
        self.gid = self.guild.id
        mp.volume_states[self.gid] = 100
        mp._chain_play_cache[self.gid] = False
        mp.repeat_states[self.gid] = "off"

    async def asyncTearDown(self):
        mp.queues.clear()
        mp.radio_pause_states.clear()
        mp.last_played_items.clear()
        mp.last_played_titles.clear()
        mp.last_player_messages.clear()
        mp.repeat_states.clear()
        mp.volume_states.clear()
        mp.autoplay_history.clear()
        mp.local_autoplay_history.clear()
        mp.playback_epoch.clear()
        mp._chain_play_cache.clear()

    async def test_play_next_skips_broken_item_and_builds_lazily(self):
        broken = {
            "source": None, "type": "Local", "title": "Broken",
            "file_name": "missing.mp3", "channel": None,
        }
        good = {
            "source": None, "type": "YouTube", "title": "Good",
            "url": "https://www.youtube.com/watch?v=good", "channel": None,
        }
        mp.queues[self.gid] = [broken, good]
        built = []

        async def fake_build(item, guild_id, seek_to=0):
            built.append(item["title"])
            if item is broken:
                raise FileNotFoundError("missing.mp3")
            item["source"] = FakeSource("Good")
            return item["source"]

        with patch.object(mp, "build_source", side_effect=fake_build):
            await mp.play_next(self.bot, self.guild)

        self.assertEqual(built, ["Broken", "Good"])
        self.assertEqual(mp.queues[self.gid], [])
        self.assertIsInstance(self.vc.source, FakeSource)
        self.assertEqual(self.vc.source.name, "Good")
        self.assertEqual(mp.last_played_items[self.gid], [good])
        self.assertNotIn(broken, mp.last_played_items[self.gid])

    async def test_play_next_without_voice_keeps_queue_intact(self):
        item = {"source": None, "type": "YouTube", "title": "Keep",
                "url": "https://www.youtube.com/watch?v=keep", "channel": None}
        mp.queues[self.gid] = [item]
        self.guild.voice_client = None

        await mp.play_next(self.bot, self.guild)

        self.assertEqual(mp.queues[self.gid], [item])
        self.assertNotIn(self.gid, mp.last_played_items)

    async def test_repeat_all_queues_a_lazy_copy(self):
        source = FakeSource("A")
        item = {
            "source": source, "type": "YouTube", "title": "A",
            "url": "https://www.youtube.com/watch?v=a", "channel": None,
        }
        mp.queues[self.gid] = [item]
        mp.repeat_states[self.gid] = "all"

        await mp.play_next(self.bot, self.guild)

        self.assertEqual(len(mp.queues[self.gid]), 1)
        replay = mp.queues[self.gid][0]
        self.assertIsNot(replay, item)
        self.assertIsNone(replay["source"])
        self.assertEqual(replay["title"], "A")
        self.assertIs(self.vc.source, source)

    async def test_seek_replays_current_item_through_play_next(self):
        current = {
            "source": FakeSource("Current"), "type": "YouTube",
            "title": "Current", "url": "https://example.test/current",
            "duration_sec": 100, "channel": None,
        }
        upcoming = {
            "source": None, "type": "YouTube", "title": "Next",
            "url": "https://example.test/next", "channel": None,
        }
        mp.queues[self.gid] = [upcoming]
        mp.last_played_items[self.gid] = [current]
        self.vc.playing = True
        self.vc.source = current["source"]
        seeks = []

        async def fake_build(item, guild_id, seek_to=0):
            seeks.append(seek_to)
            item["source"] = FakeSource(item["title"])
            return item["source"]

        ok = await mp.seek_playback(self.bot, self.guild, 30)
        self.assertTrue(ok)
        self.assertEqual(self.vc.stop_calls, 1)
        self.assertEqual(mp.last_played_items[self.gid], [])
        self.assertEqual(mp.queues[self.gid][0]["_seek_to"], 30)
        self.assertEqual(mp.queues[self.gid][1]["title"], "Next")

        with patch.object(mp, "build_source", side_effect=fake_build):
            await mp.play_next(self.bot, self.guild)

        self.assertEqual(seeks, [30])
        self.assertEqual(self.vc.source.name, "Current")
        self.assertEqual(self.vc.source is current["source"], False)
        self.assertNotIn("_seek_to", mp.last_played_items[self.gid][-1])

    async def test_seek_in_repeat_one_replaces_queue_head(self):
        current = {
            "source": FakeSource("Current"), "type": "YouTube",
            "title": "Current", "url": "https://example.test/current",
            "duration_sec": 100, "channel": None,
        }
        mp.queues[self.gid] = [current]
        mp.last_played_items[self.gid] = [current]
        mp.repeat_states[self.gid] = "one"
        self.vc.playing = True
        self.vc.source = current["source"]

        self.assertTrue(await mp.seek_playback(self.bot, self.guild, 10))
        self.assertEqual(len(mp.queues[self.gid]), 1)
        self.assertIsNot(mp.queues[self.gid][0], current)
        self.assertEqual(mp.queues[self.gid][0]["_seek_to"], 10)

    async def test_skip_from_paused_radio_counts_current_station(self):
        radio = {
            "source": None, "type": "Radio", "title": "Radio",
            "url": "https://example.test/stream", "channel": None,
        }
        next_one = {
            "source": None, "type": "YouTube", "title": "Next",
            "url": "https://example.test/next", "channel": None,
        }
        after = {
            "source": None, "type": "YouTube", "title": "After",
            "url": "https://example.test/after", "channel": None,
        }
        mp.queues[self.gid] = [radio, next_one, after]
        mp.last_played_items[self.gid] = [radio]
        mp.radio_pause_states[self.gid] = True

        async def fake_build(item, guild_id, seek_to=0):
            item["source"] = FakeSource(item["title"])
            return item["source"]

        with patch.object(mp, "build_source", side_effect=fake_build):
            skipped = await mp.skip_tracks(self.bot, self.guild, 1)

        self.assertEqual(skipped, 1)
        self.assertFalse(mp.radio_pause_states[self.gid])
        self.assertEqual([i["title"] for i in mp.queues[self.gid]], ["After"])
        self.assertEqual(self.vc.source.name, "Next")
        self.assertEqual(mp.last_played_items[self.gid][-1]["title"], "Next")

    async def test_skip_while_playing_removes_current_and_following(self):
        current = {"type": "YouTube", "title": "Current", "channel": None}
        queue_items = [
            {"type": "YouTube", "title": name, "channel": None}
            for name in ("One", "Two", "Three")
        ]
        mp.queues[self.gid] = list(queue_items)
        mp.last_played_items[self.gid] = [current]
        self.vc.playing = True
        self.vc.source = FakeSource("Current")

        skipped = await mp.skip_tracks(self.bot, self.guild, 2)

        self.assertEqual(skipped, 2)
        self.assertEqual(self.vc.stop_calls, 1)
        self.assertEqual([i["title"] for i in mp.queues[self.gid]], ["Two", "Three"])

    async def test_enqueue_resumes_ahead_of_paused_radio(self):
        radio = {
            "source": None, "type": "Radio", "title": "Radio",
            "url": "https://example.test/stream", "channel": None,
        }
        song = {
            "source": None, "type": "YouTube", "title": "Song",
            "url": "https://example.test/song", "channel": None,
        }
        mp.queues[self.gid] = [radio]
        mp.radio_pause_states[self.gid] = True

        async def fake_build(item, guild_id, seek_to=0):
            item["source"] = FakeSource(item["title"])
            return item["source"]

        with patch.object(mp, "build_source", side_effect=fake_build):
            result = await mp.enqueue_items(self.bot, self.guild, [song])

        self.assertEqual(result, "started")
        self.assertFalse(mp.radio_pause_states[self.gid])
        self.assertEqual(self.vc.source.name, "Song")
        self.assertEqual([i["title"] for i in mp.queues[self.gid]], ["Radio"])

    async def test_local_chain_play_picks_another_library_track(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        for name in ("one.mp3", "two.opus", "three.flac"):
            with open(os.path.join(tmp_dir.name, name), "wb") as fh:
                fh.write(b"x")

        last_item = {"type": "Local", "title": "one.mp3", "file_name": "one.mp3"}
        with patch.object(config, "MUSIC_FOLDER", tmp_dir.name):
            item = await mp.get_autoplay_track(self.bot, self.gid, last_item)

        self.assertIsNotNone(item)
        self.assertEqual(item["type"], "Local")
        self.assertIn(item["file_name"], {"two.opus", "three.flac"})
        self.assertIn(item["file_name"], mp.local_autoplay_history[self.gid])
        self.assertNotIn(item["file_name"], mp.autoplay_history.get(self.gid, set()))

    async def test_chain_play_enabled_starts_random_local_track_when_queue_ends(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        for name in ("one.mp3", "two.opus", "three.flac"):
            with open(os.path.join(tmp_dir.name, name), "wb") as fh:
                fh.write(b"x")

        last_item = {
            "source": FakeSource("one.mp3"), "type": "Local",
            "title": "one.mp3", "file_name": "one.mp3", "channel": None,
        }
        mp.queues[self.gid] = []
        mp.last_played_items[self.gid] = [last_item]
        mp._chain_play_cache[self.gid] = True

        async def fake_build(item, guild_id, seek_to=0):
            item["source"] = FakeSource(item["title"])
            return item["source"]

        with patch.object(config, "MUSIC_FOLDER", tmp_dir.name), \
                patch.object(mp, "build_source", side_effect=fake_build):
            await mp.play_next(self.bot, self.guild)

        self.assertIsNotNone(self.vc.source)
        self.assertIn(
            self.vc.source.name,
            {"two.opus", "three.flac"},
        )
        self.assertEqual(mp.last_played_items[self.gid][-1]["type"], "Local")
        self.assertIn(
            mp.last_played_items[self.gid][-1]["file_name"],
            mp.local_autoplay_history[self.gid],
        )

    async def test_local_autoplay_resets_cycle_after_all_tracks_played(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        for name in ("one.mp3", "two.opus"):
            with open(os.path.join(tmp_dir.name, name), "wb") as fh:
                fh.write(b"x")

        mp.local_autoplay_history[self.gid] = {"one.mp3", "two.opus"}
        last_item = {"type": "Local", "title": "one.mp3", "file_name": "one.mp3"}
        with patch.object(config, "MUSIC_FOLDER", tmp_dir.name):
            item = await mp.get_autoplay_track(self.bot, self.gid, last_item)

        self.assertIsNotNone(item)
        self.assertEqual(item["file_name"], "two.opus")
        self.assertNotIn("one.mp3", mp.local_autoplay_history[self.gid])

    async def test_idle_chain_button_starts_local_autoplay(self):
        local_item = {
            "source": None, "type": "Local", "title": "one.mp3",
            "file_name": "one.mp3", "channel": None,
        }
        mp._chain_play_cache[self.gid] = False
        mp.last_played_items[self.gid] = [local_item]
        mp.queues[self.gid] = []

        autoplay_item = {
            "source": None, "type": "Local", "title": "two.mp3",
            "file_name": "two.mp3", "channel": None,
        }
        called = []

        async def fake_set_setting(guild_id, key, value):
            return None

        async def fake_autoplay(bot, guild_id, last_item):
            called.append(("autoplay", last_item["file_name"]))
            return dict(autoplay_item)

        async def fake_play_next(bot, guild):
            called.append(("play_next", None))

        interaction = FakeInteraction(self.guild)
        view = mp.IdlePlayerView(self.bot, self.gid)
        chain_button = next(
            child for child in view.children
            if getattr(child, "label", None) == "Цепочка"
        )

        with patch.object(mp, "set_setting", side_effect=fake_set_setting), \
                patch.object(mp, "get_autoplay_track", side_effect=fake_autoplay), \
                patch.object(mp, "play_next", side_effect=fake_play_next):
            await chain_button.callback(interaction)

        self.assertTrue(mp._chain_play_cache[self.gid])
        self.assertEqual([item["file_name"] for item in mp.queues[self.gid]], ["two.mp3"])
        self.assertEqual(called, [("autoplay", "one.mp3"), ("play_next", None)])
        sent_text = interaction.followup.sent[-1][0][0]
        self.assertIn("случайный трек", sent_text)

    async def test_show_menu_replaces_existing_panel_and_completes_interaction(self):
        current = {
            "source": FakeSource("Track"), "type": "YouTube",
            "title": "Track", "url": "https://example.test/track",
            "duration_sec": 120, "channel": None,
        }
        mp.last_played_items[self.gid] = [current]
        old_panel = FakeMessage()
        mp.last_player_messages[self.gid] = old_panel
        self.vc.playing = True
        interaction = FakeInteraction(self.guild)

        await mp.show_menu(interaction, self.bot)

        self.assertTrue(interaction.response.deferred)
        self.assertTrue(old_panel.deleted)
        self.assertEqual(len(interaction.followup.sent), 1)
        self.assertIsNot(mp.last_player_messages[self.gid], old_panel)
        self.assertIsInstance(mp.last_player_messages[self.gid], FakeMessage)

    async def test_start_command_resumes_paused_playback(self):
        self.vc.channel = "voice-channel"
        self.vc.paused = True
        self.vc.playing = False
        mp.volume_states[self.gid] = 100
        cog = HelpMenuCog(self.bot)
        interaction = FakeInteraction(self.guild)

        await HelpMenuCog.start.callback(cog, interaction)

        self.assertTrue(interaction.response.deferred)
        self.assertTrue(self.vc.playing)
        self.assertFalse(self.vc.paused)
        sent_text = interaction.followup.sent[-1][0][0]
        self.assertIn("Продолжаю", sent_text)

    async def test_start_command_starts_non_empty_queue(self):
        self.vc.channel = "voice-channel"
        item = {
            "source": FakeSource("Track"), "type": "YouTube",
            "title": "Track", "url": "https://example.test/track",
            "channel": None,
        }
        mp.queues[self.gid] = [item]
        cog = HelpMenuCog(self.bot)
        interaction = FakeInteraction(self.guild)
        called = []

        async def fake_play_next(bot, guild):
            called.append((bot, guild))
            self.vc.playing = True

        with patch.object(help_menu_module, "play_next", side_effect=fake_play_next):
            await HelpMenuCog.start.callback(cog, interaction)

        self.assertEqual(called, [(self.bot, self.guild)])
        self.assertTrue(self.vc.playing)
        sent_text = interaction.followup.sent[-1][0][0]
        self.assertIn("Запускаю очередь", sent_text)

    async def test_stream_ffmpeg_options_pass_required_headers_only(self):
        info = {
            "http_headers": {
                "User-Agent": "Mozilla/5.0 Test",
                "Referer": "https://www.youtube.com/",
                "Origin": "https://www.youtube.com",
                "Accept-Encoding": "gzip, br",
                "X-Unneeded": "ignored",
            }
        }

        options = mp._stream_ffmpeg_options(info, seek_to=15)
        parts = shlex.split(options["before_options"])

        self.assertEqual(parts[:2], ["-ss", "15"])
        self.assertIn("-user_agent", parts)
        self.assertEqual(parts[parts.index("-user_agent") + 1], "Mozilla/5.0 Test")
        headers = parts[parts.index("-headers") + 1]
        self.assertIn("Referer: https://www.youtube.com/\r\n", headers)
        self.assertIn("Origin: https://www.youtube.com\r\n", headers)
        self.assertNotIn("Accept-Encoding", headers)
        self.assertNotIn("X-Unneeded", headers)
        self.assertIn("-nostdin", parts)

    async def test_play_next_returns_item_to_queue_if_voice_drops_during_build(self):
        item = {
            "source": None, "type": "Local", "title": "Song",
            "file_name": "song.mp3", "channel": None,
        }
        upcoming = {
            "source": None, "type": "Local", "title": "Next",
            "file_name": "next.mp3", "channel": None,
        }
        mp.queues[self.gid] = [item, upcoming]

        async def fake_build(queue_item, guild_id, seek_to=0):
            # Simulate the voice server dropping while yt-dlp/ffprobe runs.
            self.vc.connected = False
            queue_item["source"] = FakeSource("Song")
            return queue_item["source"]

        with patch.object(mp, "build_source", side_effect=fake_build):
            await mp.play_next(self.bot, self.guild)

        self.assertEqual(mp.queues[self.gid], [item, upcoming])
        self.assertIsNone(self.vc.source)
        self.assertNotIn(self.gid, mp.last_played_items)

    async def test_play_next_returns_item_if_play_reports_voice_disconnected(self):
        item = {
            "source": FakeSource("Song"), "type": "YouTube", "title": "Song",
            "url": "https://example.test/song", "channel": None,
        }
        upcoming = {
            "source": FakeSource("Next"), "type": "YouTube", "title": "Next",
            "url": "https://example.test/next", "channel": None,
        }
        mp.queues[self.gid] = [item, upcoming]
        self.vc.play_error = RuntimeError("Not connected to voice.")

        await mp.play_next(self.bot, self.guild)

        self.assertEqual(mp.queues[self.gid], [item, upcoming])
        self.assertTrue(item["source"].cleaned)
        self.assertFalse(upcoming["source"].cleaned)

    async def test_inflight_item_is_not_resurrected_after_stop_or_leave(self):
        item = {
            "source": None, "type": "Local", "title": "Song",
            "file_name": "song.mp3", "channel": None,
        }
        mp.queues[self.gid] = [item]

        async def fake_build(queue_item, guild_id, seek_to=0):
            # Simulate /stop or on_voice_state_update while extraction is in flight.
            mp.queues[self.gid].clear()
            mp.invalidate_playback(self.gid)
            self.vc.connected = False
            queue_item["source"] = FakeSource("Song")
            return queue_item["source"]

        with patch.object(mp, "build_source", side_effect=fake_build):
            await mp.play_next(self.bot, self.guild)

        self.assertEqual(mp.queues[self.gid], [])
        self.assertIsNone(self.vc.source)


if __name__ == "__main__":
    unittest.main()
