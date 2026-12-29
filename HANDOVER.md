# ADOM helper tools: handover

## Setup
- macOS, ADOM Steam edition 3.3.4, single player. I save-scum.
- Game saves: `~/Library/ADOM/adom_steam/savedg` (`Name.svg`, autosaves `Name.au1` to `.au5`).
- Script's slots: `~/adom_slots/<character>/<slot name>/`.

## Done: `adom_saves.py` (use the latest download)
- Keys: `s` save/overwrite, `r` load, `l` list then load/rename/delete, `o` open save folder, `a` autosave capture, `q` quit.
- Screen redraws; lists are grouped by character, newest first, with date and time.
- Loading first keeps an "undo (before last load)" slot.
- `ADOM_SAVEDG` overrides the save folder.
- Tested only with dummy files on Linux. Check on the Mac, with real saves. I reported "no save files found" once; confirm that is resolved.

## Open tasks
1. **Hidden stat viewer** (piety, instinct, etc.), read-only.
   - Reference: https://gitlab.com/mikesc/savadomer/-/tree/master/src (Rust, GPL-2.0-or-later, targets 3.3.4). The source has not been read yet: clone it first.
   - Unknown whether it locates piety or other hidden values.
   - Work on a copy of a save. Check decoded values against what the game shows.
2. **Optional quick-save hotkey** (e.g. Hammerspoon): send `S`, wait for the write, copy to a slot, restore. Needs the exact keys from me. ADOM's normal save quits the current game.
3. **Optional birth sign reroll.** I see no sign choice at creation; the sign is generated right after picking the mode. Would need key automation plus screen reading. `adom_reroll.py` is an untested tmux draft with placeholder keys, unlikely to work with the Steam build.

## Notes
- No game binary patching was attempted.
- Steam Cloud may overwrite restored saves; turn it off if that happens.
