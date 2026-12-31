<div align="center">

# 🎵 Mitya Music Bot — English

**Mitya** — an advanced Discord music bot built with `discord.py`.

_🌍 [Русский](README.ru.md) | 📄 [Main README](README.md)_

</div>

---

## 🚀 Features

| Feature | Description |
|---|---|
| 🎬 **YouTube** | Search by name or play a direct link via yt-dlp (current clients + JS runtime) |
| 📻 **Radio** | Interactive search over 30,000+ stations via `radio-browser.info` |
| 📁 **Local library** | Search, pick, play-all and shuffle audio files in nested folders (MP3, FLAC, OGG, OPUS, M4A, WAV, etc.) |
| 📋 **Server playlists** | Guild-wide shared playlists persisted in SQLite (survive restarts) |
| 🔗 **Chain-play mode** | The bot auto-picks a similar YouTube track or a random local-library track when the queue is over |
| 🔊 **Auto volume leveling** | `dynaudnorm` (FFmpeg) normalizes all sources + manual `/volume` |
| 🎛 **Smart player** | 13 buttons: transport, queue, repeat, chain-play, add-to-playlist, seek, volume, language, stop |
| 🖥 **Docker & Healthcheck** | Auto-restart on crash, healthcheck probe, watchdog on freeze |
| 🔐 **Security** | Path traversal protection, parameterized SQL, owner check in selects |

---

## ⚙️ Setup

### Locally

Requirements: **Python 3.11+**, [FFmpeg](https://ffmpeg.org/download.html),
**Node.js 22+** (or Deno 2.3+) for full YouTube support.

```bash
git clone https://github.com/your-username/music_mitya_bot.git
cd music_mitya_bot

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Docker (recommended)

FFmpeg and Node.js 22 are pre-configured in the image. The server pulls the
published image from Docker Hub:

```bash
docker compose pull
docker compose up -d
```

Local build and publishing:

```bash
docker build -t mackarovgog/music_mitya_bot:1.3.1 .
docker push mackarovgog/music_mitya_bot:1.3.1
```

---

## 📝 Configuration

Create a `.env` file in the project root:

```env
TOKEN=your_bot_token
MUSIC_FOLDER=./music_library
# SYNC_GUILD_ID=123456789  # Guild ID for instant slash-command sync
# YTDL_JS_RUNTIME=node      # node (default) or deno
# YTDL_JS_RUNTIME_PATH=     # explicit node/deno path when it is not in PATH
# YTDL_YOUTUBE_PLAYER_CLIENTS=default,-visionos  # YouTube clients (visionos excluded due to 403s)
# YOUTUBE_COOKIES_FILE=     # optional cookies.txt for YouTube
# YTDL_PROXY=http://...     # optional proxy for yt-dlp
```

FFmpeg options and the normalization filter are configured in `config.py`.

> ⚠️ **Slash commands missing?** Discord caches global commands for up to 1 hour.
> Set `SYNC_GUILD_ID=<your server id>` in `.env` — commands appear instantly.
> Or just wait ~1h / re-login to Discord (Ctrl+R).

---

## 🕹 Commands

| Command | Description |
| :--- | :--- |
| `/play <query>` | Search YouTube and enqueue, or open a YouTube / other yt-dlp-supported link |
| `/radio <query>` | Find a radio station and stream it |
| `/library [query]` | Search the local library, pick a track, play-all or shuffle |
| `/playlocal` | Open the local file list and pick a track (no arguments) |
| `/volume <0-200>` | Set volume (persisted per guild) |
| `/queue` | Show the current queue |
| `/pause` / `/resume` | Pause / resume |
| `/skip` | Skip the current track |
| `/stop` | Stop and clear the queue |
| `/chainplay` | Toggle autoplay: similar YouTube tracks or a random local-library track |
| `/start` | Start the bot: connect to voice, resume or start the queue |
| `/skipto <count>` | Skip several tracks |
| `/seek <seconds>` | Seek the track to a second |
| `/menu` | Show the player panel again |
| `/help` | Show command help |
| `/language` | Choose language (RU/EN) |
| `/playlist` | **Interactive playlist menu** (recommended) |
| `/playlist_create <name>` | Create a playlist |
| `/playlist_add <name> <query>` | Add a track by YouTube search |
| `/playlist_addurl <name> <url> [kind]` | Add by URL (YouTube/Radio) |
| `/playlist_addlocal <name> <file>` | Add a local file (nested path supported; autocomplete included) |
| `/playlist_list` | List server playlists |
| `/playlist_show <name>` | Show playlist tracks |
| `/playlist_play <name> [position] [append] [shuffle]` | Play a playlist into the queue (from a track, append or shuffle) |
| `/playlist_remove <name> <position>` | Remove a track |
| `/playlist_move <name> <from> <to>` | Move a track |
| `/playlist_delete <name>` | Delete a playlist |

---

## 📋 Interactive Playlist Menu

The **`/playlist`** command opens a button-driven panel for managing server playlists — no commands to memorize:

```
📋 Playlist Menu
━━━━━━━━━━━━━━━━━━━━
• Nostalgia
• Chill Music
• Morning Mix

[📋 List] [▶️ Play] [➕ Create]
[🍕 Add Track] [🗑 Delete] [🚪 Close]
```

| Button | What it does |
|---|---|
| **📋 List** | Show tracks of a chosen playlist (pagination, remove by number) |
| **▶️ Play** | Pick a playlist → enqueue it |
| **➕ Create** | Create a new playlist (modal for the name) |
| **🍕 Add Track** | Add a track to a playlist (modal: playlist name + title/link) |
| **🗑 Delete** | Delete a playlist (confirmation) |
| **🚪 Close** | Close the menu |

Inside the track list: a **dropdown** starts the playlist from the selected track, **▶️ Play all**,
**🔀 Shuffle**, **◀️ ▶️** — pages, **🗑 Remove №** — remove by position, **🚪 Back** — return to the menu.

> **Tip:** quick actions are also available through `/playlist_create`, `/playlist_add`, `/playlist_play`, `/playlist_show`, and more — playlist names are autocompleted; see `/help` for the full list.

---

## 🎛 Interactive Player

Every played track brings up the control panel (3 rows, 13 buttons):

```
⏮️ ⏯️ ⏭️ 🔀 🔁    ← previous / play-pause / skip / shuffle / repeat (off·one·all)
🔗 📜 ➕          ← chain-play / queue (paginated) / add to playlist
⏩ ⏭ 🔊 🌐 ⏹️    ← seek / skip N / volume / language / stop
```

- Radio pause is emulated (stop + re-insert at queue head)
- Repeat is ignored for endless radio streams
- Player buttons are available to all guild members; select menus are owner-only
- When the queue ends, a mini-panel appears: 🔗 chain / ▶️ replay / ⏹️ stop

---

## 🗄 Persistence (SQLite)

| Data | Storage | Survives restart |
|---|---|---|
| Playlists and tracks | `data/bot.db` (SQLite, WAL) | ✅ |
| Guild settings (volume, chainplay, repeat) | `data/bot.db` (guild_settings) | ✅ |
| Queue, timers, previous stack | in-memory | ❌ (expected) |

---

## 🖥 Docker & Resilience

| Mechanism | Purpose |
|---|---|
| `restart: unless-stopped` | Restart on process crash |
| `HEALTHCHECK` | Probes `/tmp/bot_health` (updated every 30s) |
| `watchdog_loop` | Self-exit on frozen event loop |
| Volume `./data` | Database persistence |
| Volume `./music_library` | Local audio files |

---

## 📂 Project Structure

```text
music_mitya_bot/
├── cogs/
│   ├── youtube.py        # YouTube search/stream, /volume
│   ├── radio.py          # Internet radio
│   ├── local_audio.py    # Local files (/playlocal)
│   ├── playlists.py      # Server playlists
│   └── autoplay.py       # Chain-play mode
├── utils/
│   ├── music_player.py   # Core: queue, play_next, player UI, embed
│   ├── ytdl_source.py    # yt-dlp wrapper
│   ├── radio_api.py      # radio-browser.info client
│   └── db.py             # SQLite layer (playlists, settings)
├── config.py             # FFmpeg, dynaudnorm, paths
├── main.py               # Entry point, healthcheck, watchdog
├── docs/                 # Architecture, queue contract, player, deploy
└── docker-compose.yml    # Deployment
```

---

## 📚 Documentation

- 📖 **[User Guide](docs/USER_GUIDE_EN.md)** — how to use the bot
- [`docs/ARCHITECTURE_PLAN.md`](docs/ARCHITECTURE_PLAN.md) — architecture & plan
- [`docs/QUEUE_CONTRACT.md`](docs/QUEUE_CONTRACT.md) — queue item contract
- [`docs/PLAYER.md`](docs/PLAYER.md) — player specification
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — Docker deployment

---

<div align="center">

_🌍 [Русский](README.ru.md) | 📄 [Main README](README.md)_

</div>
