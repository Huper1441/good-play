import discord
from discord.ext import commands, tasks
from discord import app_commands
import aiosqlite
import random
import datetime
from dotenv import load_dotenv
import os

load_dotenv()
BOT_TOKEN = os.getenv('BOT_TOKEN')
if not BOT_TOKEN:
    print("токен не найден")


PREFIX = '/'


class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix=PREFIX, intents=intents)

    @tasks.loop(hours=0.01)
    async def daily_weather(self):
        today = datetime.date.today().isoformat()
        for guild in self.guilds:
            channel = guild.system_channel
            if not channel:
                continue

            async with self.db.execute(
                    "SELECT last_weather FROM users WHERE user_id = ? AND guild_id = ?",
                    (guild.id, guild.id)
            ) as cursor:
                row = await cursor.fetchone()
                if row and row[0] == today:
                    continue

            # Статичная погода для примера. Можно заменить на API.
            weather_msg = "🌤 Сегодня в вашем регионе ожидается ясная погода! ☀️"

            await channel.send(weather_msg)

            await self.db.execute(
                "INSERT OR REPLACE INTO users (user_id, guild_id, last_weather) VALUES (?, ?, ?)",
                (guild.id, guild.id, today)
            )
        await self.db.commit()

    async def setup_hook(self):
        self.db = await aiosqlite.connect("bot_database.db")
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER,
                guild_id INTEGER,
                balance INTEGER DEFAULT 0,
                last_daily TEXT,
                last_weather TEXT,
                PRIMARY KEY (user_id, guild_id)
            )
        """)
        await self.db.commit()
        print("База данных подключена.")
        self.daily_weather.start()

    async def close(self):
        await self.db.close()
        await super().close()

bot = MyBot()

async def get_balance(user_id, guild_id):
    async with bot.db.execute("SELECT balance FROM users WHERE user_id = ? AND guild_id = ?",
                              (user_id, guild_id)) as cursor:
        row = await cursor.fetchone()
        if row:
            return row[0]
    await bot.db.execute("INSERT INTO users (user_id, guild_id, balance) VALUES (?, ?, ?)", (user_id, guild_id, 100))
    await bot.db.commit()
    return 100


async def update_balance(user_id, guild_id, amount):
    await get_balance(user_id, guild_id)
    await bot.db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ? AND guild_id = ?",
                         (amount, user_id, guild_id))
    await bot.db.commit()


# кномпи для КНБ
class RPSView(discord.ui.View):
    def __init__(self, user, bet):
        super().__init__(timeout=30)
        self.user = user
        self.bet = bet

    async def play(self, interaction: discord.Interaction, user_choice):
        if interaction.user != self.user:
            return await interaction.response.send_message("Это не ваша игра!", ephemeral=True)

        bot_choice = random.choice(['камень', 'ножницы', 'бумага'])
        rules = {'камень': 'ножницы', 'ножницы': 'бумага', 'бумага': 'камень'}

        if user_choice == bot_choice:
            result = "Ничья!"
            delta = 0
        elif rules[user_choice] == bot_choice:
            result = f"Вы выиграли {self.bet} 💰!"
            delta = self.bet
        else:
            result = f"Вы проиграли {self.bet} 💰!"
            delta = -self.bet

        await update_balance(self.user.id, interaction.guild.id, delta)
        await interaction.response.edit_message(
            content=f"Ваш выбор: {user_choice}\nВыбор бота: {bot_choice}\n**Результат: {result}**",
            view=None)

    @discord.ui.button(label="Камень", style=discord.ButtonStyle.primary)
    async def rock(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.play(interaction, 'камень')

    @discord.ui.button(label="Ножницы", style=discord.ButtonStyle.primary)
    async def scissors(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.play(interaction, 'ножницы')

    @discord.ui.button(label="Бумага", style=discord.ButtonStyle.primary)
    async def paper(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.play(interaction, 'бумага')





@bot.event
async def on_ready():
    print(f'Бот {bot.user} запущен и готов к работе!')
    try:
        synced = await bot.tree.sync()
        print(f"Синхронизировано {len(synced)} слэш-команд")
    except Exception as e:
        print(e)



@bot.event
async def on_member_join(member):
    channel = member.guild.system_channel
    if channel:
        await channel.send(f"Добро пожаловать на сервер, {member.mention}! Используй `/help` для начала.")

@bot.tree.command(name="leaderboard", description="Показать топ по балансу (по 10 на страницу)")
async def leaderboard(interaction: discord.Interaction, page: int = 1):
    await interaction.response.defer()  # даём время на получение данных

    if interaction.guild is None:
        return await interaction.followup.send("Эту команду можно использовать только на сервере.", ephemeral=True)


    page = max(1, page)
    limit = 10
    offset = (page - 1) * limit


    async with bot.db.execute("SELECT COUNT(*) FROM users WHERE guild_id = ?", (interaction.guild.id,)) as cur:
        total_count_row = await cur.fetchone()
    total_count = total_count_row[0] if total_count_row else 0
    if total_count == 0:
        return await interaction.followup.send("Топ пуст — пока нет записей о балансе на этом сервере.")

    max_pages = (total_count + limit - 1) // limit


    async with bot.db.execute(
        "SELECT user_id, balance FROM users WHERE guild_id = ? ORDER BY balance DESC LIMIT ? OFFSET ?",
        (interaction.guild.id, limit, offset)
    ) as cur:
        rows = await cur.fetchall()

    embed = discord.Embed(title="🏆 Лидерборд по балансу", color=discord.Color.gold())
    desc_lines = []
    start_rank = offset + 1
    for i, (user_id, balance) in enumerate(rows, start=start_rank):
        member = interaction.guild.get_member(user_id)

        name = member.display_name if member else f"<@{user_id}>"
        desc_lines.append(f"{i}. {name} — {balance} 💰")

    embed.description = "\n".join(desc_lines)
    embed.set_footer(text=f"Страница {page}/{max_pages} — всего участников: {total_count}")

    await interaction.followup.send(embed=embed)

@bot.tree.command(name="help", description="Показать меню помощи")
async def help_menu(interaction: discord.Interaction):
    embed = discord.Embed(title="📚 Меню команд Игрового Помощника", color=discord.Color.blue())
    embed.add_field(name="💰 Экономика", value="`/balance` - твой счет\n`/daily` - ежедневный бонус", inline=False)
    embed.add_field(name="🎮 Игры", value="`/rps [ставка]` - Камень-Ножницы-Бумага\n`/roll [ставка]` - кинуть кубик",
                    inline=False)
    embed.add_field(name="🛡️ Модерация", value="`/clear [кол-во]` - очистить чат\n`/kick [юзер]` - выгнать",
                    inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="balance", description="Проверить баланс")
async def balance(interaction: discord.Interaction):
    bal = await get_balance(interaction.user.id, interaction.guild.id)
    await interaction.response.send_message(f"💵 Ваш текущий баланс: **{bal}** монет.")


@bot.tree.command(name="daily", description="Получить ежедневную награду")
async def daily(interaction: discord.Interaction):
    uid, gid = interaction.user.id, interaction.guild.id
    now = datetime.date.today().isoformat()

    async with bot.db.execute("SELECT last_daily FROM users WHERE user_id = ? AND guild_id = ?", (uid, gid)) as cursor:
        row = await cursor.fetchone()
        if row and row[0] == now:
            return await interaction.response.send_message("❌ Вы уже забирали награду сегодня!")

    await update_balance(uid, gid, 100)
    await bot.db.execute("UPDATE users SET last_daily = ? WHERE user_id = ? AND guild_id = ?", (now, uid, gid))
    await bot.db.commit()
    await interaction.response.send_message("✅ Вы получили **100** монет!")


@bot.tree.command(name="rps", description="Сыграть в Камень-Ножницы-Бумага на деньги")
async def rps(interaction: discord.Interaction, bet: int):
    bal = await get_balance(interaction.user.id, interaction.guild.id)
    if bet <= 0 or bet > bal:
        return await interaction.response.send_message("Недостаточно средств или неверная ставка!", ephemeral=True)

    view = RPSView(interaction.user, bet)
    await interaction.response.send_message(f"Игра на {bet} 💰! Сделайте выбор:", view=view)


@bot.tree.command(name="roll", description="Кинуть шестигранный кубик с возможностью ставки")
async def roll(interaction: discord.Interaction, bet: int):
    bal = await get_balance(interaction.user.id, interaction.guild.id)

    if bet < 3 or bet > bal:
        return await interaction.response.send_message("Недостаточно средств или неверная ставка!", ephemeral=True)
    # бросок кубика
    roll_result = random.randint(1, 6)

    if roll_result < 3:
        await update_balance(interaction.user.id, interaction.guild.id, -bet)
        result_text = f"🎲 Выпало: **{roll_result}**! Вы проиграли **{bet}** монет. 😔"
    elif roll_result == 6:
        win_amount = bet * 2
        await update_balance(interaction.user.id, interaction.guild.id, win_amount)
        result_text = f"🎲 Выпало: **{roll_result}**! Джекпот! Вы выиграли **{win_amount}** монет (4x ставка). 🎉"
    else:
        win_amount = bet * 1.2
        await update_balance(interaction.user.id, interaction.guild.id, win_amount)
        result_text = f"🎲 Выпало: **{roll_result}**! Вы выиграли **{win_amount}** монет. 😊"

    await interaction.response.send_message(result_text)


@bot.tree.command(name="clear", description="Очистить сообщения")
@app_commands.checks.has_permissions(manage_messages=True)
async def clear(interaction: discord.Interaction, amount: int):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"🧹 Удалено {len(deleted)} сообщений.")
bot.run(BOT_TOKEN)