# CharaRP
A custom Discord bot for FFXIV-style roleplay encounters, made for me and my wife.

It tracks party and enemy HP, rolls dice, and handles d100 attacks. State is saved to `data.json`, so a restart doesn't wipe the fight.

## Setup
1. `pip install -r DiscordBot/requirements.txt`
2. Set the `DISCORD_TOKEN` environment variable to your bot token.
3. Run `python DiscordBot/DiscordBot.py`

When inviting the bot, include the `applications.commands` scope so slash commands show up.

## Commands

**Everyone**
- `/roll [dice] [modifier] [mode]` rolls dice like `d20` or `2d6`, with optional advantage/disadvantage on a single d20
- `/attack <attacker> [target]` rolls a d100 (a natural 100 does double damage). Target is optional when there's only one enemy
- `/heal <target> <amount>` restores HP
- `/status` shows party and enemy HP

**GM (needs the Manage Server permission)**
- `/party add <name> <max_hp>` / `/party remove <name>`
- `/enemy add <name> <hp> [heal_party]` / `/enemy remove <name>` / `/enemy clear`
- `/hit <target|All> <amount> [mechanic]` deals unavoidable damage
- `/reset` fully heals the party and clears all enemies
