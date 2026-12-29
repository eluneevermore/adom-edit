# ADOM helper tools: handover

## Setup
- macOS, ADOM Steam edition 3.3.4, single player. I save-scum.
- Game saves: `~/Library/ADOM/adom_steam/savedg` (`Name.svg`, autosaves `Name.au1` to `.au5`).
- Backups: `~/adom_slots/<character>/<backup name>/`.

## Done: `adom_manage.py` (see README.md)
- Replaces `adom_saves.py` and `adom_stats.py` (both are in git history).
- Characters, backups (multi-delete), reload with undo, rename, autosave capture.
- Stat viewer and editor: attributes and their max, alignment stones, piety, base speed/HP/PP, carrying capacity.
- Edit save: edit backup (newest 3 kept), checksum fix, read-back check, automatic restore on failure.
- Verified on copies of real saves (Athena, Eris, Faenya): every stored checksum reproduced; recalculating an unedited save leaves it byte-identical.
- **Not yet verified in game:** load an edited save in ADOM and confirm the new values show and no corruption message appears.
- Save format reference: savadomer (https://gitlab.com/mikesc/savadomer, GPL-2.0-or-later), `doc/format.md`.

## Open tasks
1. In-game check of an edited save (above).
2. Skills: weapon skills are decoded by savadomer (`src/weapon_skills.rs`); other skills (`GSKD` section) are not, so they would need reverse engineering by comparing saves.
3. "Instinct": unclear what this refers to; not in savadomer or johnssaveeditors.com.
4. Mouse-driven UI: suggested Textual (terminal UI with mouse support); not started.
5. **Optional quick-save hotkey** (e.g. Hammerspoon): send `S`, wait for the write, copy to a backup, restore. Needs the exact keys from me. ADOM's normal save quits the current game.
6. **Optional birth sign reroll.** The sign is generated right after picking the mode. Would need key automation plus screen reading.

## Notes
- No game binary patching was attempted.
- Steam Cloud may overwrite restored saves; turn it off if that happens.
- johnssaveeditors.com edits about 23 values (attributes, level, exp, alignment, speed, capacity, skills) server-side; it publishes no format details.
