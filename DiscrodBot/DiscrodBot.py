import discord
from discord.ext import commands
import random

# Setup bot with command prefix '!'
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

# Game State Data Structures
party_hp = {
    "Tank": 400,
    "DPS1": 300,
    "DPS2": 300,
    "Healer": 250
}
max_party_hp = party_hp.copy()

boss_hp = 0
boss_max_hp = 0
boss_name = "Active Boss"

@bot.event
async def on_ready():
    print(f'FFXIV RP Bot is online as {bot.user}')

# --- PLAYER COMMANDS ---

@bot.command(name='attack')
async def player_attack(ctx, player_role: str):
    """Allows a player to attack the boss. Usage: !attack Tank"""
    global boss_hp
    
    # Normalize input
    player_role = player_role.capitalize()
    if player_role not in party_hp:
        await ctx.send("Invalid role! Choose Tank, DPS1, DPS2, or Healer.")
        return
        
    if boss_hp <= 0:
        await ctx.send("There is no active boss to attack!")
        return

    # Roll d100 for guaranteed hit damage
    damage = random.randint(1, 100)
    boss_hp -= damage
    if boss_hp < 0:
        boss_hp = 0

    embed = discord.Embed(title=f"⚔️ {player_role} Attacks!", color=discord.Color.red())
    embed.add_field(name="Damage Rolled", value=f"🎲 **{damage}** (d100)", inline=False)
    embed.add_field(name=f"{boss_name} HP Remaining", value=f"❤️ {boss_hp}/{boss_max_hp}", inline=False)
    
    if boss_hp == 0:
        embed.description = f"🎉 **{boss_name} has been defeated!** Victory Fanfare intensifies! 🎉"
        
    await ctx.send(embed=embed)

@bot.command(name='status')
async def check_status(ctx):
    """Displays current HP of the party and the boss."""
    embed = discord.Embed(title="🛡️ Encounter Status 🛡️", color=discord.Color.blue())
    
    # Party Status
    party_text = ""
    for role, hp in party_hp.items():
        party_text += f"**{role}:** {hp}/{max_party_hp[role]} HP\n"
    embed.add_field(name="✨ Party Status", value=party_text, inline=False)
    
    # Boss Status
    if boss_hp > 0:
        embed.add_field(name=f"😈 {boss_name}", value=f"{boss_hp}/{boss_max_hp} HP", inline=False)
    else:
        embed.add_field(name="😈 Boss", value="No active encounter.", inline=False)
        
    await ctx.send(embed=embed)

# --- GM ONLY COMMANDS ---

@bot.command(name='startboss')
async def start_boss(ctx, name: str, hp: int):
    """GM Command to spawn a boss. Usage: !startboss Ifrit 2000"""
    global boss_hp, boss_max_hp, boss_name
    boss_name = name
    boss_max_hp = hp
    boss_hp = hp
    
    # Reset party HP for a fresh fight
    global party_hp
    party_hp = max_party_hp.copy()
    
    await ctx.send(f"🚨 **AN ENEMY DRAWES NEAR!** {boss_name} has appeared with {boss_max_hp} HP! 🚨")

@bot.command(name='bossdmg')
async def boss_damage(ctx, target: str, amount: int, mechanic_name: str = "Auto-Attack"):
    """GM Command to deal fixed damage. Usage: !bossdmg Tank 30 [Tankbuster] or !bossdmg All 50 [Raidwide]"""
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
        await ctx.send("Target must be a specific role (Tank, DPS1, etc.) or 'All'.")
        return

    await ctx.send(embed=embed)
    # Automatically show updated status after damage taken
    await check_status(ctx)

@bot.command(name='heal')
async def heal_player(ctx, target: str, amount: int):
    """Allows healers to restore HP. Usage: !heal Tank 80"""
    global party_hp
    target = target.capitalize()
    
    if target in party_hp:
        party_hp[target] = min(max_party_hp[target], party_hp[target] + amount)
        await ctx.send(f"💚 **{target}** was healed for {amount} HP! (Current: {party_hp[target]}/{max_party_hp[target]})")
    else:
        await ctx.send("Invalid target role.")

# Run the bot
bot.run('REMOVED_DISCORD_TOKEN')
