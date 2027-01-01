# ADOM save manager

A terminal app for ADOM 3.3.4 (Steam) save files: backups, reloads, and viewing or editing hidden stats such as piety and alignment stones. It works with both mouse and keyboard.

```
uv run adom_manage.py        # or ./adom_manage.py
```

It needs [uv](https://docs.astral.sh/uv/) (`brew install uv`). On the first run, uv installs the one dependency, [Textual](https://textual.textualize.io/), into its own cache. Nothing is installed system-wide.

## Files

| File | What it is |
|------|-----------|
| `adom_manage.py` | The app: screens, buttons, dialogs. |
| `adom_core.py` | Save format, checksums, backups and reloads. No user interface, so another front end can reuse it. |
| `adom_names.py` | Weapon skill, spell, monster and item names, in the order the save stores them (from savadomer). |

## Screens

Click anything, or use the keys shown in the bottom bar. Esc goes back.

**Characters** lists every character found in the game's save folder or in the backup folder:

- `in game`: a save file (`.svg`) is present.
- `no .svg (open in ADOM?)`: ADOM deletes the `.svg` when it loads a game, so the character is probably open.
- `backups only`: the character exists only as backups.

Click a row to open that character. `a` turns autosave capture on or off: while it's on, every new save or autosave the game writes is copied to a backup named `auto ...`. `o` opens the save folder. `q` quits.

**Character** shows every backup with its level and turn, newest first. Click backups to tick them.

| Button / key | Action |
|--------------|--------|
| Details `d` | With nothing ticked: the live save, which can be edited. With one ticked: that backup, read-only. |
| Backup `b` | Back up the current game files under a name. |
| Reload `r` | Reload the ticked backup. The current files are first saved as `undo (before last load)`. |
| Rename `n` | Rename the ticked backup. |
| Delete `x` | Delete all ticked backups, after confirming. |

**Details** has four tabs:

- **Stats** (editable): attributes (current, max, training marks), alignment stones, piety for each god, base speed, base HP and PP, carrying capacity, and intrinsics.
- **Skills & spells** (editable): skills (Alertness, Climbing, Healing...) with their values (0 to 100); weapon skill levels and hits, with the hits needed for the next level; spells with memory, level and progress to the next level. Click a skill value, weapon level or hits, spell memory or spell level to change it. Skills whose names are not yet known show as `skill #<id>`.
- **Inventory** (count and charges editable): equipped items by slot, then the pack, with count, blessed/uncursed/cursed, melee and missile bonuses, [DV, PV], charges and attribute bonuses. It shows the true item and status even when the game hasn't revealed them. Identified and Status known show what the game has revealed so far. Click an item's Notes cell to write your own note (e.g. "mithril" on a long sword); notes are kept in `~/adom_slots/<character>/.item-notes.json`, never in the save, and follow the item across saves. Items are coloured as in the game (blessed green, uncursed teal, cursed red), in italics when the status is still hidden in game.
- **Kills**: first kill, total kills, and the count for every monster type, most killed first.
- **Condition**: current HP and PP, satiation, poison, blood loss, status effects, age, height, weight, birthday, game and play time, crowning status and the crowning gift, birth omen, starting piety, corruption points, cats killed and more. These come from savadomer's notes and are not all checked against the game.

Kills and Condition are read-only. In Inventory only two things can be edited, and only where the game changes them itself: the count of stackable items (arrows, potions, scrolls, gold, keys, sticks, food) and the charges of wands and fletchery sets. Comparing real saves showed these are the only bytes the game touches when you shoot an arrow or zap a wand.

On the Stats tab, below the tables, is the **intrinsics** list (fire resistance, lucky, see invisible and so on). The ones the character has are ticked in green. Click one to add or remove it.

Click a value to edit it. Changed values show in yellow as `old → new`. Save `s` writes them, Discard `d` drops them, and leaving with unsaved changes asks first.

## Editing safety

- Edit only while ADOM is closed or at its main menu. If the `.svg` is missing (ADOM has the game open), nothing is written.
- Every save first makes an `edit backup <date time>` of the character. Only the newest 3 edit backups are kept. Your own backups are never removed automatically.
- After writing, the app reads the file back and checks the values and every checksum. If anything is off, it restores the edit backup.
- The Condition tab shows "Save marked corrupted". It should always be "no".
- Checksums must be right. A save with bad checksums is marked as corrupted, and the game then secretly adds a large curse (bad luck).
- Raising an attribute above its max also raises the max, and the game's attribute change history is updated to match.
- Turn off Steam Cloud if it overwrites reloaded or edited saves.

## Folders

| What | Default | Override |
|------|---------|----------|
| Game saves | `~/Library/ADOM/adom_steam/savedg` (also checks Windows and Linux paths) | `ADOM_SAVEDG` |
| Backups | `~/adom_slots/<character>/<backup name>/` | `ADOM_SLOTS` |

## Credits

The save layout and checksum method come from [savadomer](https://gitlab.com/mikesc/savadomer) (GPL-2.0-or-later), which targets ADOM 3.3.4. Its `doc/` folder explains many hidden mechanics, such as luck, omens and spell learning.
