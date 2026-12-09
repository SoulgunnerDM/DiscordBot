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
- `/init roll <name> [modifier]` rolls d20 initiative for a party member or enemy
- `/init show` shows the turn order
- `/effect add <target> <effect> [rounds]` puts a status effect or buff on someone (`rounds` 0 = until removed)
- `/effect remove <target> <effect>` removes one
- **End turn** button under each turn message. Anyone can end a party member's turn; only the GM can end an enemy's

**GM (needs the Manage Server permission)**
- `/party add <name> <max_hp>` / `/party remove <name>`
- `/enemy add <name> <hp> [heal_party]` / `/enemy remove <name>` / `/enemy clear`
- `/hit <target|All> <amount> [mechanic]` deals unavoidable damage
- `/reset` fully heals the party, clears all enemies, and ends combat
- `/init set <name> <value>` sets someone's initiative manually
- `/init start` begins combat, `/init next` passes the turn, `/init end` clears it
- `/init remove <name>` takes someone out of the order

Timed effects count down at the end of the afflicted character's own turn, and the bot announces when one wears off. Effects show in `/status` and `/init show`.

Defeated enemies, removed characters, and knocked-out party members are handled automatically: defeated or removed ones leave the turn order, and KO'd party members are skipped (shown with 💀).
