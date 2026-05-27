import discord
from discord.ext import commands
import random
import re
import os
from keep_alive import keep_alive

# Setup bot with command prefix '!'
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

# Remove the default help command so we can use our custom one
bot.remove_command('help')

# Game State Data Structures
party_hp = {
    "Nijiro": 300,
    "Mitsuki": 300,
    "Jin": 200,
}
max_party_hp = party_hp.copy()

bosses = {} # Tracks multiple bosses: {"Name": {"hp": 1000, "max_hp": 1000}}
minions = {} # Keeps track of all spawned adds

@bot.event
async def on_ready():
    print(f'FFXIV RP Bot is online as {bot.user}')

# --- PLAYER COMMANDS ---

@bot.command(name='roll')
async def roll_dice(ctx, *args):
    """Roll dice. Examples:
    !roll -> 1d20
    !roll d20
    !roll 2d20
    !roll 3d6+2
    !roll d20 adv
    !roll 1d20 -2
    """
    modifier = 0
    condition = None
    count = 1
    die_size = 20

    # Pattern for NdM with optional modifier, e.g. 3d6+2 or d20-1
    dice_pattern = re.compile(r'^(?:(\d*)d(\d+))([+-]\d+)?$')

    for arg in args:
        a = arg.lower()
        if a in ['adv', 'a', 'advantage']:
            condition = 'adv'
            continue
        if a in ['dis', 'd', 'disadvantage']:
            condition = 'dis'
            continue

        m = dice_pattern.match(a)
        if m:
            raw_count = m.group(1)
            raw_die = m.group(2)
            raw_mod = m.group(3)
            count = int(raw_count) if raw_count not in [None, ''] else 1
            die_size = int(raw_die)
            if raw_mod:
                modifier += int(raw_mod)
            continue

        # Standalone modifier like +3 or -2 or just 3
        try:
            modifier += int(a)
        except ValueError:
            pass

    embed = discord.Embed(color=discord.Color.green())

    # Advantage/Disadvantage logic only applies to single d20 rolls
    if condition and die_size == 20 and count == 1:
        roll1 = random.randint(1, 20)
        roll2 = random.randint(1, 20)
        if condition == 'adv':
            final_roll = max(roll1, roll2)
            roll_text = f"**{final_roll}** *(Rolled {roll1} and {roll2}, kept highest)*"
            embed.title = f"📈 {ctx.author.display_name} rolls with Advantage!"
        else:
            final_roll = min(roll1, roll2)
            roll_text = f"**{final_roll}** *(Rolled {roll1} and {roll2}, kept lowest)*"
            embed.title = f"📉 {ctx.author.display_name} rolls with Disadvantage!"

        total = final_roll + modifier
        if modifier > 0:
            embed.description = f"**Total: {total}** \n(Base: {roll_text} + {modifier})"
        elif modifier < 0:
            embed.description = f"**Total: {total}** \n(Base: {roll_text} {modifier})"
        else:
            embed.description = f"**Total: {total}** \n(Base: {roll_text})"

        # Check for nat 20 / nat 1 on the final kept die
        if final_roll == 20:
            embed.color = discord.Color.gold()
            embed.add_field(name="Result", value="🌟 **NATURAL 20! Critical Success!** 🌟", inline=False)
        elif final_roll == 1:
            embed.color = discord.Color.dark_red()
            embed.add_field(name="Result", value="💀 **NATURAL 1! Critical Failure!** 💀", inline=False)

        await ctx.send(embed=embed)
        return

    # General case: roll N dice of size M and sum them
    rolls = [random.randint(1, die_size) for _ in range(count)]
    subtotal = sum(rolls)
    total = subtotal + modifier

    if count == 1:
        roll_text = f"**{rolls[0]}** (d{die_size})"
        embed.title = f"🎲 {ctx.author.display_name} rolls a d{die_size}!"
    else:
        roll_text = f"**{subtotal}** *(Rolled: {', '.join(str(r) for r in rolls)})* (d{die_size} x{count})"
        embed.title = f"🎲 {ctx.author.display_name} rolls {count}d{die_size}!"

    if modifier > 0:
        embed.description = f"**Total: {total}** \n(Base: {roll_text} + {modifier})"
    elif modifier < 0:
        embed.description = f"**Total: {total}** \n(Base: {roll_text} {modifier})"
    else:
        embed.description = f"**Total: {total}** \n(Base: {roll_text})"

    # If this was a single d20 roll, check for nat 20/1
    if die_size == 20 and count == 1:
        final_roll = rolls[0]
        if final_roll == 20:
            embed.color = discord.Color.gold()
            embed.add_field(name="Result", value="🌟 **NATURAL 20! Critical Success!** 🌟", inline=False)
        elif final_roll == 1:
            embed.color = discord.Color.dark_red()
            embed.add_field(name="Result", value="💀 **NATURAL 1! Critical Failure!** 💀", inline=False)

    await ctx.send(embed=embed)

@bot.command(name='attack')
async def player_attack(ctx, player_name: str, target: str = ""):
    """Allows a player to attack. Usage: !attack Nijiro [TargetName]"""
    global bosses, minions, party_hp
    
    player_name = player_name.capitalize()
    
    if player_name not in party_hp:
        await ctx.send(f"Invalid character name! Please choose from: {', '.join(party_hp.keys())}.")
        return

    # Auto-target logic if no target is specified
    if target == "":
        total_enemies = len(bosses) + len(minions)
        if total_enemies == 0:
            await ctx.send("There are no active enemies to attack! Specify a party member if you intend to friendly fire.")
            return
        elif total_enemies == 1:
            if len(bosses) == 1:
                target = list(bosses.keys())[0]
            else:
                target = list(minions.keys())[0]
        else:
            await ctx.send("There are multiple enemies on the board! Please specify your target. *(Example: `!attack Nijiro Ifrit`)*")
            return
    else:
        target = target.capitalize()

    # Roll d100
    roll = random.randint(1, 100)
    
    # Check for Critical Hit!
    if roll == 100:
        damage = roll * 2
        embed_color = discord.Color.gold()
        roll_text = f"🎲 **{roll}** (d100)\n💥 **CRITICAL DIRECT HIT! Damage Doubled!** (Total: **{damage}**)"
    else:
        damage = roll
        embed_color = discord.Color.red()
        roll_text = f"🎲 **{damage}** (d100)"

    embed = discord.Embed(title=f"⚔️ {player_name} Attacks!", color=embed_color)
    embed.add_field(name="Damage Rolled", value=roll_text, inline=False)

    # TARGET: A Party Member (Friendly Fire)
    if target in party_hp:
        party_hp[target] = max(0, party_hp[target] - damage)
        embed.color = discord.Color.dark_purple()
        embed.title = f"⚠️ Friendly Fire! {player_name} strikes {target}! ⚠️"
        embed.add_field(name=f"{target} HP Remaining", value=f"❤️ {party_hp[target]}/{max_party_hp[target]} HP", inline=False)
        if party_hp[target] <= 0:
            embed.description = f"💀 **{target} has been knocked out by an ally!** 💀"

    # TARGET: A Boss
    elif target in bosses:
        bosses[target]["hp"] -= damage
        if bosses[target]["hp"] <= 0:
            embed.description = f"🎉 **{target} has been defeated!** 🎉"
            del bosses[target]
        else:
            embed.add_field(name=f"{target} HP Remaining", value=f"❤️ {bosses[target]['hp']}/{bosses[target]['max_hp']}", inline=False)
            
    # TARGET: A Minion
    elif target in minions:
        minions[target] -= damage
        if minions[target] <= 0:
            embed.description = f"🎉 **{target} has been destroyed!** 🎉"
            del minions[target]
        else:
            embed.add_field(name=f"{target} HP Remaining", value=f"❤️ {minions[target]}", inline=False)
            
    else:
        await ctx.send(f"Could not find a target named '{target}'. Did you spell it right?")
        return
        
    await ctx.send(embed=embed)

@bot.command(name='reset')
async def reset_party(ctx):
    """Resets only the CURRENT active party members to max HP and clears the board."""
    global party_hp, bosses, minions
    
    # Loop through only the players currently active in the party and match to their max HP
    for player in list(party_hp.keys()):
        party_hp[player] = max_party_hp[player]
    
    # Clear out all enemies completely
    bosses = {}
    minions = {}
    
    await ctx.send("✨ **The party rests and recovers all HP! All enemies have been cleared from the board.** ✨")
    await check_status(ctx)

@bot.command(name='status')
async def check_status(ctx):
    """Displays current HP of the party, bosses, and minions."""
    embed = discord.Embed(title="🛡️ Encounter Status 🛡️", color=discord.Color.blue())
    
    # Party Status
    party_text = ""
    if party_hp:
        for role, hp in party_hp.items():
            party_text += f"**{role}:** {hp}/{max_party_hp[role]} HP\n"
    else:
        party_text = "*No active party members.*"
    embed.add_field(name="✨ Party Status", value=party_text, inline=False)
    
    # Boss Status
    if bosses:
        boss_text = ""
        for b_name, b_data in bosses.items():
            boss_text += f"**{b_name}:** {b_data['hp']}/{b_data['max_hp']} HP\n"
        embed.add_field(name="😈 Active Bosses", value=boss_text, inline=False)
    else:
        embed.add_field(name="😈 Bosses", value="No active bosses.", inline=False)
        
    # Minion Status
    if minions:
        minion_text = ""
        for m_name, m_hp in minions.items():
            minion_text += f"**{m_name}:** {m_hp} HP\n"
        embed.add_field(name="👾 Active Minions", value=minion_text, inline=False)
        
    await ctx.send(embed=embed)

@bot.command(name='help')
async def custom_help(ctx):
    """Displays this custom help menu."""
    embed = discord.Embed(title="📜 RP Combat Manual", description="Here are all the commands you can use in combat:", color=discord.Color.gold())
    
    embed.add_field(name="🛡️ Player Commands", value=(
        "**`!status`**\nShows current health of the party and enemies.\n\n"
        "**`!attack [Name] [Target]`**\nRolls a d100. Target is auto-selected if there's only one enemy. Target can be an enemy or a party member for friendly fire.\n*Example: `!attack Nijiro Jin` or `!attack Mitsuki Garuda`*\n\n"
        "**`!heal [Name] [Amount]`**\nRestores HP to a party member.\n*Example: `!heal Jin 50`*\n\n"
        "**`!roll [Dice] [Modifiers]`**\nRolls dice with optional modifiers and conditions.\n*Examples: `!roll d20 adv`, `!roll 2d6+3`, `!roll d20 -2`*\n\n"
    ), inline=False)
    
    embed.add_field(name="👑 Game Master Commands", value=(
        "**`!startboss [Name] [HP]`**\nSpawns a boss and fully heals the party. Can be used multiple times for multi-boss fights.\n*Example: `!startboss Ifrit 1500`*\n\n"
        "**`!spawnminion [Name] [HP]`**\nSpawns an add.\n*Example: `!spawnminion Bomb 100`*\n\n"
        "**`!clearminions`**\nWipes all active adds from the board.\n\n"
        "**`!bossdmg [Target] [Amount] [Mechanic]`**\nDeals unavoidable damage. Target can be a Character or 'All'.\n*Example: `!bossdmg All 50 Aerial-Blast`*\n\n"
        "**`!addplayer [Name] [MaxHP]`**\nAdds a player to the party database.\n*Example: `!addplayer G-raha 350`*\n\n"
        "**`!removeplayer [Name]`**\nRemoves a player from the party tracking.\n*Example: `!removeplayer Jin`*\n\n"
        "**`!reset`**\nManually restores all party members to max HP and clears all enemies.\n\n"
    ), inline=False)
    
    valid_chars = ', '.join(party_hp.keys()) if party_hp else "None"
    embed.set_footer(text=f"Valid Characters: {valid_chars}")
    
    await ctx.send(embed=embed)

# --- GM ONLY COMMANDS ---

@bot.command(name='addplayer')
async def add_player(ctx, name: str, max_hp: int):
    """GM Command to dynamically add or expand a party member roster."""
    global party_hp, max_party_hp
    name = name.capitalize()
    
    max_party_hp[name] = max_hp
    party_hp[name] = max_hp
    
    await ctx.send(f"⚔️ **A new ally joins the fray!** {name} has been added with {max_hp} Max HP.")
    await check_status(ctx)

@bot.command(name='removeplayer')
async def remove_player(ctx, name: str):
    """GM Command to dismiss or remove a party member."""
    global party_hp, max_party_hp
    name = name.capitalize()
    
    if name in party_hp:
        del party_hp[name]
        if name in max_party_hp:
            del max_party_hp[name]
        await ctx.send(f"👋 **{name} leaves the party.**")
    else:
        await ctx.send(f"Could not find a character named '{name}' in the party tracker.")
    await check_status(ctx)

@bot.command(name='startboss')
async def start_boss(ctx, name: str, hp: int):
    """GM Command to spawn a boss."""
    global bosses, party_hp
    name = name.capitalize()
    bosses[name] = {"hp": hp, "max_hp": hp}
    
    # Reset party HP for a fresh fight
    party_hp = max_party_hp.copy()
    
    await ctx.send(f"🚨 **AN ENEMY DRAWS NEAR!** {name} has appeared with {hp} HP! 🚨")

@bot.command(name='spawnminion')
async def spawn_minion(ctx, name: str, hp: int):
    """Spawns a new minion."""
    name = name.capitalize()
    minions[name] = hp
    await ctx.send(f"👾 **An add has spawned!** {name} appears with {hp} HP!")

@bot.command(name='clearminions')
async def clear_minions(ctx):
    """Removes all active minions from the tracker."""
    global minions
    minions = {}
    await ctx.send("🧹 **All minions have been cleared from the battlefield!**")

@bot.command(name='bossdmg')
async def boss_damage(ctx, target: str, amount: int, mechanic_name: str = "Auto-Attack"):
    """GM Command to deal fixed damage."""
    global party_hp
    target = target.capitalize()
    
    embed = discord.Embed(title=f"💥 Boss Mechanic: {mechanic_name}", color=discord.Color.orange())
    
    if target == "All":
        for role in party_hp:
            party_hp[role] = max(0, party_hp[role] - amount)
        embed.description = f"The boss hits the entire party for **{amount}** damage!"
    elif target in party_hp:
        party_hp[target] = max(0, party_hp[target] - amount)
        embed.description = f"The boss strikes **{target}** for **{amount}** damage!"
    else:
        await ctx.send(f"Target must be a specific character ({', '.join(party_hp.keys())}) or 'All'.")
        return

    await ctx.send(embed=embed)
    await check_status(ctx)

@bot.command(name='heal')
async def heal_player(ctx, target: str, amount: int):
    """Allows healers to restore HP."""
    global party_hp, max_party_hp
    target = target.capitalize()
    
    if target in party_hp:
        party_hp[target] = min(max_party_hp[target], party_hp[target] + amount)
        await ctx.send(f"💚 **{target}** was healed for {amount} HP! (Current: {party_hp[target]}/{max_party_hp[target]})")
    else:
        await ctx.send(f"Invalid target. Please choose from: {', '.join(party_hp.keys())}.")

# Run
keep_alive()
bot.run(os.environ.get('DISCORD_TOKEN'))