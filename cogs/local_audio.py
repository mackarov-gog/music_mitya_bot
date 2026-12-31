import asyncio
import os
import random

import discord
from discord import app_commands
from discord.ext import commands

from utils.local_library import (
    is_supported_audio,
    list_local_tracks,
    local_track_title,
    normalize_track_path,
    probe_duration,
    resolve_local_path,
    search_local_tracks,
)
from utils.music_player import (
    enqueue_items,
    load_guild_state,
)


class LocalLibraryView(discord.ui.View):
    """Paginated local-library picker with select, play-all and shuffle."""

    PAGE_SIZE = 25

    def __init__(self, user, files: list[str], title: str = "📁 Локальная библиотека"):
        super().__init__(timeout=180)
        self.user = user
        self.files = list(files)
        self.title = title
        self.page = 0
        self.selected_file: str | None = None
        self.bulk_action: str | None = None
        self._rebuild()

    @property
    def pages(self) -> int:
        return max(1, -(-len(self.files) // self.PAGE_SIZE))

    def _page_files(self) -> list[str]:
        start = self.page * self.PAGE_SIZE
        return self.files[start:start + self.PAGE_SIZE]

    def build_content(self) -> str:
        return (
            f"{self.title}\n"
            f"Найдено треков: **{len(self.files)}** • "
            f"страница {self.page + 1}/{self.pages}\n"
            "Выберите трек или используйте кнопки ниже."
        )

    def _rebuild(self) -> None:
        self.clear_items()
        page_files = self._page_files()

        options = []
        for offset, track_path in enumerate(page_files):
            name = local_track_title(track_path)
            folder = os.path.dirname(track_path)
            options.append(discord.SelectOption(
                label=name[:100],
                value=str(offset),
                description=(folder[:100] if folder else "корень библиотеки"),
            ))

        select = discord.ui.Select(
            placeholder="Выберите трек из библиотеки...",
            options=options,
            row=0,
        )
        select.callback = self.select_callback
        self.add_item(select)

        prev_button = discord.ui.Button(
            emoji="⬅️",
            style=discord.ButtonStyle.secondary,
            disabled=self.page <= 0,
            row=1,
        )
        prev_button.callback = self.prev_page
        self.add_item(prev_button)

        next_button = discord.ui.Button(
            emoji="➡️",
            style=discord.ButtonStyle.secondary,
            disabled=self.page >= self.pages - 1,
            row=1,
        )
        next_button.callback = self.next_page
        self.add_item(next_button)

        play_all = discord.ui.Button(
            emoji="▶️", label="Играть всё", style=discord.ButtonStyle.success, row=2
        )
        play_all.callback = self.play_all
        self.add_item(play_all)

        shuffle = discord.ui.Button(
            emoji="🔀", label="Перемешать всё", style=discord.ButtonStyle.primary, row=2
        )
        shuffle.callback = self.shuffle_all
        self.add_item(shuffle)

    async def _check_user(self, interaction: discord.Interaction) -> bool:
        if interaction.user != self.user:
            await interaction.response.send_message(
                "❌ Это не ваша библиотека!", ephemeral=True
            )
            return False
        return True

    async def select_callback(self, interaction: discord.Interaction):
        if not await self._check_user(interaction):
            return
        try:
            offset = int(interaction.data["values"][0])
            self.selected_file = self.files[self.page * self.PAGE_SIZE + offset]
        except (KeyError, IndexError, ValueError):
            return await interaction.response.send_message(
                "❌ Не удалось выбрать трек. Откройте список заново.", ephemeral=True
            )
        await interaction.response.edit_message(
            content=f"📁 Выбран файл: `{self.selected_file}`", view=None
        )
        self.stop()

    async def prev_page(self, interaction: discord.Interaction):
        if not await self._check_user(interaction):
            return
        self.page = max(0, self.page - 1)
        self._rebuild()
        await interaction.response.edit_message(content=self.build_content(), view=self)

    async def next_page(self, interaction: discord.Interaction):
        if not await self._check_user(interaction):
            return
        self.page = min(self.pages - 1, self.page + 1)
        self._rebuild()
        await interaction.response.edit_message(content=self.build_content(), view=self)

    async def play_all(self, interaction: discord.Interaction):
        if not await self._check_user(interaction):
            return
        self.bulk_action = "play_all"
        await interaction.response.edit_message(
            content=f"⏳ Ставлю в очередь: **{len(self.files)}** локальных треков...",
            view=None,
        )
        self.stop()

    async def shuffle_all(self, interaction: discord.Interaction):
        if not await self._check_user(interaction):
            return
        self.bulk_action = "shuffle_all"
        await interaction.response.edit_message(
            content=f"⏳ Перемешиваю: **{len(self.files)}** локальных треков...",
            view=None,
        )
        self.stop()


class LocalAudioCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _connect_voice(self, interaction: discord.Interaction):
        """Connect/move the bot and return (voice_client, error_message)."""
        if not interaction.user.voice:
            return None, "❌ Вы не в голосовом канале!"

        voice_channel = interaction.user.voice.channel
        voice_client = interaction.guild.voice_client

        if voice_client is not None and not voice_client.is_connected():
            try:
                await voice_client.disconnect(force=True)
            except Exception:
                pass
            voice_client = None

        if voice_client is None:
            try:
                voice_client = await voice_channel.connect(timeout=20.0)
            except asyncio.TimeoutError:
                if interaction.guild.voice_client:
                    await interaction.guild.voice_client.disconnect(force=True)
                return None, (
                    "❌ Discord не отвечает. Не удалось подключиться к голосовому "
                    "каналу (таймаут). Попробуй ещё раз."
                )
            except Exception as e:
                return None, f"❌ Ошибка подключения: {e}"
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)

        return voice_client, None

    async def _enqueue_files(self, interaction: discord.Interaction, files: list[str]):
        """Validate, lazily queue and (if idle) start local tracks."""
        if not files:
            return await interaction.followup.send("📁 Нет локальных треков.")

        voice_client, error = await self._connect_voice(interaction)
        if error:
            return await interaction.followup.send(error, ephemeral=True)

        try:
            await load_guild_state(interaction.guild.id)
        except Exception:
            pass

        items = []
        for track_path in files:
            try:
                normalized = normalize_track_path(track_path)
                full_path = resolve_local_path(normalized)
            except ValueError:
                continue
            if not os.path.isfile(full_path) or not is_supported_audio(normalized):
                continue

            duration = await probe_duration(normalized) if len(files) == 1 else 0
            items.append({
                'source': None,
                'title': local_track_title(normalized)[:100],
                'file_name': normalized,
                'duration_sec': duration,
                'user_mention': interaction.user.mention,
                'type': 'Local',
                'channel': interaction.channel,
            })

        if not items:
            return await interaction.followup.send(
                "❌ Файлы не найдены (они могли быть перемещены или удалены).",
                ephemeral=True,
            )

        result = await enqueue_items(self.bot, interaction.guild, items)

        if len(items) == 1:
            title = items[0]['title']
            if result == 'queued':
                message = f"➕ Добавлено в очередь: **{title}**"
            else:
                message = f"🎶 Играю локальный файл: **{title}**"
        elif result == 'queued':
            message = f"➕ Добавлено в очередь: **{len(items)}** локальных треков."
        else:
            message = f"🎶 Запущено: **{len(items)}** локальных треков."

        await interaction.followup.send(message)

    async def _pick_and_play(
        self,
        interaction: discord.Interaction,
        files: list[str],
        title: str,
    ):
        """Show the picker and process select / play-all / shuffle actions."""
        view = LocalLibraryView(interaction.user, files, title=title)
        message = await interaction.followup.send(
            content=view.build_content(), view=view
        )
        await view.wait()

        if view.selected_file is not None:
            chosen = view.selected_file
            await self._enqueue_files(interaction, [chosen])
            await message.edit(content=f"📁 Выбран файл: `{chosen}`", view=None)
            return

        if view.bulk_action is not None:
            chosen_files = list(view.files)
            if view.bulk_action == 'shuffle_all':
                random.shuffle(chosen_files)
                await self._enqueue_files(interaction, chosen_files)
                await message.edit(
                    content=(
                        f"🔀 Перемешано и поставлено в очередь: "
                        f"**{len(chosen_files)}** локальных треков."
                    ),
                    view=None,
                )
            else:
                await self._enqueue_files(interaction, chosen_files)
                await message.edit(
                    content=(
                        f"▶️ Поставлено в очередь: **{len(chosen_files)}** "
                        f"локальных треков."
                    ),
                    view=None,
                )
            return

        try:
            await message.edit(content="⏰ Время выбора истекло.", view=None)
        except Exception:
            pass

    @app_commands.command(
        name='library',
        description="Локальная библиотека: найти трек, играть всё или перемешать",
    )
    async def library(
        self,
        interaction: discord.Interaction,
        query: str | None = None,
    ):
        """Browse/search MUSIC_FOLDER and enqueue tracks without YouTube."""
        if not interaction.user.voice:
            return await interaction.response.send_message(
                "❌ Вы не в голосовом канале!", ephemeral=True
            )

        await interaction.response.defer()

        files = search_local_tracks(query)
        if not files:
            if query:
                message = f"🔎 В библиотеке ничего не найдено по запросу `{query}`."
            else:
                message = (
                    "📁 Локальная библиотека пуста.\n"
                    "Добавьте аудиофайлы в папку `MUSIC_FOLDER` (поддерживаются "
                    "вложенные папки и MP3/FLAC/OGG/OPUS/M4A/WAV и др.)."
                )
            return await interaction.followup.send(message, ephemeral=True)

        title = (
            f"🔎 Поиск в библиотеке: **{query}**"
            if query else "📁 Локальная библиотека"
        )

        # A unique match (or an exact file) can start immediately.
        if len(files) == 1:
            await self._enqueue_files(interaction, files)
            return

        await self._pick_and_play(interaction, files, title)

    @app_commands.command(
        name='playlocal',
        description="Выбрать локальный файл из библиотеки",
    )
    async def playlocal(self, interaction: discord.Interaction):
        """Open the full local-library picker without any command arguments."""
        if not interaction.user.voice:
            return await interaction.response.send_message(
                "❌ Вы не в голосовом канале!", ephemeral=True
            )

        await interaction.response.defer()

        files = list_local_tracks()
        if not files:
            return await interaction.followup.send(
                "📁 Нет локальных треков. Добавьте аудиофайлы в `MUSIC_FOLDER`.",
                ephemeral=True,
            )

        await self._pick_and_play(interaction, files, "📁 Локальные треки")


async def setup(bot):
    await bot.add_cog(LocalAudioCog(bot))
