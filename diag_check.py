"""Diagnostic script: validate dependencies, imports and cog loading.

Run locally or inside the container:
    python diag_check.py
"""
import asyncio
import importlib.metadata
import os
import sys


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "MISSING"


async def main() -> int:
    print("Python:", sys.version)
    failed = False

    try:
        import discord
        print("discord.py:", discord.__version__)
    except Exception as e:
        print(f"ERROR: discord import failed: {e}")
        return 1

    print("aiosqlite:", _package_version("aiosqlite"))
    print("yt-dlp:", _package_version("yt-dlp"))
    print("yt-dlp-ejs:", _package_version("yt-dlp-ejs"))
    print("ytmusicapi:", _package_version("ytmusicapi"))

    try:
        import config
        print("YTDL JS runtime:", config.YTDL_JS_RUNTIME)
        print("YTDL JS runtime available:", config.ytdl_js_runtime_available())
        print("YTDL YouTube player clients:", config.YTDL_YOUTUBE_PLAYER_CLIENTS)
        if not config.ytdl_js_runtime_available():
            print(
                "WARNING: JS runtime not found. Install Node.js 22+ or Deno 2.3+, "
                "or set YTDL_JS_RUNTIME_PATH. YouTube may return fewer formats."
            )
    except Exception as e:
        print(f"ERROR: config import failed: {type(e).__name__}: {e}")
        return 1

    print("Cogs directory contents:")
    cogs_dir = './cogs'
    if os.path.isdir(cogs_dir):
        for filename in sorted(os.listdir(cogs_dir)):
            print("  ", filename)
    else:
        print("  MISSING ./cogs dir!")
        return 1

    try:
        from utils import db, i18n, local_library, music_player, ytdl_source  # noqa: F401
        print("utils imports: OK")
    except Exception as e:
        print(f"ERROR: utils imports failed: {type(e).__name__}: {e}")
        return 1

    from utils.i18n import desc_localizations
    sample = desc_localizations('play')
    print("desc_localizations('play'):", sample)
    if 'discord.' in str(sample):
        print("ERROR: invalid locale keys found!")
        failed = True
    else:
        print("Locale keys: OK")

    # Actually load every cog into a disconnected bot. This catches decorator,
    # import and command-registration errors that a text scan would miss.
    from discord.ext import commands

    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    try:
        modules = []
        for filename in sorted(os.listdir(cogs_dir)):
            if filename.endswith('.py') and not filename.startswith('_'):
                modules.append(f'cogs.{filename[:-3]}')
        for module in modules:
            try:
                await bot.load_extension(module)
                print(f"LOAD OK: {module}")
            except Exception as e:
                failed = True
                print(f"LOAD ERROR: {module}: {type(e).__name__}: {e}")
                import traceback
                traceback.print_exc()

        command_names = sorted(command.name for command in bot.tree.get_commands())
        print(f"Commands registered ({len(command_names)}): {', '.join(command_names)}")
    finally:
        await bot.close()

    print("RESULT:", "FAILED" if failed else "OK")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
