import os
import shutil

from dotenv import load_dotenv


# Переменные окружения
load_dotenv()


TOKEN = os.getenv('TOKEN')
MUSIC_FOLDER = os.getenv('MUSIC_FOLDER', './music_library')
YOUTUBE_COOKIES_FILE = os.getenv('YOUTUBE_COOKIES_FILE', '').strip() or None
YTDL_PROXY = os.getenv('YTDL_PROXY', '').strip() or None

# JavaScript runtime for yt-dlp's YouTube JS challenges (yt-dlp-ejs).
# yt-dlp enables only Deno by default, so Node.js must be enabled explicitly.
YTDL_JS_RUNTIME = os.getenv('YTDL_JS_RUNTIME', 'node').strip().lower()
YTDL_JS_RUNTIME_PATH = os.getenv('YTDL_JS_RUNTIME_PATH', '').strip() or None
# yt-dlp upstream recommends excluding `visionos` while it suffers from
# intermittent 403 errors on media URLs. Other clients stay on auto.
YTDL_YOUTUBE_PLAYER_CLIENTS = [
    client.strip()
    for client in os.getenv(
        'YTDL_YOUTUBE_PLAYER_CLIENTS', 'default,-visionos'
    ).split(',')
    if client.strip()
]


if not os.path.exists(MUSIC_FOLDER):
    os.makedirs(MUSIC_FOLDER)


# yt-dlp параметры
YTDL_FORMAT_OPTIONS = {
    'format': 'bestaudio/best',
    'outtmpl': '%(extractor)s-%(id)s-%(title)s.%(ext)s',
    'restrictfilenames': True,
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'auto',
    'source_address': '0.0.0.0',
    'socket_timeout': 20,
    'retries': 3,
    'extractor_retries': 3,
}
if YTDL_YOUTUBE_PLAYER_CLIENTS:
    YTDL_FORMAT_OPTIONS['extractor_args'] = {
        'youtube': {'player_client': YTDL_YOUTUBE_PLAYER_CLIENTS}
    }


def _build_js_runtimes() -> dict:
    if not YTDL_JS_RUNTIME or YTDL_JS_RUNTIME == 'none':
        return {}
    runtime_config = {}
    if YTDL_JS_RUNTIME_PATH:
        runtime_config['path'] = YTDL_JS_RUNTIME_PATH
    return {YTDL_JS_RUNTIME: runtime_config}


YTDL_JS_RUNTIMES = _build_js_runtimes()


def ytdl_js_runtime_available() -> bool:
    """Best-effort check used by diagnostics; yt-dlp performs its own detection."""
    if not YTDL_JS_RUNTIMES:
        return False
    runtime, runtime_config = next(iter(YTDL_JS_RUNTIMES.items()))
    executable = runtime_config.get('path') or shutil.which(runtime)
    if executable and os.path.isdir(executable):
        executable = shutil.which(runtime, path=executable)
    return bool(executable and os.path.isfile(executable))

# Динамическая нормализация громкости (dynaudnorm)
# f=150  — длина окна (мс), g=15 — ширина гауссова фильтра,
# p=0.9  — целевой пик, s=10 — коэффициент компрессии.
AUDIO_FILTER = '-af "dynaudnorm=f=150:g=15:p=0.9:s=10"'

FFMPEG_STREAM_OPTIONS = {
    'before_options': '-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': f'-vn {AUDIO_FILTER}'
}

FFMPEG_LOCAL_OPTIONS = {
    'before_options': '-nostdin',
    'options': f'-vn {AUDIO_FILTER}'
}

RADIO_FFMPEG_OPTIONS = {
    'before_options': '-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': f'-vn {AUDIO_FILTER}'
}
