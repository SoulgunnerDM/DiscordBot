import json
import os
import random
import re
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from keep_alive import keep_alive

# ---------------------------------------------------------------------------
# State: one party + one enemy list per server, saved to data.json
# ---------------------------------------------------------------------------

DATA_FILE = Path(__file__).with_name("data.json")


def load_state():
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state():
    # Write to a temp file first so a crash mid-save can't corrupt the data.
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(DATA_FILE)


state = load_state()


def board(guild_id):
    """The party and enemies for a server: {"party": {name: {hp, max}}, "enemies": {...}}"""
    return state.setdefault(str(guild_id), {"party": {}, "enemies": {}})


def find(group, name):
    """Case-insensitive lookup. Returns the stored key, or None."""
    for key in group:
        if key.lower() == name.strip().lower():
            return key
    return None


def hp_line(entry):
    return f"{entry['hp']}/{entry['max']} HP"


def damage(group, key, amount):
    """Subtract HP, floor at 0. Returns True if that took them to 0."""
    group[key]["hp"] = max(0, group[key]["hp"] - amount)
    return group[key]["hp"] == 0


# ---------------------------------------------------------------------------
# Bot setup
# ---------------------------------------------------------------------------


class RPBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=commands.when_mentioned, intents=discord.Intents.default())

    async def setup_hook(self):
        await self.tree.sync()


bot = RPBot()

# Anyone with "Manage Server" counts as the GM.
gm_only = app_commands.checks.has_permissions(manage_guild=True)


@bot.event
async def on_ready():
    print(f"Online as {bot.user}")


@bot.tree.error
async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "Only the GM (someone with Manage Server) can use that."
    else:
        print(f"Command error: {error!r}")
        msg = "Something went wrong with that command."
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


# ---------------------------------------------------------------------------
# Autocomplete
# ---------------------------------------------------------------------------


def suggest(names, current):
    current = current.lower()
    return [app_commands.Choice(name=n, value=n) for n in names if current in n.lower()][:25]


async def party_ac(interaction: discord.Interaction, current: str):
    return suggest(board(interaction.guild_id)["party"], current)


async def enemy_ac(interaction: discord.Interaction, current: str):
    return suggest(board(interaction.guild_id)["enemies"], current)


async def anyone_ac(interaction: discord.Interaction, current: str):
    b = board(interaction.guild_id)
    return suggest([*b["enemies"], *b["party"]], current)


# ---------------------------------------------------------------------------
# Player commands
# ---------------------------------------------------------------------------

DICE_RE = re.compile(r"^(\d*)d(\d+)$", re.IGNORECASE)


@bot.tree.command(name="roll", description="Roll dice, e.g. d20, 2d6, 3d8 with an optional modifier")
@app_commands.describe(
    dice="Dice to roll, like d20 or 2d6 (default d20)",
    modifier="Number added to the total (can be negative)",
    mode="Advantage or disadvantage (single d20 only)",
)
@app_commands.choices(mode=[
    app_commands.Choice(name="Advantage", value="adv"),
    app_commands.Choice(name="Disadvantage", value="dis"),
])
async def roll(interaction: discord.Interaction, dice: str = "d20", modifier: int = 0, mode: str | None = None):
    m = DICE_RE.match(dice.strip())
    if not m:
        await interaction.response.send_message("Use a format like `d20` or `2d6`.", ephemeral=True)
        return
    count, sides = int(m.group(1) or 1), int(m.group(2))
    if not (1 <= count <= 50 and 2 <= sides <= 1000):
        await interaction.response.send_message("Keep it to 1-50 dice with 2-1000 sides.", ephemeral=True)
        return

    name = interaction.user.display_name
    single_d20 = count == 1 and sides == 20
    note = ""

    if mode and single_d20:
        a, b = random.randint(1, 20), random.randint(1, 20)
        kept = max(a, b) if mode == "adv" else min(a, b)
        rolls = [kept]
        note = f" *(rolled {a} and {b}, kept {'highest' if mode == 'adv' else 'lowest'})*"
        title = f"{name} rolls with {'Advantage' if mode == 'adv' else 'Disadvantage'}"
    else:
        rolls = [random.randint(1, sides) for _ in range(count)]
        if count > 1:
            note = f" *({', '.join(map(str, rolls))})*"
        title = f"{name} rolls {count if count > 1 else ''}d{sides}"
        if mode:
            title += " (adv/dis only applies to a single d20)"

    total = sum(rolls) + modifier
    embed = discord.Embed(title=f"🎲 {title}", color=discord.Color.green())
    embed.description = f"**Total: {total}**\n{sum(rolls)}{note}" + (f" {modifier:+d}" if modifier else "")

    if single_d20 and rolls[0] == 20:
        embed.color = discord.Color.gold()
        embed.add_field(name="Result", value="🌟 **NATURAL 20!** 🌟", inline=False)
    elif single_d20 and rolls[0] == 1:
        embed.color = discord.Color.dark_red()
        embed.add_field(name="Result", value="💀 **NATURAL 1!** 💀", inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="attack", description="Attack with a d100. A natural 100 deals double damage.")
@app_commands.describe(attacker="Who is attacking", target="Who to hit (optional if there's only one enemy)")
@app_commands.autocomplete(attacker=party_ac, target=anyone_ac)
@app_commands.guild_only()
async def attack(interaction: discord.Interaction, attacker: str, target: str | None = None):
    b = board(interaction.guild_id)

    who = find(b["party"], attacker)
    if not who:
        await interaction.response.send_message(f"'{attacker}' isn't in the party. Use `/party add` first.", ephemeral=True)
        return

    if target:
        in_party, in_enemies = find(b["party"], target), find(b["enemies"], target)
        if not (in_party or in_enemies):
            await interaction.response.send_message(f"Can't find a target named '{target}'.", ephemeral=True)
            return
    else:
        if len(b["enemies"]) != 1:
            msg = "There are no enemies to attack." if not b["enemies"] else "Multiple enemies are out. Pick a target."
            await interaction.response.send_message(msg, ephemeral=True)
            return
        in_party, in_enemies = None, next(iter(b["enemies"]))

    roll_value = random.randint(1, 100)
    crit = roll_value == 100
    dmg = roll_value * 2 if crit else roll_value

    if in_enemies:
        group, key = b["enemies"], in_enemies
        embed = discord.Embed(title=f"⚔️ {who} attacks {key}!", color=discord.Color.gold() if crit else discord.Color.red())
    else:
        group, key = b["party"], in_party
        embed = discord.Embed(title=f"⚠️ Friendly fire! {who} strikes {key}!", color=discord.Color.dark_purple())

    embed.add_field(
        name="Damage",
        value=f"🎲 **{roll_value}**" + (f"\n💥 **CRITICAL HIT!** Doubled to **{dmg}**" if crit else ""),
        inline=False,
    )

    down = damage(group, key, dmg)
    if down and in_enemies:
        embed.description = f"🎉 **{key} has been defeated!**"
        del group[key]
    elif down:
        embed.description = f"💀 **{key} is knocked out!**"
    else:
        embed.add_field(name=f"{key}", value=f"❤️ {hp_line(group[key])}", inline=False)

    save_state()
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="heal", description="Restore HP to a party member")
@app_commands.describe(target="Who to heal", amount="How much HP to restore")
@app_commands.autocomplete(target=party_ac)
@app_commands.guild_only()
async def heal(interaction: discord.Interaction, target: str, amount: app_commands.Range[int, 1]):
    party = board(interaction.guild_id)["party"]
    key = find(party, target)
    if not key:
        await interaction.response.send_message(f"'{target}' isn't in the party.", ephemeral=True)
        return
    party[key]["hp"] = min(party[key]["max"], party[key]["hp"] + amount)
    save_state()
    await interaction.response.send_message(f"💚 **{key}** healed for {amount}. ({hp_line(party[key])})")


def status_embed(b):
    embed = discord.Embed(title="🛡️ Encounter Status", color=discord.Color.blue())
    party = "\n".join(f"**{n}:** {hp_line(e)}" for n, e in b["party"].items()) or "*Nobody yet. Use `/party add`.*"
    embed.add_field(name="✨ Party", value=party, inline=False)
    if b["enemies"]:
        enemies = "\n".join(f"**{n}:** {hp_line(e)}" for n, e in b["enemies"].items())
        embed.add_field(name="😈 Enemies", value=enemies, inline=False)
    return embed


@bot.tree.command(name="status", description="Show HP for the party and all enemies")
@app_commands.guild_only()
async def status(interaction: discord.Interaction):
    await interaction.response.send_message(embed=status_embed(board(interaction.guild_id)))


# ---------------------------------------------------------------------------
# GM commands (need Manage Server)
# ---------------------------------------------------------------------------

party_group = app_commands.Group(name="party", description="GM: manage the party", guild_only=True)
enemy_group = app_commands.Group(name="enemy", description="GM: manage enemies", guild_only=True)


@party_group.command(name="add", description="Add a party member (or update their max HP)")
@gm_only
async def party_add(interaction: discord.Interaction, name: str, max_hp: app_commands.Range[int, 1]):
    party = board(interaction.guild_id)["party"]
    key = find(party, name) or name.strip()
    party[key] = {"hp": max_hp, "max": max_hp}
    save_state()
    await interaction.response.send_message(f"⚔️ **{key}** joins the party with {max_hp} HP.")


@party_group.command(name="remove", description="Remove a party member")
@app_commands.autocomplete(name=party_ac)
@gm_only
async def party_remove(interaction: discord.Interaction, name: str):
    party = board(interaction.guild_id)["party"]
    key = find(party, name)
    if not key:
        await interaction.response.send_message(f"'{name}' isn't in the party.", ephemeral=True)
        return
    del party[key]
    save_state()
    await interaction.response.send_message(f"👋 **{key}** leaves the party.")


@enemy_group.command(name="add", description="Spawn an enemy (boss or add)")
@app_commands.describe(heal_party="Also fully heal the party, like the old !startboss")
@gm_only
async def enemy_add(interaction: discord.Interaction, name: str, hp: app_commands.Range[int, 1], heal_party: bool = False):
    b = board(interaction.guild_id)
    key = find(b["enemies"], name) or name.strip()
    b["enemies"][key] = {"hp": hp, "max": hp}
    if heal_party:
        for entry in b["party"].values():
            entry["hp"] = entry["max"]
    save_state()
    await interaction.response.send_message(f"🚨 **{key}** appears with {hp} HP!")


@enemy_group.command(name="remove", description="Remove one enemy")
@app_commands.autocomplete(name=enemy_ac)
@gm_only
async def enemy_remove(interaction: discord.Interaction, name: str):
    enemies = board(interaction.guild_id)["enemies"]
    key = find(enemies, name)
    if not key:
        await interaction.response.send_message(f"'{name}' isn't an active enemy.", ephemeral=True)
        return
    del enemies[key]
    save_state()
    await interaction.response.send_message(f"🧹 **{key}** has been removed.")


@enemy_group.command(name="clear", description="Remove all enemies")
@gm_only
async def enemy_clear(interaction: discord.Interaction):
    board(interaction.guild_id)["enemies"].clear()
    save_state()
    await interaction.response.send_message("🧹 All enemies cleared from the board.")


bot.tree.add_command(party_group)
bot.tree.add_command(enemy_group)


@bot.tree.command(name="hit", description="GM: deal unavoidable damage (boss mechanics)")
@app_commands.describe(target="A party member, or 'All'", amount="Damage dealt", mechanic="Name of the mechanic")
@app_commands.autocomplete(target=party_ac)
@app_commands.guild_only()
@gm_only
async def hit(interaction: discord.Interaction, target: str, amount: app_commands.Range[int, 1], mechanic: str = "Auto-Attack"):
    party = board(interaction.guild_id)["party"]
    embed = discord.Embed(title=f"💥 {mechanic}", color=discord.Color.orange())

    if target.lower() == "all":
        for name in party:
            damage(party, name, amount)
        embed.description = f"The entire party takes **{amount}** damage!"
    else:
        key = find(party, target)
        if not key:
            await interaction.response.send_message(f"'{target}' isn't in the party (or use 'All').", ephemeral=True)
            return
        down = damage(party, key, amount)
        embed.description = f"**{key}** takes **{amount}** damage!" + (" 💀 Knocked out!" if down else "")

    save_state()
    await interaction.response.send_message(embeds=[embed, status_embed(board(interaction.guild_id))])


@bot.tree.command(name="reset", description="GM: fully heal the party and clear all enemies")
@app_commands.guild_only()
@gm_only
async def reset(interaction: discord.Interaction):
    b = board(interaction.guild_id)
    for entry in b["party"].values():
        entry["hp"] = entry["max"]
    b["enemies"].clear()
    save_state()
    await interaction.response.send_message("✨ The party rests and recovers. The board is clear.", embed=status_embed(b))


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set the DISCORD_TOKEN environment variable first.")
    keep_alive()
    bot.run(token)
