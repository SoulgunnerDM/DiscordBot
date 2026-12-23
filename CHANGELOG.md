# Changelog

## Enemy management update
- **Boss and adds are tracked separately.** Enemies have a kind (boss or add). A single enemy defaults to a boss and several spawned at once default to adds; `/enemy add` has a `kind` option to override. `/status` and `/init show` list them under separate headings.
- **`/enemy clear [which]`** can clear everything, only the adds, or only the boss.
- **`/enemy damage <targets> <amount>`** deals flat damage to enemies with no roll. Enemies at 0 HP are defeated and removed from the turn order. A typo in any target name cancels the whole command so nothing is half-applied.
- **`/enemy heal <targets> [healer] [amount]`** lets enemies heal their allies. It rolls one d100 for the whole cast unless a flat amount is given, and never heals past max HP.
- **`/enemy attack`** now takes a comma-separated list of attackers (`Goblin 1, Goblin 2`), so enemies split between targets can be handled in one command each. `Boss` and `Adds` work as shortcuts everywhere enemies can be listed.
- Enemies saved before kinds existed are treated as bosses.

## Multi-enemy quality of life
- `/enemy add` gets a `count` option that numbers enemies (Goblin 1, Goblin 2, ...) and continues the numbering on later spawns.
- `/init enemies [modifier] [grouped]` rolls initiative for every enemy at once. With `grouped`, each group shares one roll.
- `/enemy attack [attackers] [target]` rolls a d100 for each attacker, at a chosen party member or random conscious ones.

## End turn button and status effects
- Turn announcements include an **End turn** button. Anyone can end a party member's turn; only the GM can end an enemy's.
- `/effect add` and `/effect remove` apply status effects with optional durations. Timed effects count down at the end of the afflicted character's own turn and announce when they wear off. Effects are labels only; damage and healing stay manual.

## Initiative tracker
- `/init roll`, `/init set`, `/init start`, `/init next`, `/init show`, `/init remove`, and `/init end`.
- Defeated or removed combatants leave the turn order, knocked-out party members are skipped, and late joiners don't steal the current turn.

## Rewrite
- Replaced the `!` prefix commands with slash commands and autocomplete.
- Removed the hard-coded party; the GM manages it with `/party` and `/enemy`.
- Merged bosses and minions into a single enemy list.
- State is saved to `data.json` so restarts don't wipe the encounter (on hosts with an ephemeral filesystem it still resets on redeploy).
- GM commands require the Manage Server permission.
- The bot token is read from the `DISCORD_TOKEN` environment variable, never from the code.
