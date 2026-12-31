"""Local audio library helpers.

Files are addressed by POSIX-style paths relative to ``config.MUSIC_FOLDER``.
This supports nested folders while keeping database values portable between
Windows and Linux (the Docker volume is mounted on Linux).
"""
import asyncio
import os
import subprocess
from pathlib import PurePosixPath

import config

AUDIO_EXTENSIONS = frozenset({
    '.aac', '.ac3', '.aif', '.aiff', '.alac', '.flac', '.m4a', '.mka', '.mkv',
    '.mp3', '.mp4', '.oga', '.ogg', '.opus', '.wav', '.webm', '.wma',
})

_duration_cache: dict[tuple[str, int, int], int] = {}


def is_supported_audio(filename: str) -> bool:
    """Return True for audio containers FFmpeg can play."""
    return os.path.splitext(filename)[1].lower() in AUDIO_EXTENSIONS


def normalize_track_path(track_path: str) -> str:
    """Validate and normalize a library-relative path (never an absolute path)."""
    if not isinstance(track_path, str):
        raise ValueError("Некорректный путь к файлу")
    raw = track_path.strip().replace('\\', '/')
    if not raw or '\x00' in raw:
        raise ValueError("Некорректный путь к файлу")

    pure = PurePosixPath(raw)
    if pure.is_absolute() or not pure.parts or any(part == '..' for part in pure.parts):
        raise ValueError("Недопустимый путь к файлу")
    if ':' in pure.parts[0]:
        raise ValueError("Недопустимый путь к файлу")
    return pure.as_posix()


def resolve_local_path(track_path: str) -> str:
    """Resolve a library-relative path and guard against path traversal."""
    relative = normalize_track_path(track_path)
    root = os.path.realpath(config.MUSIC_FOLDER)
    full_path = os.path.realpath(os.path.join(root, *PurePosixPath(relative).parts))
    try:
        inside = os.path.commonpath([root, full_path]) == root
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("Недопустимый путь к файлу")
    return full_path


def list_local_tracks() -> list[str]:
    """Recursively list supported audio files in MUSIC_FOLDER.

    Returns sorted library-relative paths. Hidden files/folders and unsupported
    extensions are ignored, so the user can keep covers, lyrics, etc. alongside
    music without them polluting the select menu.
    """
    root = config.MUSIC_FOLDER
    if not os.path.isdir(root):
        return []

    tracks: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames if not name.startswith('.')
        )
        for filename in filenames:
            if filename.startswith('.') or not is_supported_audio(filename):
                continue
            full_path = os.path.join(dirpath, filename)
            if not os.path.isfile(full_path):
                continue
            relative = os.path.relpath(full_path, root).replace(os.sep, '/')
            try:
                tracks.append(normalize_track_path(relative))
            except ValueError:
                continue
    return sorted(tracks, key=str.casefold)


def search_local_tracks(query: str | None) -> list[str]:
    """Case-insensitive multi-word substring search over relative paths."""
    tracks = list_local_tracks()
    if not query or not query.strip():
        return tracks

    tokens = query.strip().replace('\\', '/').casefold().split()
    return [
        track for track in tracks
        if all(token in track.casefold() for token in tokens)
    ]


def local_track_title(track_path: str) -> str:
    """Human-friendly title for a local track (basename with extension)."""
    return PurePosixPath(normalize_track_path(track_path)).name


async def probe_duration(track_path: str) -> int:
    """Return track duration in seconds via ffprobe; 0 if unknown/unavailable.

    Results are cached by path + mtime + size. This is only called for the
    selected track (or its playlist copy), not for every file in the library.
    """
    try:
        full_path = resolve_local_path(track_path)
        stat = os.stat(full_path)
    except (OSError, ValueError):
        return 0

    key = (full_path, stat.st_mtime_ns, stat.st_size)
    cached = _duration_cache.get(key)
    if cached is not None:
        return cached

    def _run_ffprobe() -> int:
        try:
            completed = subprocess.run(
                [
                    'ffprobe', '-v', 'error',
                    '-show_entries', 'format=duration',
                    '-of', 'default=noprint_wrappers=1:nokey=1',
                    full_path,
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return 0
        if completed.returncode != 0:
            return 0
        try:
            return max(0, int(round(float(completed.stdout.strip()))))
        except ValueError:
            return 0

    duration = await asyncio.to_thread(_run_ffprobe)
    if duration <= 0:
        return 0

    if len(_duration_cache) > 512:
        _duration_cache.clear()
    _duration_cache[key] = max(0, duration)
    return _duration_cache[key]
