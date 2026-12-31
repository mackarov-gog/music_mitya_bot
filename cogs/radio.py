import discord
from discord.ext import commands
from discord import app_commands
import asyncio
from utils.radio_api import search_radio_stations
from utils.music_player import load_guild_state, replace_queue_and_start

class RadioSelectView(discord.ui.View):
    def __init__(self, stations, user):
        super().__init__(timeout=60)
        self.stations = stations
        self.user = user
        self.selected_station = None

        options = [
            discord.SelectOption(
                label=f"{station['name'][:50]}",
                description=f"🌍 {station.get('country', 'Неизвестно')} | 🎧 {station.get('clickcount', 0)}",
                value=str(i)
            ) for i, station in enumerate(stations[:10])
        ]
        select = discord.ui.Select(placeholder="Выберите радиостанцию...", options=options)
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        if interaction.user != self.user:
            await interaction.response.send_message("❌ Вы не можете выбирать на чужом пульте!", ephemeral=True)
            return
        self.selected_station = self.stations[int(interaction.data["values"][0])]
        await interaction.response.edit_message(
            content="⏳ Подключаю станцию...", view=None
        )
        self.stop()

class RadioCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name='radio', description="Включить интернет-радио")
    async def radio(self, interaction: discord.Interaction, query: str):
        if not interaction.user.voice:
            return await interaction.response.send_message("❌ Вы не в голосовом канале!", ephemeral=True)

        await interaction.response.defer()

        try:
            await load_guild_state(interaction.guild.id)
        except Exception:
            pass

        stations = await search_radio_stations(query)
        if not stations:
            return await interaction.followup.send(f"❌ Ничего не найдено.")

        view = RadioSelectView(stations, interaction.user)
        message = await interaction.followup.send("📻 Выберите станцию:", view=view)
        await view.wait()

        if view.selected_station is None:
            return await message.edit(content="⏰ Время истекло.", view=None)

        station = view.selected_station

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
                return await interaction.followup.send(
                    "❌ Discord не отвечает. Не удалось подключиться к голосовому каналу (Таймаут). Попробуй еще раз.")
            except Exception as e:
                return await interaction.followup.send(f"❌ Ошибка подключения: {e}")
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)

        item = {
            'source': None,
            'title': station['name'],
            'url': station['url'],
            'duration_sec': 0,
            'user_mention': interaction.user.mention,
            'type': 'Radio',
            'channel': interaction.channel
        }
        await replace_queue_and_start(self.bot, interaction.guild, [item])

        await message.edit(content=f"📻 Играет радио: **{station['name']}**", view=None)

async def setup(bot):
    await bot.add_cog(RadioCog(bot))
