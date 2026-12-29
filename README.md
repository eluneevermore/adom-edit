# ADOM save manager

One terminal script for ADOM 3.3.4 (Steam) save files: backups, reloads, and viewing or editing hidden stats such as piety and alignment stones.

```
python3 adom_manage.py
```

You only need Python 3. There are no packages to install.

## Screens

**Characters** lists every character found in the game's save folder or in the backup folder:

- `in game`: a save file (`.svg`) is present.
- `no .svg`: ADOM probably has the character open, because ADOM deletes the `.svg` when it loads a game.
- `backups only`: the character exists only as backups.

Type a character's number to open it. `a` turns autosave capture on or off: while it's on, every new save or autosave the game writes is copied to a backup named `auto ...`. `o` opens the save folder. `q` quits.

**Character** shows the newest backups with each one's level and turn. `m` shows all of them.

| Key | Action |
|-----|--------|
| `d` | Details. Press Enter for the live save, which can be edited, or type a backup's number to view it (read-only). |
| `b` | Back up the current game files under a name. |
| `r` | Reload a backup. The current files are first saved as `undo (before last load)`. |
| `n` | Rename a backup. |
| `x` | Delete backups. Several at once works, e.g. `1,3,5-7`. |
| Enter | Back. |

**Details** shows the attributes (current, max, training marks), alignment stones, piety for each god, base speed, base HP and PP, carrying capacity, and read-only extras: starting piety, corruption points, cats killed, crowned status, birth omen.

To edit, type a row number, then enter the new value. Changed values show as `old -> new`. `s` saves the changes and `d` discards them.

## Editing safety

- Edit only while ADOM is closed or at its main menu. If the `.svg` is missing (ADOM has the game open), nothing is written.
- Every save first makes an `edit backup <date time>` of the character. Only the newest 3 edit backups are kept. Your own backups are never removed automatically.
- After writing, the script reads the file back and checks the values and every checksum. If anything is off, it restores the edit backup.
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
