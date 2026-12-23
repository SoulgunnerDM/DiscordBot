# CharaRP

A Discord bot for running FFXIV-style roleplay combat encounters, built with Python and [discord.py](https://discordpy.readthedocs.io/). It started as a small project for me and my wife, and grew into a full encounter tracker.

## Features

- **Slash commands with autocomplete** for characters, enemies, and effects
- **HP tracking** for a party and any number of enemies, with d100 attacks (a natural 100 deals double damage), healing, and friendly fire
- **Dice roller** supporting `d20`, `2d6`, modifiers, and advantage/disadvantage
- **Initiative tracker** with turn order, round counting, and an **End turn** button on each turn message
- **Status effects** with optional durations that count down on the afflicted character's own turn
- **GM controls** restricted to members with the Manage Server permission
- **Persistent state** saved to `data.json` (written atomically), kept separately for each Discord server

## Tech notes

- Single-file bot (`DiscordBot/DiscordBot.py`) using `discord.app_commands` groups, autocomplete, and persistent `discord.ui.View` buttons
- Combat state is plain JSON, with defeated or removed combatants dropped from the turn order automatically and knocked-out party members skipped
- A tiny Flask server (`keep_alive.py`) lets a free host's health check keep the bot awake

## Setup

1. Create a bot in the [Discord Developer Portal](https://discord.com/developers/applications) and copy its token.
2. Install dependencies: `pip install -r DiscordBot/requirements.txt`
3. Set the token as an environment variable. **Never commit it to the repo.**
   - macOS/Linux: `export DISCORD_TOKEN="your-token"`
   - Windows (PowerShell): `$env:DISCORD_TOKEN="your-token"`
4. Run it: `python DiscordBot/DiscordBot.py`
5. Invite the bot with the `bot` and `applications.commands` scopes so slash commands show up.

## Commands

**Everyone**
- `/roll [dice] [modifier] [mode]` rolls dice like `d20` or `2d6`, with optional advantage/disadvantage on a single d20
- `/attack <attacker> [target]` rolls a d100. Target is optional when there's only one enemy
- `/heal <target> <amount>` restores HP
- `/status` shows party and enemy HP
- `/init roll <name> [modifier]` rolls d20 initiative for a party member or enemy
- `/init show` shows the turn order
- `/effect add <target> <effect> [rounds]` adds a status effect (`rounds` 0 = until removed)
- `/effect remove <target> <effect>` removes one

**GM (needs Manage Server)**
- `/party add <name> <max_hp>` / `/party remove <name>`
- `/enemy add <name> <hp> [count] [kind] [heal_party]` spawns enemies. With `count` above 1 they're numbered (Goblin 1, Goblin 2, ...). `kind` is Boss or Add; by default one enemy is a Boss and several are Adds. `/status` and `/init show` list bosses and adds separately
- `/enemy attack [attackers] [target]` makes enemies attack with d100 rolls. `attackers` is a comma-separated list like `Goblin 1, Goblin 2`, a group like `Goblin`, `Boss`, `Adds`, or `All` (default). Leave `target` empty and each attacker picks a random conscious party member. Run it again with other attackers to split who hits whom
- `/enemy damage <targets> <amount>` deals flat damage with no roll. Same target syntax as above; enemies at 0 HP are defeated
- `/enemy heal <targets> [healer] [amount]` heals enemies. Rolls one d100 for the whole cast unless you give a flat amount, and never goes over max HP
- `/enemy remove <name>` / `/enemy clear [which]` (everything, adds only, or boss only)
- `/hit <target|All> <amount> [mechanic]` deals unavoidable damage
- `/init enemies [modifier] [grouped]` rolls initiative for every enemy at once (`grouped` gives each group, like all Goblins, one shared roll)
- `/init set <name> <value>`, `/init start`, `/init next`, `/init remove <name>`, `/init end`
- `/reset` fully heals the party, clears all enemies, and ends combat

Anyone can press **End turn** on a party member's turn; only the GM can end an enemy's.

## Hosting note

State lives in `data.json`. On hosts with an ephemeral filesystem (like free tiers on Render), it resets when the service restarts or redeploys, so re-add the party with `/party add`.
