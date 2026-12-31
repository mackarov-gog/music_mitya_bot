"""yt-dlp integration.

The bot does not pin old YouTube player clients.  The only default client
override is the configurable exclusion of ``visionos`` (recommended upstream
while it produces intermittent 403 errors); all remaining clients are selected
by yt-dlp itself according to the available JS runtime.
"""
import asyncio
import logging
import re
from urllib.parse import parse_qs, urlparse

import discord
import yt_dlp

import config

logger = logging.getLogger(__name__)

# Kept for backwards compatibility with code that imports this name.
ffmpeg_options = config.FFMPEG_STREAM_OPTIONS.copy()


# --------------------------------------------------------------------------- #
# yt-dlp options / lifecycle
# --------------------------------------------------------------------------- #

def build_ytdl_options(**overrides) -> dict:
    """Build isolated YoutubeDL options for one extraction call."""
    options = config.YTDL_FORMAT_OPTIONS.copy()
    options['ignoreerrors'] = True
    options['js_runtimes'] = {
        runtime: dict(runtime_config)
        for runtime, runtime_config in config.YTDL_JS_RUNTIMES.items()
    }
    if config.YOUTUBE_COOKIES_FILE:
        options['cookiefile'] = config.YOUTUBE_COOKIES_FILE
    if config.YTDL_PROXY:
        options['proxy'] = config.YTDL_PROXY
    options.update(overrides)
    return options


def _create_ytdl(**overrides):
    """Create a fresh YoutubeDL instance.

    A shared instance is not safe for the concurrent executor calls used by
    search, queue building and auto-play.
    """
    return yt_dlp.YoutubeDL(build_ytdl_options(**overrides))


def _entry_webpage_url(entry: dict) -> str | None:
    """Return a stable watch/page URL for an extracted entry."""
    url = entry.get('webpage_url') or entry.get('original_url')
    if url:
        return url

    url = entry.get('url')
    if not url:
        return None
    if url.startswith(('http://', 'https://')):
        return url

    # Flat playlist/search entries can contain only a YouTube video id in `url`.
    video_id = entry.get('id')
    extractor = f"{entry.get('ie_key', '')} {entry.get('extractor_key', '')}"
    if video_id and 'youtube' in extractor.lower():
        return f"https://www.youtube.com/watch?v={video_id}"
    return None


def is_playlist_url(url: str) -> bool:
    """Detect URLs that normally point to a collection rather than one track."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    host = (parsed.hostname or '').lower()
    path = parsed.path.rstrip('/')
    query = parse_qs(parsed.query)
    if query.get('list'):
        return True
    if '/playlist' in path.lower():
        return True
    if host.endswith('youtube.com') and path.startswith(
        ('/channel/', '/@', '/c/', '/user/', '/playlists')
    ):
        return True

    segments = {segment.lower() for segment in path.split('/') if segment}
    return bool(segments & {'playlist', 'playlists', 'album', 'albums', 'sets'})


# --------------------------------------------------------------------------- #
# YouTube Music API (unofficial, read-only) — used for chain-play "radio"
# --------------------------------------------------------------------------- #

_ytmusic = None  # None=not tried, False=unavailable, YTMusic=ready


def _get_ytmusic():
    """Lazily create a YTMusic client (no auth, read-only)."""
    global _ytmusic
    if _ytmusic is None:
        try:
            from ytmusicapi import YTMusic
            _ytmusic = YTMusic()
        except Exception as e:
            logger.warning("YTMusic init failed (chain-play falls back to ytsearch): %s", e)
            _ytmusic = False
    return _ytmusic if _ytmusic is not False else None


def _extract_video_id(url: str) -> str | None:
    """Extract a YouTube video id from watch/shorts/embed/live/youtu.be URLs."""
    if not url:
        return None

    try:
        parsed = urlparse(url)
        host = (parsed.hostname or '').lower()
        if host.endswith('youtu.be'):
            candidate = parsed.path.strip('/').split('/')[0]
            return candidate or None
        video_id = parse_qs(parsed.query).get('v', [None])[0]
        if video_id:
            return video_id
        parts = [part for part in parsed.path.split('/') if part]
        if len(parts) >= 2 and parts[0] in {'embed', 'shorts', 'live'}:
            return parts[1]
    except ValueError:
        pass

    match = re.search(r'(?:v=|youtu\.be/|embed/|shorts/|live/)([A-Za-z0-9_-]{6,})', url)
    return match.group(1) if match else None


def _yt_parse_duration(value) -> int:
    """Parse ytmusicapi duration ("3:45" / "1:02:03" / int seconds) into seconds."""
    if value is None or value == '':
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    parts = str(value).split(':')
    try:
        parts = [int(part) for part in parts]
    except ValueError:
        return 0
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


async def get_watch_radio(video_id: str, *, loop=None) -> list[dict]:
    """Return related tracks for ``video_id`` via YT Music Radio.

    Wraps the blocking ytmusicapi call in an executor. Empty list on any
    failure so the caller can fall back to a ytsearch strategy.
    """
    loop = loop or asyncio.get_running_loop()
    ytm = _get_ytmusic()
    if not ytm:
        return []
    try:
        data = await loop.run_in_executor(
            None, lambda: ytm.get_watch_playlist(videoId=video_id)
        )
    except Exception as e:
        logger.warning("YTMusic get_watch_playlist failed: %s", e)
        return []

    tracks = (data or {}).get('tracks') or []
    out: list[dict] = []
    for track in tracks:
        vid = track.get('videoId')
        if not vid:
            continue
        thumbs = track.get('thumbnail') or []
        thumb_url = None
        for thumb in reversed(thumbs):
            if isinstance(thumb, dict) and thumb.get('url'):
                thumb_url = thumb['url']
                break
        artists = ', '.join(
            artist.get('name', '')
            for artist in (track.get('artists') or [])
            if artist.get('name')
        ) or None
        length = track.get('length') or track.get('duration') or track.get('durationSeconds')
        out.append({
            'videoId': vid,
            'title': track.get('title') or 'Неизвестный трек',
            'duration_sec': _yt_parse_duration(length),
            'thumbnail': thumb_url,
            'artists': artists,
        })
    return out


# --------------------------------------------------------------------------- #
# Source class
# --------------------------------------------------------------------------- #

class YTDLSource(discord.PCMVolumeTransformer):
    def __init__(self, source, *, data, volume=1.0):
        super().__init__(source, volume)
        self.data = data
        self.title = data.get('title')
        self.url = data.get('url')
        self.duration = data.get('duration')
        self.thumbnail = data.get('thumbnail')

    @classmethod
    async def extract_raw(cls, url, *, loop=None, download=False, **overrides):
        """Extract raw info (a single item or a playlist dict). None on failure."""
        loop = loop or asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                None, lambda: _create_ytdl(**overrides).extract_info(url, download=download)
            )
        except yt_dlp.utils.DownloadError as e:
            logger.warning("yt-dlp extraction failed for %s: %s", url, e)
            return None
        except Exception:
            logger.exception("Unexpected yt-dlp error for %s", url)
            raise

    @classmethod
    async def extract_info(cls, url, *, loop=None, download=False):
        """Resolve a URL (or search result) into the first info dict."""
        data = await cls.extract_raw(url, loop=loop, download=download)
        if not data:
            return None
        if 'entries' in data:
            for entry in data.get('entries') or []:
                if entry:
                    return entry
            return None
        return data

    @classmethod
    async def search(cls, query, *, loop=None):
        """Search YouTube and return up to 15 entry dicts."""
        data = await cls.extract_raw(f"ytsearch15:{query}", loop=loop, download=False)
        if not data:
            return []
        return [
            entry for entry in (data.get('entries') or [])
            if entry and _entry_webpage_url(entry)
        ]

    @classmethod
    async def extract_playlist(cls, url: str, *, loop=None, limit: int = 50) -> list[dict]:
        """Extract playlist/collection entries without resolving every track.

        ``extract_flat='in_playlist'`` prevents yt-dlp from downloading complete
        metadata for each item (slow and prone to YouTube throttling/403). The
        actual stream is resolved lazily when the track reaches the queue head.
        """
        loop = loop or asyncio.get_running_loop()
        data = await cls.extract_raw(
            url,
            loop=loop,
            download=False,
            noplaylist=False,
            extract_flat='in_playlist',
            playlistend=limit,
        )
        if not data or 'entries' not in data:
            return []

        entries = []
        for entry in data.get('entries') or []:
            if not entry:
                continue
            webpage_url = _entry_webpage_url(entry)
            if not webpage_url:
                continue
            entries.append({
                'title': entry.get('title') or 'Неизвестный трек',
                'webpage_url': webpage_url,
                'duration': int(entry.get('duration') or 0),
                'thumbnail': entry.get('thumbnail'),
            })
            if len(entries) >= limit:
                break
        return entries

    @classmethod
    async def regather_stream(cls, data, *, loop=None, volume=1.0):
        """Re-resolve a previously found entry and build a streaming source."""
        info = await cls.extract_info(data['webpage_url'], loop=loop, download=False)
        if info is None or not info.get('url'):
            return None
        source = discord.FFmpegPCMAudio(info['url'], **config.FFMPEG_STREAM_OPTIONS)
        return cls(source, data=info, volume=volume)

    @classmethod
    async def from_url(cls, url, *, loop=None, stream=False, volume=1.0):
        """Build a source directly from a URL (YouTube or another extractor)."""
        try:
            data = await cls.extract_info(url, loop=loop, download=not stream)
            if data is None:
                return None

            if stream:
                if not data.get('url'):
                    return None
                filename = data['url']
            else:
                filename = _create_ytdl().prepare_filename(data)
            source = discord.FFmpegPCMAudio(filename, **config.FFMPEG_STREAM_OPTIONS)
            return cls(source, data=data, volume=volume)
        except Exception as e:
            logger.warning("Failed to build source for %s: %s", url, e)
            return None
