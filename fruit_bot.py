import asyncio, datetime, getpass, io, os, random, re, time
from collections import defaultdict, deque

import discord
import resvg_py
from better_profanity import profanity
from discord.ext import commands

EXTRA_BAD_WORDS = []  # add your own here, e.g. ["word1", "word2"]
INVITES = re.compile(r"(discord\.gg|discord(app)?\.com/invite)/", re.I)
FRUITS = ["apple", "banana", "grapes", "strawberry", "watermelon",
          "pineapple", "kiwi", "peach", "cherry", "mango"]
FRUIT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fruits")
profanity.load_censor_words()  # loads a built-in list of hundreds of bad words
profanity.add_censor_words(EXTRA_BAD_WORDS)

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())
recent = defaultdict(lambda: deque(maxlen=5))
scanning = set()
warnings = defaultdict(int)  # resets when the bot restarts


# ---------- SVG to PNG ----------
def svgs(message):
    return [a for a in message.attachments if a.filename.lower().endswith(".svg")]


def render(data):
    text = data.decode("utf-8-sig")
    # fixed size, so a giant SVG can't eat all the memory
    return bytes(resvg_py.svg_to_bytes(svg_string=text, width=1024, height=1024))


async def convert(message):
    for a in svgs(message)[:10]:
        try:
            if a.size > 2_000_000:
                raise ValueError("file is over 2 MB")
            png = await asyncio.to_thread(render, await a.read())
            name = a.filename[:-4] + ".png"
            await message.reply(file=discord.File(io.BytesIO(png), name), mention_author=False)
        except Exception as e:
            print(f"Could not convert {a.filename}: {e}")


async def backfill(guild):
    """Convert every old SVG that Fruit Bot hasn't replied to yet."""
    if guild.id in scanning:
        return
    scanning.add(guild.id)
    try:
        for channel in [*guild.text_channels, *guild.threads]:
            found, done = [], set()
            try:
                async for m in channel.history(limit=None, oldest_first=True):
                    if m.author == bot.user:
                        if m.reference and m.attachments:
                            done.add(m.reference.message_id)
                    elif svgs(m):
                        found.append(m)
                for m in found:
                    if m.id not in done:
                        await convert(m)
                        await asyncio.sleep(1)
            except discord.HTTPException as e:
                print(f"Skipped #{channel.name}: {e}")
    finally:
        scanning.discard(guild.id)


# ---------- Events ----------
@bot.event
async def on_ready():
    print(f"{bot.user} is online!")


@bot.event
async def on_guild_join(guild):
    await backfill(guild)


@bot.event
async def on_member_join(member):
    if member.guild.system_channel:
        await member.guild.system_channel.send(
            f"Welcome {member.mention}! Type !help to see what I can do.",
            allowed_mentions=discord.AllowedMentions(users=True))


async def moderate(message):
    member = message.author
    if not isinstance(member, discord.Member) or member.guild_permissions.manage_messages:
        return False
    text = message.content.lower()
    times = recent[(message.guild.id, member.id)]
    times.append(time.monotonic())
    spam = len(times) == 5 and times[-1] - times[0] < 5
    bad = INVITES.search(text) or profanity.contains_profanity(text)
    if not (spam or bad):
        return False
    try:
        await message.delete()
        if spam:
            times.clear()
            await member.timeout(datetime.timedelta(minutes=1), reason="Spam")
        warnings[(message.guild.id, member.id)] += 1
        reason = "spamming" if spam else "bad language or an invite link"
        await message.channel.send(
            f"Warning: {member.mention}, this is warning #{warnings[(message.guild.id, member.id)]} for {reason}.",
            allowed_mentions=discord.AllowedMentions(users=True))
    except discord.HTTPException as e:
        print(f"Moderation failed: {e}")
    return True


@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return
    if await moderate(message):
        return
    await convert(message)
    await bot.process_commands(message)


# ---------- Commands ----------
@bot.command(help="Get a random fruit")
async def fruit(ctx):
    name = random.choice(FRUITS)
    await ctx.send(name.title(), file=discord.File(os.path.join(FRUIT_DIR, f"{name}.png")))


@bot.command(help="Roll a die, e.g. !roll 20")
async def roll(ctx, sides: int = 6):
    await ctx.send(f"You rolled {random.randint(1, max(2, min(sides, 1000)))}")


@bot.command(name="8ball", help="Ask a yes/no question")
async def eight_ball(ctx, *, question):
    await ctx.send(random.choice(["Yes", "No", "Maybe", "Ask again later"]))


@bot.command(help="Convert old SVGs (moderators only)")
@commands.has_permissions(manage_messages=True)
async def oldsvgs(ctx):
    await ctx.send("Looking through old messages for SVGs...")
    await backfill(ctx.guild)
    await ctx.send("Done!")


bot.run(os.getenv("DISCORD_TOKEN") or getpass.getpass("Paste your bot token (it stays hidden): "))
