import unittest
import re
from unittest.mock import MagicMock

import discord
from discord.ext import commands

from cogs.local_audio import LocalLibraryView
from cogs.playlists import PlaylistPickerView, PlaylistSelectView, TrackListPaginationView
from cogs.youtube import TrackSelectView
from utils.i18n import T


class SelectValueTests(unittest.TestCase):
    def setUp(self):
        self.user = MagicMock()

    def test_playlist_select_values_are_indexes_not_truncated_names(self):
        playlists = [
            {"name": "A" * 120},
            {"name": "B" * 90},
        ]
        view = PlaylistSelectView(playlists, self.user, {"type": "YouTube"})
        select = next(child for child in view.children if hasattr(child, "options"))
        self.assertEqual([option.value for option in select.options], ["0", "1"])
        self.assertIs(view.playlists, playlists)

    def test_playlist_picker_values_are_indexes(self):
        playlists = [{"name": "A" * 120}, {"name": "B" * 90}]
        cog = MagicMock()
        view = PlaylistPickerView(cog, self.user, "list", playlists)
        select = next(child for child in view.children if hasattr(child, "options"))
        self.assertEqual([option.value for option in select.options], ["0", "1"])

    def test_local_library_pagination_values_use_offsets(self):
        files = [f"folder/track_{index:02d}.mp3" for index in range(30)]
        view = LocalLibraryView(self.user, files)
        select = next(child for child in view.children if hasattr(child, "options"))
        self.assertEqual(len(select.options), 25)
        self.assertEqual([option.value for option in select.options[:3]], ["0", "1", "2"])
        self.assertEqual(view.pages, 2)

        view.page = 1
        view._rebuild()
        select = next(child for child in view.children if hasattr(child, "options"))
        self.assertEqual(len(select.options), 5)
        self.assertEqual(view._page_files()[0], files[25])

    def test_track_search_values_are_indexes(self):
        tracks = [
            {"title": "T" * 120, "duration": 60},
            {"title": "Second", "duration": 70},
        ]
        view = TrackSelectView(tracks, self.user)
        self.assertEqual([option.value for option in view.select.options], ["0", "1"])

    def test_playlist_track_selector_uses_global_positions_and_pages(self):
        items = [
            {
                "position": index,
                "title": f"Track {index}",
                "duration_sec": 60,
                "source_type": "Local",
            }
            for index in range(1, 13)
        ]
        view = TrackListPaginationView(MagicMock(), self.user, "Mix", items)
        self.assertEqual(
            [option.value for option in view.track_select.options],
            [str(index) for index in range(1, 11)],
        )
        view.page = 1
        view._build_select()
        self.assertEqual(
            [option.value for option in view.track_select.options],
            ["11", "12"],
        )


class HelpTextTests(unittest.TestCase):
    def test_help_mentions_only_real_playlist_commands(self):
        expected = {
            "playlist_create", "playlist_add", "playlist_addurl",
            "playlist_addlocal", "playlist_list", "playlist_show",
            "playlist_play", "playlist_remove", "playlist_move",
            "playlist_delete",
        }
        for lang in ("ru", "en"):
            with self.subTest(lang=lang):
                names = set(re.findall(r"`/([a-z_]+)", T[lang]["playlist_cmds"]))
                self.assertEqual(names, expected)


class CommandRegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        await self.bot.load_extension("cogs.local_audio")
        await self.bot.load_extension("cogs.playlists")
        await self.bot.load_extension("cogs.help_menu")

    async def asyncTearDown(self):
        await self.bot.close()

    async def test_playlocal_has_no_arguments(self):
        command = self.bot.tree.get_command("playlocal")
        self.assertIsNotNone(command)
        self.assertEqual(command.parameters, [])
        payload = command.to_dict(self.bot.tree)
        self.assertEqual(payload.get("options", []), [])

    async def test_playlist_commands_have_name_autocomplete(self):
        for command_name in (
            "playlist_add", "playlist_addurl", "playlist_addlocal",
            "playlist_show", "playlist_play", "playlist_remove",
            "playlist_move", "playlist_delete",
        ):
            with self.subTest(command=command_name):
                command = self.bot.tree.get_command(command_name)
                name_param = next(p for p in command.parameters if p.name == "name")
                self.assertIsNotNone(name_param.autocomplete)

    async def test_start_and_menu_are_registered_without_arguments(self):
        for command_name in ("start", "menu"):
            with self.subTest(command=command_name):
                command = self.bot.tree.get_command(command_name)
                self.assertIsNotNone(command)
                self.assertEqual(command.parameters, [])


if __name__ == "__main__":
    unittest.main()
