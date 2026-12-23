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


NUMBERED_RE = re.compile(r"^(.*\S)\s+(\d+)$")


def base_name(name):
    """'Goblin 3' -> 'Goblin'. Names without a trailing number are returned as-is."""
    m = NUMBERED_RE.match(name)
    return m.group(1) if m else name


def next_number(enemies, base):
    """The next free number for numbered copies of `base` (Goblin 1, Goblin 2, ...)."""
    used = [int(m.group(2)) for n in enemies if (m := NUMBERED_RE.match(n)) and m.group(1).lower() == base.lower()]
    return max(used, default=0) + 1


def kind_of(entry):
    """'boss' or 'add'. Enemies saved before kinds existed count as bosses."""
    return entry.get("kind", "boss")


def resolve_enemies(enemies, text):
    """Turn 'Goblin 1, Goblin 2' (or a group like 'Goblin', or Boss / Adds / All)
    into enemy names. Returns (ordered unique names, tokens that matched nothing)."""
    found, missing = [], []

    def add(names):
        found.extend(n for n in names if n not in found)

    for token in (t.strip() for t in (text or "all").split(",")):
        if not token:
            continue
        low = token.lower()
        exact = find(enemies, token)
        if exact:
            add([exact])
        elif low == "all":
            add(list(enemies))
        elif low in ("boss", "bosses"):
            add([n for n, e in enemies.items() if kind_of(e) == "boss"])
        elif low in ("add", "adds"):
            add([n for n, e in enemies.items() if kind_of(e) == "add"])
        else:
            group = [n for n in enemies if base_name(n).lower() == low]
            if group:
                add(group)
            else:
                missing.append(token)
    return found, missing


def roll_d100():
    """Returns (rolled, damage, is_crit). A natural 100 doubles damage."""
    rolled = random.randint(1, 100)
    crit = rolled == 100
    return rolled, rolled * 2 if crit else rolled, crit


def hp_line(entry):
    return f"{entry['hp']}/{entry['max']} HP"


def damage(group, key, amount):
    """Subtract HP, floor at 0. Returns True if that took them to 0."""
    group[key]["hp"] = max(0, group[key]["hp"] - amount)
    return group[key]["hp"] == 0


# --- Initiative helpers -----------------------------------------------------
# init = {"order": [{"name", "init"}, ...] sorted high to low, "turn": index into
# order, "round": int, "active": bool}


def new_initiative():
    return {"order": [], "turn": 0, "round": 0, "active": False}


def init_state(b):
    return b.setdefault("initiative", new_initiative())


def init_index(init, name):
    for i, e in enumerate(init["order"]):
        if e["name"] == name:
            return i
    return None


def init_insert(init, name, value):
    """Insert in sorted position (after anyone with an equal value)."""
    order = init["order"]
    i = len(order)
    while i > 0 and order[i - 1]["init"] < value:
        i -= 1
    order.insert(i, {"name": name, "init": value})
    # Inserted at or before the current turn: shift so the same person stays current.
    if init["active"] and i <= init["turn"]:
        init["turn"] += 1


def init_remove(init, name):
    i = init_index(init, name)
    if i is None:
        return False
    del init["order"][i]
    if not init["order"]:
        init.update(new_initiative())  # nobody left, combat is over
    elif init["active"]:
        if i < init["turn"]:
            init["turn"] -= 1
        elif i == init["turn"] and init["turn"] >= len(init["order"]):
            init["turn"] = 0
            init["round"] += 1
    return True


def forget(b, name):
    """Drop someone from initiative (defeated, removed from the party, etc.)."""
    init_remove(init_state(b), name)


def is_down(b, name):
    return name in b["party"] and b["party"][name]["hp"] == 0


def effects_text(entry):
    fx = entry.get("effects") if entry else None
    if not fx:
        return ""
    return " · 🌀 " + ", ".join(f"{name} ({rounds})" if rounds else name for name, rounds in fx.items())


def tick_effects(b, name):
    """End of this combatant's turn: count their timed effects down. Returns notes."""
    entry = b["party"].get(name) or b["enemies"].get(name)
    notes = []
    for eff, rounds in list((entry or {}).get("effects", {}).items()):
        if rounds > 0:  # 0 means "until removed"
            if rounds == 1:
                del entry["effects"][eff]
                notes.append(f"🌀 **{name}**'s **{eff}** wore off.")
            else:
                entry["effects"][eff] = rounds - 1
    return notes


def init_advance(b):
    """End the current turn and move to the next, skipping knocked-out party
    members. Returns notes about effects that wore off."""
    init = init_state(b)
    n = len(init["order"])
    notes = []
    if 0 <= init["turn"] < n:
        notes = tick_effects(b, init["order"][init["turn"]]["name"])
    for _ in range(n):
        init["turn"] += 1
        if init["turn"] >= n:
            init["turn"] = 0
            init["round"] += 1
        if not is_down(b, init["order"][init["turn"]]["name"]):
            break
    return notes


def init_embed(b):
    init = init_state(b)
    if init["active"]:
        title = f"⏱️ Initiative · Round {init['round']}"
    else:
        title = "⏱️ Initiative (not started)"
    embed = discord.Embed(title=title, color=discord.Color.teal())
    if not init["order"]:
        embed.description = "*Nobody has rolled yet. Use `/init roll`.*"
        return embed
    lines = []
    for i, e in enumerate(init["order"]):
        name = e["name"]
        entry = b["party"].get(name) or b["enemies"].get(name)
        marker = "▶️" if init["active"] and i == init["turn"] else "▫️"
        if name in b["party"]:
            side = "✨"
        else:
            side = "👑" if entry and kind_of(entry) == "boss" else "👾"
        down = "💀 " if is_down(b, name) else ""
        hp = f" · {hp_line(entry)}{effects_text(entry)}" if entry else ""
        lines.append(f"{marker} **{e['init']}** {down}{side} {name}{hp}")
    embed.description = "\n".join(lines)
    return embed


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


def suggest_list(options, current):
    """Autocomplete for comma-separated fields: complete only the last item."""
    head, comma, tail = current.rpartition(",")
    prefix = f"{head.strip()}, " if comma else ""
    tail = tail.strip().lower()
    values = [prefix + o for o in options if tail in o.lower()]
    return [app_commands.Choice(name=v, value=v) for v in values if len(v) <= 100][:25]


async def enemy_list_ac(interaction: discord.Interaction, current: str):
    enemies = board(interaction.guild_id)["enemies"]
    groups = sorted({base_name(n) for n in enemies if base_name(n) != n})
    return suggest_list(["All", "Boss", "Adds", *groups, *enemies], current)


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
        forget(b, key)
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
    party = "\n".join(f"**{n}:** {hp_line(e)}{effects_text(e)}" for n, e in b["party"].items()) or "*Nobody yet. Use `/party add`.*"
    embed.add_field(name="✨ Party", value=party, inline=False)
    for kind, title in (("boss", "👑 Boss"), ("add", "👾 Adds")):
        group = [(n, e) for n, e in b["enemies"].items() if kind_of(e) == kind]
        if group:
            text = "\n".join(f"**{n}:** {hp_line(e)}{effects_text(e)}" for n, e in group)
            embed.add_field(name=title, value=text if len(text) <= 1024 else text[:1020] + "…", inline=False)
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
    forget(board(interaction.guild_id), key)
    save_state()
    await interaction.response.send_message(f"👋 **{key}** leaves the party.")


@enemy_group.command(name="add", description="Spawn an enemy (boss or add), or several at once")
@app_commands.describe(
    hp="HP for each enemy",
    count="How many to spawn. More than 1 numbers them: Goblin 1, Goblin 2, ...",
    kind="Boss or Add. Default: a single enemy is a Boss, several at once are Adds",
    heal_party="Also fully heal the party, like the old !startboss",
)
@app_commands.choices(kind=[
    app_commands.Choice(name="Boss", value="boss"),
    app_commands.Choice(name="Add", value="add"),
])
@gm_only
async def enemy_add(
    interaction: discord.Interaction,
    name: str,
    hp: app_commands.Range[int, 1],
    count: app_commands.Range[int, 1, 25] = 1,
    kind: str | None = None,
    heal_party: bool = False,
):
    kind = kind or ("boss" if count == 1 else "add")
    b = board(interaction.guild_id)
    if count == 1:
        keys = [find(b["enemies"], name) or name.strip()]
    else:
        base = name.strip()
        start = next_number(b["enemies"], base)
        keys = [f"{base} {n}" for n in range(start, start + count)]
    for key in keys:
        b["enemies"][key] = {"hp": hp, "max": hp, "kind": kind}
    if heal_party:
        for entry in b["party"].values():
            entry["hp"] = entry["max"]
    save_state()
    label = "boss" if kind == "boss" else "add"
    if count == 1:
        msg = f"🚨 **{keys[0]}** appears with {hp} HP! *({label})*"
    else:
        msg = f"🚨 **{count} {label}s** appear with {hp} HP each: {', '.join(keys)}"
    await interaction.response.send_message(msg)


async def resolve_or_complain(interaction, text):
    """Resolve a comma-separated enemy list. On a problem, tell the GM and return None."""
    enemies = board(interaction.guild_id)["enemies"]
    if not enemies:
        await interaction.response.send_message("There are no enemies on the board.", ephemeral=True)
        return None
    names, missing = resolve_enemies(enemies, text)
    if missing:
        await interaction.response.send_message(
            f"Couldn't find: {', '.join(missing)}. Separate names with commas, e.g. `Goblin 1, Goblin 2`.", ephemeral=True
        )
        return None
    if not names:
        await interaction.response.send_message("That doesn't match any enemies right now.", ephemeral=True)
        return None
    return names


@enemy_group.command(name="attack", description="GM: enemies attack. List several, a group (Goblin), Boss, Adds, or All")
@app_commands.describe(
    attackers="Comma-separated: Goblin 1, Goblin 2. Or a group (Goblin), Boss, Adds, All (default)",
    target="Party member to hit. Leave empty and each attacker picks a random conscious party member",
)
@app_commands.autocomplete(attackers=enemy_list_ac, target=party_ac)
@gm_only
async def enemy_attack(interaction: discord.Interaction, attackers: str = "All", target: str | None = None):
    b = board(interaction.guild_id)
    attackers = await resolve_or_complain(interaction, attackers)
    if attackers is None:
        return

    fixed = None
    if target:
        fixed = find(b["party"], target)
        if not fixed:
            await interaction.response.send_message(f"'{target}' isn't in the party.", ephemeral=True)
            return
    elif not any(e["hp"] > 0 for e in b["party"].values()):
        await interaction.response.send_message("Nobody in the party is left standing to hit.", ephemeral=True)
        return

    lines, total = [], 0
    for atk in attackers:
        standing = [n for n, e in b["party"].items() if e["hp"] > 0]
        tgt = fixed or (random.choice(standing) if standing else None)
        if tgt is None:
            lines.append(f"**{atk}** → *no one left to hit*")
            continue
        if b["party"][tgt]["hp"] == 0:
            lines.append(f"**{atk}** → **{tgt}** *(already down)*")
            continue
        rolled, dmg, crit = roll_d100()
        down = damage(b["party"], tgt, dmg)
        total += dmg
        hit = f"🎲 {rolled}" + (f" 💥 **CRIT** ×2 = **{dmg}**" if crit else "")
        result = "💀 **knocked out!**" if down else f"❤️ {hp_line(b['party'][tgt])}"
        lines.append(f"**{atk}** → **{tgt}**: {hit} · {result}")

    save_state()
    who = attackers[0] if len(attackers) == 1 else f"{len(attackers)} enemies"
    embed = discord.Embed(title=f"👹 {who} attack!", description="\n".join(lines), color=discord.Color.red())
    embed.set_footer(text=f"Total damage dealt: {total}")
    await interaction.response.send_message(embed=embed)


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
    forget(board(interaction.guild_id), key)
    save_state()
    await interaction.response.send_message(f"🧹 **{key}** has been removed.")


@enemy_group.command(name="clear", description="Remove all enemies, or just the adds or just the boss")
@app_commands.describe(which="What to clear (default: everything)")
@app_commands.choices(which=[
    app_commands.Choice(name="Everything", value="all"),
    app_commands.Choice(name="Adds only", value="add"),
    app_commands.Choice(name="Boss only", value="boss"),
])
@gm_only
async def enemy_clear(interaction: discord.Interaction, which: str = "all"):
    b = board(interaction.guild_id)
    gone = [n for n, e in b["enemies"].items() if which == "all" or kind_of(e) == which]
    for name in gone:
        del b["enemies"][name]
        forget(b, name)
    save_state()
    what = {"all": "All enemies", "add": "All adds", "boss": "The boss"}[which]
    await interaction.response.send_message(f"🧹 {what} cleared from the board ({len(gone)} removed).")


@enemy_group.command(name="damage", description="GM: deal flat damage to enemies with no roll")
@app_commands.describe(
    targets="Comma-separated: Goblin 1, Goblin 2. Or a group (Goblin), Boss, Adds, All",
    amount="Damage dealt to each target",
)
@app_commands.autocomplete(targets=enemy_list_ac)
@gm_only
async def enemy_damage(interaction: discord.Interaction, targets: str, amount: app_commands.Range[int, 1]):
    b = board(interaction.guild_id)
    names = await resolve_or_complain(interaction, targets)
    if names is None:
        return
    lines = []
    for name in names:
        if damage(b["enemies"], name, amount):
            lines.append(f"**{name}** takes {amount} · 🎉 **defeated!**")
            del b["enemies"][name]
            forget(b, name)
        else:
            lines.append(f"**{name}** takes {amount} · ❤️ {hp_line(b['enemies'][name])}")
    save_state()
    embed = discord.Embed(title=f"💥 {amount} damage", description="\n".join(lines), color=discord.Color.red())
    await interaction.response.send_message(embed=embed)


@enemy_group.command(name="heal", description="GM: an enemy heals its allies. Rolls a d100 unless you give an amount")
@app_commands.describe(
    targets="Who gets healed: Goblin 1, Goblin 2, a group (Goblin), Boss, Adds, All",
    healer="The enemy doing the healing (shown in the message)",
    amount="Flat amount for each target. Leave empty to roll a d100 once for the whole cast",
)
@app_commands.autocomplete(targets=enemy_list_ac, healer=enemy_ac)
@gm_only
async def enemy_heal(interaction: discord.Interaction, targets: str, healer: str | None = None, amount: int | None = None):
    b = board(interaction.guild_id)
    if amount is not None and amount < 1:
        await interaction.response.send_message("The amount has to be at least 1.", ephemeral=True)
        return
    who = None
    if healer:
        who = find(b["enemies"], healer)
        if not who:
            await interaction.response.send_message(f"'{healer}' isn't an active enemy.", ephemeral=True)
            return
    names = await resolve_or_complain(interaction, targets)
    if names is None:
        return

    rolled = None
    if amount is None:
        rolled, amount, _ = roll_d100()  # no crit doubling for heals
        amount = rolled
    lines = []
    for name in names:
        entry = b["enemies"][name]
        before = entry["hp"]
        entry["hp"] = min(entry["max"], entry["hp"] + amount)
        gained = entry["hp"] - before
        lines.append(f"**{name}** +{gained} · ❤️ {hp_line(entry)}" if gained else f"**{name}** is already at full health")
    save_state()
    title = f"💚 {who} heals!" if who else "💚 Enemies are healed!"
    roll_note = f"🎲 Rolled **{rolled}**\n" if rolled is not None else ""
    embed = discord.Embed(title=title, description=roll_note + "\n".join(lines), color=discord.Color.green())
    await interaction.response.send_message(embed=embed)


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
        entry.pop("effects", None)
    b["enemies"].clear()
    b["initiative"] = new_initiative()
    save_state()
    await interaction.response.send_message("✨ The party rests and recovers. The board is clear.", embed=status_embed(b))


# --- Initiative tracker -----------------------------------------------------

init_group = app_commands.Group(name="init", description="Initiative tracker", guild_only=True)


class EndTurnView(discord.ui.View):
    """The 'End turn' button under each turn announcement."""

    def __init__(self, guild_id, name, round_number):
        super().__init__(timeout=None)
        self.guild_id, self.name, self.round_number = guild_id, name, round_number

    @discord.ui.button(label="End turn", style=discord.ButtonStyle.primary, emoji="➡️")
    async def end_turn(self, interaction: discord.Interaction, button: discord.ui.Button):
        b = board(self.guild_id)
        init = init_state(b)
        order = init["order"]
        still_current = (
            init["active"] and 0 <= init["turn"] < len(order)
            and order[init["turn"]]["name"] == self.name and init["round"] == self.round_number
        )
        if not still_current:
            await interaction.response.send_message("That turn is already over.", ephemeral=True)
            return
        # Party members' turns: anyone can end them. Enemy turns: GM only.
        if self.name not in b["party"] and not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Only the GM can end an enemy's turn.", ephemeral=True)
            return

        notes = init_advance(b)
        save_state()
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(**turn_payload(b, self.guild_id, "➡️ **{who}**, you're up!", notes))


def turn_payload(b, guild_id, text, notes=()):
    """Message, turn-order embed, and End turn button for the current turn."""
    init = init_state(b)
    who = init["order"][init["turn"]]["name"]
    content = text.format(who=who)
    if notes:
        content += "\n" + "\n".join(notes)
    return {"content": content, "embed": init_embed(b), "view": EndTurnView(guild_id, who, init["round"])}


async def init_names_ac(interaction: discord.Interaction, current: str):
    return suggest([e["name"] for e in init_state(board(interaction.guild_id))["order"]], current)


async def add_to_initiative(interaction, name, value, rolled=None):
    """Shared by /init roll and /init set."""
    b = board(interaction.guild_id)
    key = find(b["party"], name) or find(b["enemies"], name)
    if not key:
        await interaction.response.send_message(f"'{name}' isn't in the party or enemy list.", ephemeral=True)
        return
    init = init_state(b)
    if init_index(init, key) is not None:
        await interaction.response.send_message(
            f"**{key}** already has initiative. The GM can `/init remove` them first to redo it.", ephemeral=True
        )
        return
    init_insert(init, key, value)
    save_state()
    if rolled is None:
        await interaction.response.send_message(f"⏱️ **{key}** is set to initiative **{value}**.")
    else:
        await interaction.response.send_message(f"⏱️ **{key}** rolls initiative: 🎲 {rolled} → **{value}**")


@init_group.command(name="roll", description="Roll initiative (d20 + modifier) for a party member or enemy")
@app_commands.describe(name="Who is rolling", modifier="Number added to the d20")
@app_commands.autocomplete(name=anyone_ac)
async def init_roll(interaction: discord.Interaction, name: str, modifier: int = 0):
    d20 = random.randint(1, 20)
    await add_to_initiative(interaction, name, d20 + modifier, rolled=f"{d20}{modifier:+d}" if modifier else str(d20))


@init_group.command(name="enemies", description="GM: roll initiative for every enemy that doesn't have one yet")
@app_commands.describe(
    modifier="Number added to each d20",
    grouped="One roll per group, so all Goblin N share the same initiative",
)
@gm_only
async def init_enemies(interaction: discord.Interaction, modifier: int = 0, grouped: bool = False):
    b = board(interaction.guild_id)
    init = init_state(b)
    pending = [n for n in b["enemies"] if init_index(init, n) is None]
    if not pending:
        await interaction.response.send_message("Every enemy already has initiative (or there are none).", ephemeral=True)
        return

    group_rolls, lines = {}, []
    for name in pending:
        key = base_name(name).lower() if grouped else name
        if key not in group_rolls:
            group_rolls[key] = random.randint(1, 20)
        d20 = group_rolls[key]
        init_insert(init, name, d20 + modifier)
        lines.append(f"**{name}**: 🎲 {d20}{modifier:+d} → **{d20 + modifier}**" if modifier else f"**{name}**: 🎲 {d20}")

    save_state()
    embed = discord.Embed(title="⏱️ Enemy initiative", description="\n".join(lines), color=discord.Color.teal())
    await interaction.response.send_message(embed=embed)


@init_group.command(name="set", description="GM: set someone's initiative to a specific number")
@app_commands.autocomplete(name=anyone_ac)
@gm_only
async def init_set(interaction: discord.Interaction, name: str, value: int):
    await add_to_initiative(interaction, name, value)


@init_group.command(name="start", description="GM: begin combat with everyone who has rolled")
@gm_only
async def init_start(interaction: discord.Interaction):
    b = board(interaction.guild_id)
    init = init_state(b)
    if not init["order"]:
        await interaction.response.send_message("Nobody has rolled initiative yet.", ephemeral=True)
        return
    init.update(active=True, turn=-1, round=1)
    init_advance(b)
    save_state()
    await interaction.response.send_message(**turn_payload(b, interaction.guild_id, "⚔️ **Combat begins!** **{who}** goes first."))


@init_group.command(name="next", description="GM: end the current turn and move to the next")
@gm_only
async def init_next(interaction: discord.Interaction):
    b = board(interaction.guild_id)
    init = init_state(b)
    if not init["active"]:
        await interaction.response.send_message("Combat hasn't started. Use `/init start`.", ephemeral=True)
        return
    notes = init_advance(b)
    save_state()
    await interaction.response.send_message(**turn_payload(b, interaction.guild_id, "➡️ **{who}**, you're up!", notes))


@init_group.command(name="show", description="Show the turn order")
async def init_show(interaction: discord.Interaction):
    await interaction.response.send_message(embed=init_embed(board(interaction.guild_id)))


@init_group.command(name="remove", description="GM: take someone out of the turn order")
@app_commands.autocomplete(name=init_names_ac)
@gm_only
async def init_remove_cmd(interaction: discord.Interaction, name: str):
    b = board(interaction.guild_id)
    init = init_state(b)
    i = next((i for i, e in enumerate(init["order"]) if e["name"].lower() == name.strip().lower()), None)
    if i is None:
        await interaction.response.send_message(f"'{name}' isn't in the turn order.", ephemeral=True)
        return
    key = init["order"][i]["name"]
    init_remove(init, key)
    save_state()
    await interaction.response.send_message(f"⏱️ **{key}** removed from initiative.", embed=init_embed(b))


@init_group.command(name="end", description="GM: end combat and clear the turn order")
@gm_only
async def init_end(interaction: discord.Interaction):
    b = board(interaction.guild_id)
    b["initiative"] = new_initiative()
    save_state()
    await interaction.response.send_message("🏁 Combat ended. Initiative cleared.")


bot.tree.add_command(init_group)


# --- Status effects ---------------------------------------------------------

effect_group = app_commands.Group(name="effect", description="Status effects and buffs", guild_only=True)


async def effect_ac(interaction: discord.Interaction, current: str):
    """Suggest the effects on whoever was picked as the target."""
    b = board(interaction.guild_id)
    target = getattr(interaction.namespace, "target", None)
    key = (find(b["party"], target) or find(b["enemies"], target)) if target else None
    entry = b["party"].get(key) or b["enemies"].get(key) or {}
    return suggest(entry.get("effects", {}), current)


@effect_group.command(name="add", description="Put a status effect or buff on someone")
@app_commands.describe(
    target="Who it's on",
    effect="Name, like Poison or Regen",
    rounds="Lasts this many of their turns (0 = until removed)",
)
@app_commands.autocomplete(target=anyone_ac)
async def effect_add(interaction: discord.Interaction, target: str, effect: str, rounds: app_commands.Range[int, 0, 99] = 0):
    b = board(interaction.guild_id)
    key = find(b["party"], target) or find(b["enemies"], target)
    if not key:
        await interaction.response.send_message(f"Can't find '{target}'.", ephemeral=True)
        return
    entry = b["party"].get(key) or b["enemies"].get(key)
    effects = entry.setdefault("effects", {})
    name = find(effects, effect) or effect.strip()
    effects[name] = rounds
    save_state()
    length = f"for **{rounds}** of their turns" if rounds else "until removed"
    await interaction.response.send_message(f"🌀 **{key}** is affected by **{name}** {length}.")


@effect_group.command(name="remove", description="Remove a status effect from someone")
@app_commands.autocomplete(target=anyone_ac, effect=effect_ac)
async def effect_remove(interaction: discord.Interaction, target: str, effect: str):
    b = board(interaction.guild_id)
    key = find(b["party"], target) or find(b["enemies"], target)
    entry = (b["party"].get(key) or b["enemies"].get(key)) if key else None
    name = find(entry.get("effects", {}), effect) if entry else None
    if not name:
        await interaction.response.send_message(f"No effect named '{effect}' on '{target}'.", ephemeral=True)
        return
    del entry["effects"][name]
    if not entry["effects"]:
        del entry["effects"]
    save_state()
    await interaction.response.send_message(f"✨ **{name}** has been removed from **{key}**.")


bot.tree.add_command(effect_group)


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set the DISCORD_TOKEN environment variable first.")
    keep_alive()
    bot.run(token)
