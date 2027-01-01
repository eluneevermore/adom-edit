# ADOM helper tools: handover

## Setup
- macOS, ADOM Steam edition 3.3.4, single player. I save-scum.
- Game saves: `~/Library/ADOM/adom_steam/savedg` (`Name.svg`, autosaves `Name.au1` to `.au5`).
- Backups: `~/adom_slots/<character>/<backup name>/`.

## Done: `adom_manage.py` + `adom_core.py` (see README.md)
- Run: `uv run adom_manage.py`. Textual UI (mouse + keys); save logic in `adom_core.py`.
- Replaces `adom_saves.py` and `adom_stats.py` (both are in git history).
- Characters, backups (multi-delete), reload with undo, rename, autosave capture.
- Stat viewer and editor: attributes and their max, alignment stones, piety, base speed/HP/PP, carrying capacity, intrinsics (27 flags, savadomer `src/intrinsics.rs`; unknown bits are preserved).
- Details tabs: weapon skills and spells (editable), kills and condition (HP/PP, satiation, status timers, age, time, crowning gift, omen...). Name tables in `adom_names.py`, extracted from savadomer.
- Edit save: edit backup (newest 3 kept), checksum fix, read-back check, automatic restore on failure.
- Verified on copies of real saves (Athena, Eris, Faenya): every stored checksum reproduced; recalculating an unedited save leaves it byte-identical.
- UI verified headless with Textual's test pilot (clicks, edits, save, multi-delete, rename, read-only backup view, autosave capture). Not yet used by me in a real terminal.
- Textual quirk: DataTable needs two clicks to select; `ClickTable` makes it one. Textual runs `_on_click` for every class in the MRO, so it must not call `super()._on_click`.
- **Not yet verified in game:** load an edited save in ADOM and confirm the new values show and no corruption message appears.
- Save format reference: savadomer (https://gitlab.com/mikesc/savadomer, GPL-2.0-or-later), `doc/format.md`.

- Inventory (`GIVD`): 15 equipment slots (Head ... Tool), each a u32 flag followed by a 231-byte ITEM record when set; then a u32 pack count and the pack records. ITEM offsets: 8 type, 12 identified, 16 status known, 36 status (0 cursed, 1 uncursed, 2 blessed), 40 artifact name, 70 in-game note (21 bytes: up to 20 chars + zero; bytes 91-94 are a separate field), 95 weapon suffix, 99 PV, 103 DV, 107/111 melee hit/dmg, 115/119 melee dice count/max total, 123/127 missile hit/dmg, 131/135 missile dice, 139 charges, 143/147 attribute bonus index/amount, 151 count (i64). Verified against Faenya's equipment and pack screens. Editable: note (game writes only those bytes when you note an item), count (151, i64) for stackable pack/missile items and charges (139) for wands and fletchery sets; comparing consecutive saves showed the game changes only these bytes (plus 179-180 = last-updated turn, same on every item) when counts or charges change. A test edit changed exactly 2 non-checksum bytes.
- Corruption flag: PLYR offset 4759605 (savadomer "checksum_comp_failed"); 0 in every save so far, including all saves after the Dec 29 live edit. Shown in the Condition tab.

## Open tasks
1. In-game check of an edited save (above).
2. Skills (`GSKD`): 41 records of 27 bytes after a 12-byte header: "PCSK", version, id (u32), in use (i32), two small counters (meaning unknown), value at byte 24 (u8, 0-100). Id 42 = empty. Ids follow ADOM's alphabetical skill list; 13 names confirmed from Faenya's skill screen (`adom_names.SKILLS`). Eris has 8 unnamed (ids 5, 10, 33, 35-38, 40); a screenshot of her skill list would name them. Talents and chaos powers still undecoded.
3. "Instinct" in the old notes probably meant intrinsics (now done). Check in game that Faenya has lucky + fate smile.
4. **Optional quick-save hotkey** (e.g. Hammerspoon): send `S`, wait for the write, copy to a backup, restore. Needs the exact keys from me. ADOM's normal save quits the current game.
5. **Optional birth sign reroll.** The sign is generated right after picking the mode. Would need key automation plus screen reading.

## Notes
- No game binary patching was attempted.
- Steam Cloud may overwrite restored saves; turn it off if that happens.
- johnssaveeditors.com edits about 23 values (attributes, level, exp, alignment, speed, capacity, skills) server-side; it publishes no format details.
