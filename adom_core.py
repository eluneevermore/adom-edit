#!/usr/bin/env python3
"""ADOM 3.3.4 save files: format, checksums, backups. No user interface here.

Set ADOM_SAVEDG if your savedg folder is elsewhere, ADOM_SLOTS to move the
backup folder (default ~/adom_slots).
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections import namedtuple
from functools import cached_property
from pathlib import Path

import adom_names as names

HOME = Path.home()
CANDIDATES = [
    HOME / "Documents/ADOM/adom_steam/savedg",            # Windows, Steam
    HOME / "OneDrive/Documents/ADOM/adom_steam/savedg",   # Windows + OneDrive
    HOME / "Documents/ADOM/adom_dat/savedg",              # Windows, free version
    HOME / ".adom.steam/savedg",                          # Linux / old macOS
    HOME / "Library/ADOM/adom_steam/savedg",              # macOS
    HOME / ".adom.data/savedg",                           # Linux, classic
]
SLOTS = Path(os.environ.get("ADOM_SLOTS", HOME / "adom_slots"))
UNDO = "undo (before last load)"
EDIT_BACKUP = "edit backup "
EDIT_BACKUPS_KEPT = 3


def find_savedg():
    env = os.environ.get("ADOM_SAVEDG")
    if env:
        return Path(env)
    found = [p for p in CANDIDATES if p.is_dir()]
    if not found:
        raise SystemExit("savedg folder not found. Set ADOM_SAVEDG to its path.")
    return max(found, key=lambda p: p.stat().st_mtime)


SAVEDG = find_savedg()
watcher_skip = threading.Event()       # set whenever this code itself wrote save files


# ---------------------------------------------------------------- save format
# Offsets and checksums follow savadomer (https://gitlab.com/mikesc/savadomer).

Field = namedtuple("Field", "label offset fmt low high")

ATTRS = ["Strength", "Learning", "Willpower", "Dexterity", "Toughness",
         "Charisma", "Appearance", "Mana", "Perception"]
ATTR_NOW, ATTR_MAX, ATTR_HISTORY, ATTR_MARKS = 4121190, 4121226, 4121262, 4121334
ATTR_ROWS = [(Field(a, ATTR_NOW + 4 * i, "i", 1, 99),
              Field(a + " max", ATTR_MAX + 4 * i, "i", 1, 99)) for i, a in enumerate(ATTRS)]
OTHER_ROWS = [
    (Field("Alignment stones", 4759466, "i", -10000, 6000),),
    (Field("Piety chaotic", 4759470, "q", -10**9, 10**9),),
    (Field("Piety neutral", 4759478, "q", -10**9, 10**9),),
    (Field("Piety lawful", 4759486, "q", -10**9, 10**9),),
    (Field("Base speed", 4760165, "i", 1, 500),),
    (Field("Base HP", 4120864, "i", 0, 9999),),
    (Field("Base PP", 4759354, "i", 0, 9999),),
    (Field("Carrying capacity", 4759358, "I", 0, 10**6),),
]
ROWS = ATTR_ROWS + OTHER_ROWS

# one bit per intrinsic, in this order
INTRINSICS = [
    "fire resistance", "poison resistance", "cold resistance", "acid resistance",
    "lucky", "fate smile", "bad luck", "sleep resistance", "petrify resistance",
    "doomed", "random teleportation", "invisibility", "teleportation control",
    "stun resistance", "deathray resistance", "paralysis resistance", "shock resistance",
    "see invisible", "fire immunity", "acid immunity", "cold immunity", "shock immunity",
    "water breathing", "enemy of undead", "confusion resistance", "disease resistance",
    "disease immunity",
]
INTRINSIC_FLAGS = Field("Intrinsics", 4759394, "I", 0, 0xFFFFFFFF)
KNOWN_INTRINSICS = (1 << len(INTRINSICS)) - 1

NAME, DUNGEON, LEVEL_NO = 16, 41, 43
PC_LEVEL, TURN, EXP = 4121084, 4121086, 4121122
LVL_VISITED, LVNF_SIZE = 4080045, 125
STARTING_PIETY, CORRUPTION, CATS = 4759494, 4759946, 4759522
SAVE_COUNT, IS_CROWNED, BIRTH_OMEN = 4759910, 4759918, 4760125
CROWNING_GIFT, FIRST_KILL, EXP_NEEDED = 4759914, 4759768, 4121446
STATUS_TURNS = 4121370      # 11 counters, in the order below
STATUSES = ["blind", "stunned", "confused", "slowed", "paralyzed", "sick",
            "deaf", "mute", "asleep", "blessed", "invisible"]
# (label, offset, format); read-only, meanings from savadomer's doc/format.md
CONDITION = [
    ("Current HP", 4120860, "i"), ("Current PP", 4759154, "i"),
    ("Satiation", 4759386, "i"), ("Poison severity", 4759382, "i"),
    ("Blood loss", 4759406, "i"), ("Alcohol level", 4759370, "i"),
    ("Age", 4759414, "i"), ("Unnatural aging", 4759418, "i"), ("Maximum age", 4759422, "i"),
    ("Height (cm)", 4759442, "i"), ("Weight", 4759446, "i"), ("Birthday (day of year)", 4760099, "h"),
    ("Resurrections", 4120845, "i"), ("Companions killed", 4120849, "i"), ("Scars", 4759962, "i"),
    ("Casino winnings", 4121146, "q"), ("Merchant guild debt", 4759657, "q"),
    ("Thieves guild member", 4759792, "i"), ("Thieves guild rank", 4759796, "i"),
]
GAME_DAYS, GAME_HOURS, PLAY_TIME = 4760113, 4760109, 4759150
SPELL_SIZE = 18
SKILL_SIZE, SKILL_COUNT, NO_SKILL = 27, 41, 42    # GSKD: 41 "PCSK" records; id 42 marks an empty one
WEAPON_MAX_LEVEL = 15       # the save holds hit requirements for levels 2 to 15

VERSIONS = {"ADOM": 2, "PLYR": 0x1e, "GMCP": 2, "LVMP": 2}
SECTIONS = (["ADOM", "PLYR"] + ["LVNF"] * 5100
            + ["GMCP", "GDSD", "GEVT", "GIVD", "GSPD", "GITD", "GSKD", "GMTP",
               "GMST", "GBSS", "GMAS", "AMMY", "GCHD", "GRLG", "GWPS"]
            + ["WPNS"] * 19 + ["GHNT", "ALVL"])
CHECKSUM_SIZE = 20


class SaveError(Exception):
    pass


def section_tag(name):
    return name.encode() + struct.pack("<I", VERSIONS.get(name, 1))


def find_sections(d):
    found, pos = {}, 0
    for i, name in enumerate(SECTIONS):
        start = 0 if i == 0 else pos + (LVNF_SIZE if SECTIONS[i - 1] == "LVNF" else 8)
        pos = d.find(section_tag(name), start)
        if pos < 0:
            raise SaveError(f"section {name} not found")
        found.setdefault(name, []).append(pos)
    found["LVMP"] = []
    while (pos := d.find(section_tag("LVMP"), pos + 8)) >= 0:
        found["LVMP"].append(pos)
        for name in ("LITS", "LMST", "MAIV"):
            pos = d.find(section_tag(name), pos + 8)
            if pos < 0:
                raise SaveError(f"section {name} not found")
    return found


def checksum_ranges(d):
    """(start, end, xor) for every checksum; its 20 bytes are stored at end."""
    s = find_sections(d)
    ranges = [(0, s["GIVD"][0] - CHECKSUM_SIZE, 0xaef0ffa0),
              (s["GIVD"][0], s["GMTP"][0] - CHECKSUM_SIZE, 0x12345678)]
    maps = s["LVMP"]
    here = struct.unpack_from("<HH", d, DUNGEON)          # dungeon, level
    start, n, xor = s["GMTP"][0], 0, 0
    for dng in range(1, 51):
        for lvl in range(100):
            visited = struct.unpack_from("<I", d, LVL_VISITED + 400 * dng + 4 * lvl)[0]
            kind = struct.unpack_from("<i", d, s["LVNF"][dng * 100 + lvl] + 8)[0]
            if visited or (kind in (0x41, 0x42, 0x80) and (dng, lvl) == here):
                if n:
                    if n >= len(maps):
                        raise SaveError("more visited levels than level maps")
                    ranges.append((start, maps[n] - CHECKSUM_SIZE, xor))
                    start = maps[n]
                n += 1
                xor = (kind * dng * lvl) & 0xFFFFFFFF
    if n != len(maps):
        raise SaveError(f"{len(maps)} level maps but {n} visited levels")
    end = len(d) - CHECKSUM_SIZE
    ranges += [(start, end - 2 * CHECKSUM_SIZE, xor),
               (end - CHECKSUM_SIZE, end - CHECKSUM_SIZE, 0x05afc241),
               (end, end, 0)]
    return ranges


def checksums(d):
    """[(position, correct value, stored value)] for every checksum."""
    ranges = checksum_ranges(d)
    result, crc = [], 0xFFFFFFFF
    for i, (start, end, xor) in enumerate(ranges):
        crc = ~zlib.crc32(d[start:end], ~crc & 0xFFFFFFFF) & 0xFFFFFFFF   # raw CRC-32 step
        crc ^= xor
        if i == len(ranges) - 1:
            crc = ~crc & 0xFFFFFFFF
        result.append((end, crc, struct.unpack_from("<I", d, end + 16)[0]))
        crc ^= xor
    return result


def fix_checksums(d):
    for pos, crc, _ in checksums(d):
        m1 = crc // 50
        m2 = (m1 - crc) & 0xFFFFFFFF
        m3 = (m1 * m2) & 0xFFFFFFFF
        struct.pack_into("<5I", d, pos, m1, m2, m3, m3 ^ m2, crc)


def bad_checksums(d):
    return sum(1 for _, crc, stored in checksums(d) if crc != stored)


class Save:
    def __init__(self, path):
        self.path = path
        self.data = bytearray(path.read_bytes())
        if self.data[:4] != b"ADOM" or self.data[8:12] != b"PLYR":
            raise SaveError("not an ADOM save")

    def get(self, f):
        return struct.unpack_from("<" + f.fmt, self.data, f.offset)[0]

    def set(self, f, value):
        struct.pack_into("<" + f.fmt, self.data, f.offset, value)

    def num(self, offset, fmt="i"):
        return struct.unpack_from("<" + fmt, self.data, offset)[0]

    @property
    def name(self):
        return self.data[NAME:NAME + 13].split(b"\0")[0].decode("latin-1")

    @cached_property
    def sections(self):
        return find_sections(self.data)


def peek(path):
    """Name, level and turn without reading the whole file."""
    try:
        with open(path, "rb") as f:
            head = f.read(NAME + 13)
            f.seek(PC_LEVEL)
            level, turn = struct.unpack("<hi", f.read(6))
    except (OSError, struct.error):
        return None
    if head[:4] != b"ADOM":
        return None
    return head[NAME:].split(b"\0")[0].decode("latin-1"), level, turn


def weapon_skills(save):
    """[(skill, level Field, hits Field, hits needed for next level or None)]"""
    result = []
    for name, pos in zip(names.WEAPON_SKILLS, save.sections["WPNS"]):
        level = Field(f"{name} level", pos + 8, "I", 0, WEAPON_MAX_LEVEL)
        hits = Field(f"{name} hits", pos + 12, "I", 0, 10**6)
        nxt = save.get(level) + 1
        needed = (struct.unpack_from("<I", save.data, pos + 16 + 4 * nxt)[0]
                  if 2 <= nxt <= WEAPON_MAX_LEVEL else None)
        result.append((name, level, hits, needed))
    return result


EQUIP_SLOTS = ["Head", "Neck", "Body", "Girdle", "Cloak", "Right hand", "Left hand", "Right ring",
         "Left ring", "Bracers", "Gauntlets", "Boots", "Missile weapon", "Missiles", "Tool"]
ITEM_SIZE = 231
BLESSINGS = {0: "cursed", 1: "uncursed", 2: "blessed"}
SUFFIXES = {14: "of mayhem", 16: "of hunting"}      # weapon suffix ids seen so far
ATTR_SHORT = ["St", "Le", "Wi", "Dx", "To", "Ch", "Ap", "Ma", "Pe"]
# Editing is limited to fields the game itself changes in place (checked by comparing saves):
# the count of stackable items and the charges of wands and fletchery sets.
STACKABLE = ("arrow", "quarrel", "sling bullet", "potion", "scroll", "gold piece", "key",
             "wooden stick", "iron ration", "bone", "fortune cookie", "berzio")
CHARGED = ("wand of", "fletchery set")
UNIQUE = ("papyrus scroll", "scroll of informatiom", "scroll of warning")    # quest scrolls: never stack
CORRUPTED_FLAG = 4759605     # set by the game when a save fails its checks (hidden bad luck)
# GIVD: for each of the 15 slots a u32 flag (1 = an item follows), then the pack count
# and the pack items. Item offsets below were matched against the in-game screens.


def item(save, pos, slot):
    """One ITEM record as a dict of plain values."""
    d = save.data
    if d[pos:pos + 4] != b"ITEM":
        raise SaveError("unexpected inventory layout")
    i = lambda off: struct.unpack_from("<i", d, pos + off)[0]
    kind = i(8)
    name = names.ITEMS[kind] if 0 <= kind < len(names.ITEMS) else f"item #{kind}"
    if i(95) >= 0:
        name += " " + SUFFIXES.get(i(95), f"(suffix #{i(95)})")
    def attack(hit, dmg, n, total):
        dice = f"{i(n)}d{i(total) // i(n)}" if i(n) > 0 else ""
        bonus = f"{i(dmg):+d}" if dice and i(dmg) else ("" if dice else f"{i(dmg):+d}")
        return f"({i(hit):+d}, {dice}{bonus})"
    attr, amount = i(143), i(147)
    base = names.ITEMS[kind] if 0 <= kind < len(names.ITEMS) else ""
    stackable = slot in ("", "Missiles") and any(w in base for w in STACKABLE) and base not in UNIQUE
    charged = base.startswith(CHARGED)
    return {
        "count_field": Field(f"{base} count", pos + 151, "q", 1, 30000) if stackable else None,
        "charges_field": Field(f"{base} charges", pos + 139, "i", 0, 99) if charged else None,
        "uid": f"{kind}:{struct.unpack_from('<I', d, pos + 187)[0]}",   # stable across saves
        "slot": slot, "name": name, "count": struct.unpack_from("<q", d, pos + 151)[0],
        "blessing": BLESSINGS.get(i(36), str(i(36))), "blessing_known": bool(i(16)),
        "identified": bool(i(12)),
        "melee": attack(107, 111, 115, 119), "missile": attack(123, 127, 131, 135),
        "dv_pv": f"[{i(103):+d}, {i(99):+d}]", "charges": i(139),
        "bonus": f"{ATTR_SHORT[attr]}{amount:+d}" if amount and 0 <= attr < 9 else "",
    }


def inventory(save):
    """[item dict] equipped items first (with their slot), then the pack (slot '')."""
    d, pos = save.data, save.sections["GIVD"][0] + 8
    result = []
    for slot in EQUIP_SLOTS:
        present = struct.unpack_from("<I", d, pos)[0]
        pos += 4
        if present:
            result.append(item(save, pos, slot))
            pos += ITEM_SIZE
    count = struct.unpack_from("<I", d, pos)[0]
    pos += 4
    for _ in range(count):
        result.append(item(save, pos, ""))
        pos += ITEM_SIZE
    return result


def skills(save):
    """[(skill name, value Field)] for the skills the character has."""
    start = save.sections["GSKD"][0] + 12
    result = []
    for i in range(SKILL_COUNT):
        pos = start + i * SKILL_SIZE
        if save.data[pos:pos + 4] != b"PCSK":
            raise SaveError("unexpected skill record layout")
        sid, used = struct.unpack_from("<Ii", save.data, pos + 8)
        if sid != NO_SKILL and used:
            name = names.SKILLS.get(sid, f"skill #{sid}")
            result.append((sid, name, Field(name, pos + 24, "B", 0, 100)))
    return [(name, f) for _, name, f in sorted(result)]      # ids follow the game's alphabetical order


def spells(save):
    """[(spell, memory Field, level Field, to next level)] for spells the character has met."""
    start = save.sections["GSPD"][0] + 12
    result = []
    for i, name in enumerate(names.SPELLS):
        pos = start + i * SPELL_SIZE
        known, _, memory, level, to_next = struct.unpack_from("<IIIHH", save.data, pos)
        if known or memory or level:
            result.append((name, Field(f"{name} memory", pos + 8, "I", 0, 10**5),
                           Field(f"{name} level", pos + 12, "H", 0, 99), to_next))
    return result


def kills(save):
    """(first kill name or None, [(monster, count)] most killed first)"""
    start = save.sections["GMST"][0] + 12
    counts = struct.unpack_from(f"<{len(names.MONSTERS)}I", save.data, start)
    first = save.num(FIRST_KILL)
    listed = sorted(((n, c) for n, c in zip(names.MONSTERS, counts) if c), key=lambda x: -x[1])
    return (names.MONSTERS[first] if 0 <= first < len(names.MONSTERS) else None), listed


def condition(save):
    """[(label, text)] for the read-only condition list."""
    rows = [(label, str(save.num(pos, fmt))) for label, pos, fmt in CONDITION]
    level = save.num(PC_LEVEL, "h")
    if 1 <= level < 50:
        rows.insert(0, ("Experience for next level", str(save.num(EXP_NEEDED + 4 * (level - 1)))))
    active = [f"{s} ({n} turns)" for s, n in
              zip(STATUSES, struct.unpack_from("<11i", save.data, STATUS_TURNS)) if n]
    rows.append(("Status effects", ", ".join(active) or "none"))
    rows.append(("Game time passed", f"{save.num(GAME_DAYS)} days {save.num(GAME_HOURS)} hours"))
    seconds = save.num(PLAY_TIME)
    rows.append(("Play time", f"{seconds // 3600} h {seconds // 60 % 60} min"))
    gift = save.num(CROWNING_GIFT)
    rows.append(("Save marked corrupted", "YES (hidden bad luck)" if save.num(CORRUPTED_FLAG) else "no"))
    rows.append(("Crowned", "yes" if save.num(IS_CROWNED) else "no"))
    rows.append(("Crowning gift", names.ITEMS[gift] if 0 <= gift < len(names.ITEMS) else str(gift)))
    omen = save.num(BIRTH_OMEN)
    rows.append(("Birth omen", "none" if omen == -1 else f"omen #{omen}"))
    start = [save.num(STARTING_PIETY + 8 * i, "q") for i in range(3)]
    rows.append(("Starting piety C/N/L", "/".join(map(str, start))))
    rows.append(("Corruption points", str(save.num(CORRUPTION, "q"))))
    rows.append(("Cats killed", str(save.num(CATS))))
    return rows


def apply_changes(save, changes):
    """changes: {Field: value}. Keeps the attribute change history in step."""
    for i, (now, top) in enumerate(ATTR_ROWS):
        if now in changes:
            delta = changes[now] - save.get(now)
            history = ATTR_HISTORY + 4 * i
            struct.pack_into("<i", save.data, history, save.num(history) + delta)
    for f, value in changes.items():
        save.set(f, value)
    fix_checksums(save.data)


# ---------------------------------------------------------------- files

def is_game(f):
    return f.suffix == ".svg" or f.suffix.startswith(".au")


def files_of(folder, char):
    """All files of one character: Name.svg, Name.bak, Name.au1 ..."""
    return [f for f in folder.iterdir() if f.is_file() and f.stem == char]


def live_save(char):
    path = SAVEDG / f"{char}.svg"
    return path if path.is_file() else None


def newest_game(folder):
    games = [f for f in folder.iterdir() if f.is_file() and is_game(f)]
    return max(games, key=lambda f: f.stat().st_mtime) if games else None


def characters():
    names = {f.stem for f in SAVEDG.iterdir() if is_game(f) or f.suffix == ".bak"}
    if SLOTS.is_dir():
        names |= {c.name for c in SLOTS.iterdir() if c.is_dir() and backups(c.name)}
    return sorted(names, key=str.lower)


def backups(char):
    """Backups of one character, newest first."""
    folder = SLOTS / char
    if not folder.is_dir():
        return []
    found = [s for s in folder.iterdir() if s.is_dir() and not s.name.startswith(".")]
    return sorted(found, key=lambda s: s.stat().st_mtime, reverse=True)


def stamp(path):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))


def default_name():
    return time.strftime("%Y-%m-%d %H-%M-%S")


def clean(name):
    return "".join(c for c in name if c.isalnum() or c in "-_ ()").strip()


def store(char, name):
    """Copy the character's game files into a backup, replacing one of the same name."""
    files = files_of(SAVEDG, char)
    if not files:
        raise SaveError("nothing to back up; did the game write a save yet?")
    dest = SLOTS / char / name
    temp = SLOTS / char / ".temp"
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    for f in files:
        shutil.copy2(f, temp / f.name)
    shutil.rmtree(dest, ignore_errors=True)
    temp.rename(dest)
    os.utime(dest)
    watcher_skip.set()
    return dest


def load(slot):
    char = slot.parent.name
    # Read the backup first, so the undo copy below cannot disturb it.
    data = [(f.name, f.read_bytes(), f.stat().st_mtime, is_game(f))
            for f in slot.iterdir() if f.is_file()]
    if files_of(SAVEDG, char):
        store(char, UNDO)
        for f in files_of(SAVEDG, char):
            f.unlink()
    for name, content, mtime, _ in data:
        (SAVEDG / name).write_bytes(content)
        os.utime(SAVEDG / name, (mtime, mtime))
    games = [d for d in data if d[3]]
    if games:          # a newer autosave becomes the game ADOM loads
        newest = max(games, key=lambda d: d[2])
        (SAVEDG / f"{char}.svg").write_bytes(newest[1])
    watcher_skip.set()


def set_change(save, changes, f, value):
    """Record one edit in changes ({Field: value}); keeps each max >= its current value."""
    if not f.low <= value <= f.high:
        raise SaveError(f"{f.label} must be {f.low} to {f.high}.")
    if value == save.get(f):
        changes.pop(f, None)
    else:
        changes[f] = value
    for now, top in ATTR_ROWS:
        current = changes.get(now, save.get(now))
        if current > changes.get(top, save.get(top)):
            changes[top] = current


def save_edits(save, changes):
    """Back up, write, check. Returns the backup's name. Restores it on failure."""
    char = save.path.stem
    if not live_save(char):
        raise SaveError("the live save is gone (ADOM opened it?); nothing written")
    backup = store(char, EDIT_BACKUP + default_name())
    for old in [b for b in backups(char) if b.name.startswith(EDIT_BACKUP)][EDIT_BACKUPS_KEPT:]:
        shutil.rmtree(old)
    apply_changes(save, changes)
    temp = save.path.with_name(save.path.name + ".tmp")
    temp.write_bytes(save.data)
    temp.replace(save.path)
    watcher_skip.set()
    written = Save(save.path)
    wrong = [f.label for f, v in changes.items() if written.get(f) != v]
    if wrong or bad_checksums(written.data):
        shutil.copy2(backup / save.path.name, save.path)
        raise SaveError("check after writing failed; the save was restored from " + backup.name)
    return backup.name


def rename_backup(slot, name):
    name = clean(name)
    if not name or name == slot.name:
        return slot
    dest = slot.with_name(name)
    # samefile: allows changing only upper/lower case on a Mac
    if dest.exists() and not dest.samefile(slot):
        raise SaveError(f"a backup called '{name}' already exists")
    slot.rename(dest)
    return dest


def open_folder():
    if os.name == "nt":
        os.startfile(SAVEDG)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(SAVEDG)])


def save_times():
    """{character: newest save file time}, or None while the game is rotating files."""
    result = {}
    try:
        for f in SAVEDG.iterdir():
            if is_game(f):
                result[f.stem] = max(result.get(f.stem, 0), f.stat().st_mtime)
    except FileNotFoundError:
        return None
    return result


def notes_path(char):
    return SLOTS / char / ".item-notes.json"


def load_notes(char):
    """{item uid: note} written by the user; kept beside the backups, never in the save."""
    try:
        return json.loads(notes_path(char).read_text())
    except (OSError, ValueError):
        return {}


def save_note(char, uid, text):
    notes = load_notes(char)
    if text.strip():
        notes[uid] = text.strip()
    else:
        notes.pop(uid, None)
    path = notes_path(char)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(notes, indent=1, ensure_ascii=False))
    temp.replace(path)
