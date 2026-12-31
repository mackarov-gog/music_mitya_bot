import os
import sqlite3
import tempfile
import unittest

from utils import db


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "bot.db")
        await db.init_db(self.db_path)

    async def asyncTearDown(self):
        if db._db is not None:
            await db._db.close()
            db._db = None
        self.tmp_dir.cleanup()

    async def test_playlist_crud_and_reorder(self):
        self.assertTrue(await db.create_playlist(10, "Chill", "user"))
        self.assertFalse(await db.create_playlist(10, "Chill", "user"))

        for title, source in (
            ("One", "YouTube"),
            ("Two", "Local"),
            ("Three", "Radio"),
        ):
            self.assertTrue(await db.add_track(
                10, "Chill", title=title, source_type=source,
                url="https://example.test/1" if source != "Local" else None,
                file_name="Sub/two.mp3" if source == "Local" else None,
                added_by="user",
            ))

        tracks = await db.get_playlist_tracks(10, "Chill")
        self.assertEqual([t["title"] for t in tracks], ["One", "Two", "Three"])
        self.assertEqual(tracks[1]["file_name"], "Sub/two.mp3")

        self.assertTrue(await db.move_track(10, "Chill", 1, 3))
        tracks = await db.get_playlist_tracks(10, "Chill")
        self.assertEqual([t["title"] for t in tracks], ["Two", "Three", "One"])
        self.assertEqual([t["position"] for t in tracks], [1, 2, 3])

        self.assertTrue(await db.remove_track(10, "Chill", 2))
        tracks = await db.get_playlist_tracks(10, "Chill")
        self.assertEqual([t["title"] for t in tracks], ["Two", "One"])
        self.assertEqual([t["position"] for t in tracks], [1, 2])
        self.assertFalse(await db.remove_track(10, "Chill", 99))

    async def test_settings_roundtrip_and_defaults(self):
        self.assertEqual(await db.get_setting(10, "volume", 100), 100)
        await db.set_setting(10, "volume", 125)
        await db.set_setting(10, "chain_play", True)
        await db.set_setting(10, "repeat_mode", "all")
        await db.set_setting(10, "language", "en")
        self.assertEqual(await db.get_setting(10, "volume", 100), 125)
        self.assertEqual(await db.get_setting(10, "chain_play", 0), 1)
        self.assertEqual(await db.get_setting(10, "repeat_mode", "off"), "all")
        self.assertEqual(await db.get_setting(10, "language", "ru"), "en")

    async def test_add_track_to_missing_playlist_returns_false(self):
        self.assertFalse(await db.add_track(
            10, "Nope", title="x", source_type="YouTube", added_by="user"
        ))


class LegacyDatabaseMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "legacy.db")
        con = sqlite3.connect(self.db_path)
        con.executescript("""
            CREATE TABLE playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                created_by TEXT NOT NULL,
                UNIQUE(guild_id, name)
            );
            CREATE TABLE playlist_tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                url TEXT,
                source_type TEXT NOT NULL,
                added_by TEXT NOT NULL,
                position INTEGER NOT NULL,
                added_at TEXT NOT NULL
            );
            CREATE TABLE guild_settings (
                guild_id INTEGER PRIMARY KEY
            );
            INSERT INTO playlists (guild_id, name, created_at, created_by)
                VALUES (1, 'Old', 'now', 'user');
            INSERT INTO playlist_tracks
                (playlist_id, title, url, source_type, added_by, position, added_at)
                VALUES (1, 'Old local', NULL, 'Local', 'user', 1, 'now');
            INSERT INTO guild_settings (guild_id) VALUES (1);
        """)
        con.commit()
        con.close()
        await db.init_db(self.db_path)

    async def asyncTearDown(self):
        if db._db is not None:
            await db._db.close()
            db._db = None
        self.tmp_dir.cleanup()

    async def test_missing_columns_are_added_and_old_rows_survive(self):
        self.assertEqual(await db.get_setting(1, "volume", 100), 100)
        await db.set_setting(1, "chain_play", True)
        await db.set_setting(1, "language", "en")
        self.assertEqual(await db.get_setting(1, "chain_play", 0), 1)
        self.assertEqual(await db.get_setting(1, "language", "ru"), "en")

        tracks = await db.get_playlist_tracks(1, "Old")
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Old local")
        self.assertIsNone(tracks[0]["file_name"])
        self.assertEqual(tracks[0]["duration_sec"], 0)


if __name__ == "__main__":
    unittest.main()
