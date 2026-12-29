#!/usr/bin/env python3
"""ADOM save manager: backups, reloads and stat editing for ADOM 3.3.4.

Set ADOM_SAVEDG if your savedg folder is elsewhere, ADOM_SLOTS to move the
backup folder (default ~/adom_slots).
"""
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections import namedtuple
from pathlib import Path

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
RECENT = 8                 # backups shown on the character screen


def find_savedg():
    env = os.environ.get("ADOM_SAVEDG")
    if env:
        return Path(env)
    found = [p for p in CANDIDATES if p.is_dir()]
    if not found:
        raise SystemExit("savedg folder not found. Set ADOM_SAVEDG to its path.")
    return max(found, key=lambda p: p.stat().st_mtime)


SAVEDG = find_savedg()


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

NAME, DUNGEON, LEVEL_NO = 16, 41, 43
PC_LEVEL, TURN, EXP = 4121084, 4121086, 4121122
LVL_VISITED, LVNF_SIZE = 4080045, 125
STARTING_PIETY, CORRUPTION, CATS = 4759494, 4759946, 4759522
SAVE_COUNT, IS_CROWNED, BIRTH_OMEN = 4759910, 4759918, 4760125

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


def save_edits(save, changes):
    """Back up, write, check. Returns the backup's name. Restores it on failure."""
    char = save.path.stem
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


# ---------------------------------------------------------------- terminal UI

messages = []          # results to show after the screen is redrawn


def say(text):
    messages.append(text)


def clear():
    if sys.stdout.isatty():
        print("\033[2J\033[3J\033[H", end="", flush=True)


def show_messages():
    while messages:
        print(messages.pop(0))


def key():
    """One keypress, no Enter needed (falls back to a line of input)."""
    if not sys.stdin.isatty() or os.name == "nt":
        return input("> ").strip().lower()[:1]
    import termios
    import tty
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        return sys.stdin.read(1).lower()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)


def numbers(text, count):
    """'1,3,5-7' -> [1, 3, 5, 6, 7], only numbers from 1 to count."""
    result = []
    for part in text.replace(" ", "").split(","):
        low, _, high = part.partition("-")
        if low.isdigit() and (not high or high.isdigit()):
            result += range(int(low), int(high or low) + 1)
    return sorted({n for n in result if 1 <= n <= count})


def ask_one(items, what):
    if not items:
        say(f"No {what}.")
        return None
    chosen = numbers(input(f"Number of {what} (Enter = cancel): "), len(items))
    return items[chosen[0] - 1] if len(chosen) == 1 else None


def summary(path):
    info = peek(path) if path else None
    return f"level {info[1]}, turn {info[2]}" if info else "(unreadable)"


def backup_line(slot):
    game = newest_game(slot)
    return f"{stamp(slot)}  {slot.name:<36}  {summary(game) if game else '(empty)'}"


def character_status(char):
    live = live_save(char)
    if live:
        return f"in game     {summary(live)}"
    if files_of(SAVEDG, char):
        return "no .svg     (open in ADOM?)"
    return "backups only"


def main_screen():
    while True:
        clear()
        print(f"Save folder: {SAVEDG}\nBackups:     {SLOTS}\n")
        chars = characters()
        for i, char in enumerate(chars, 1):
            print(f"  {i}. {char:<14} {character_status(char)}")
        state = "ON" if auto_on.is_set() else "off"
        print(f"\nNumber = open character   (a)utosave capture: {state}   (o)pen folder   (q)uit")
        show_messages()
        answer = input("> ").strip().lower()
        if answer == "q":
            return
        if answer == "a":
            auto_on.clear() if auto_on.is_set() else auto_on.set()
        elif answer == "o":
            open_folder()
        elif answer.isdigit() and 1 <= int(answer) <= len(chars):
            character_screen(chars[int(answer) - 1])


def character_screen(char):
    show_all = False
    while True:
        clear()
        live = live_save(char)
        print(f"{char}   {character_status(char)}")
        if live:
            print(f"Live save: {live.name}  ({stamp(live)})")
        slots = backups(char)
        shown = slots if show_all else slots[:RECENT]
        print(f"\nBackups ({len(slots)}), newest first:")
        for i, slot in enumerate(shown, 1):
            print(f"  {i:2}. {backup_line(slot)}")
        if len(slots) > RECENT:
            print(f"  (m) {'fewer' if show_all else f'all {len(slots)}'}")
        print("\n(d)etails  (b)ackup  (r)eload  re(n)ame  (x) delete  Enter = back")
        show_messages()
        action = key()
        try:
            if action in ("\n", "\r", ""):
                return
            if action == "m":
                show_all = not show_all
            elif action == "d":
                details_menu(char, shown)
            elif action == "b":
                cmd_backup(char)
            elif action == "r":
                cmd_reload(char, shown)
            elif action == "n":
                cmd_rename(shown)
            elif action == "x":
                cmd_delete(shown)
        except (SaveError, OSError) as e:
            say(f"Error: {e}")


def cmd_backup(char):
    if not files_of(SAVEDG, char):
        say("No game files for this character in the save folder.")
        return
    auto = default_name()
    name = clean(input(f"Backup name (Enter = {auto}): ")) or auto
    if (SLOTS / char / name).exists():
        print(f"'{name}' exists. Overwrite it? (y/n)")
        if key() != "y":
            return
    store(char, name)
    say(f"Backed up: {name}")


def cmd_reload(char, shown):
    if files_of(SAVEDG, char) and not live_save(char):
        say("ADOM has this character open. Quit to the ADOM menu first.")
        return
    slot = ask_one(shown, "backup to reload")
    if slot:
        load(slot)
        say(f"Reloaded: {slot.name}. Now restore the game in ADOM.")


def cmd_rename(shown):
    slot = ask_one(shown, "backup to rename")
    if not slot:
        return
    name = clean(input("New name (Enter = cancel): "))
    if not name or name == slot.name:
        return
    dest = slot.with_name(name)
    # samefile: allows changing only upper/lower case on a Mac
    if dest.exists() and not dest.samefile(slot):
        say(f"A backup called '{name}' already exists.")
        return
    slot.rename(dest)
    say(f"Renamed to: {name}")


def cmd_delete(shown):
    chosen = numbers(input("Numbers to delete, e.g. 1,3,5-7 (Enter = cancel): "), len(shown))
    if not chosen:
        return
    doomed = [shown[n - 1] for n in chosen]
    for slot in doomed:
        print(f"  {slot.name}")
    print(f"Delete these {len(doomed)}? (y/n)")
    if key() == "y":
        for slot in doomed:
            shutil.rmtree(slot)
        say(f"Deleted {len(doomed)}.")


def details_menu(char, shown):
    live = live_save(char)
    hint = "Enter = live save" if live else "no live save"
    answer = input(f"Backup number to view ({hint}): ").strip()
    if not answer:
        if live:
            details_screen(Save(live), editable=True)
        return
    slot = ask_one_from(shown, answer)
    game = newest_game(slot) if slot else None
    if game:
        details_screen(Save(game), editable=False)


def ask_one_from(items, answer):
    chosen = numbers(answer, len(items))
    return items[chosen[0] - 1] if len(chosen) == 1 else None


def value_text(save, f, changes):
    old = save.get(f)
    return f"{old} -> {changes[f]}" if f in changes and changes[f] != old else str(old)


def print_details(save, changes):
    s = save
    print(f"{s.name}   {s.path}  ({stamp(s.path)})")
    print(f"level {s.num(PC_LEVEL, 'h')}, turn {s.num(TURN)}, exp {s.num(EXP, 'q')}, "
          f"saved {s.num(SAVE_COUNT)} times\n")
    print(f"     {'Attribute':<12} {'now':>10} {'max':>10} {'marks':>6}")
    for i, (now, top) in enumerate(ATTR_ROWS):
        print(f"{i + 1:3}. {now.label:<12} {value_text(s, now, changes):>10} "
              f"{value_text(s, top, changes):>10} {s.num(ATTR_MARKS + 4 * i):>6}")
    print()
    for i, (f,) in enumerate(OTHER_ROWS, len(ATTR_ROWS) + 1):
        print(f"{i:3}. {f.label:<18} {value_text(s, f, changes)}")
    start = [s.num(STARTING_PIETY + 8 * i, "q") for i in range(3)]
    print(f"\nStarting piety C/N/L {start[0]}/{start[1]}/{start[2]}, "
          f"corruption points {s.num(CORRUPTION, 'q')}, cats killed {s.num(CATS)}, "
          f"crowned {'yes' if s.num(IS_CROWNED) else 'no'}, birth omen {s.num(BIRTH_OMEN)}")


def details_screen(save, editable):
    changes = {}
    while True:
        clear()
        print_details(save, changes)
        if not editable:
            print("\nRead-only (a backup). Reload it to edit.  Enter = back")
            show_messages()
            input()
            return
        pending = f"  {len(changes)} unsaved change(s)" if changes else ""
        print(f"\nNumber = edit   s = save   d = discard   Enter = back{pending}")
        show_messages()
        answer = input("> ").strip().lower()
        if answer == "s" and changes:
            if not live_save(save.path.stem):
                say("The live save is gone (ADOM opened it?). Nothing written.")
                continue
            backup = save_edits(save, changes)
            say(f"Saved. Restore point: '{backup}' in backups.")
            return
        if answer == "d" or (answer == "" and changes and confirm_discard()):
            say("Changes discarded.")
            return
        if answer == "" and not changes:
            return
        if answer.isdigit() and 1 <= int(answer) <= len(ROWS):
            for f in ROWS[int(answer) - 1]:
                edit_field(save, f, changes)
            for now, top in ATTR_ROWS:         # max can never be below the current value
                value = changes.get(now, save.get(now))
                if value > changes.get(top, save.get(top)):
                    changes[top] = value


def confirm_discard():
    print("Discard unsaved changes? (y/n)")
    return key() == "y"


def edit_field(save, f, changes):
    current = changes.get(f, save.get(f))
    text = input(f"{f.label} ({f.low} to {f.high}, Enter keeps {current}): ").strip()
    if not text:
        return
    try:
        value = int(text)
    except ValueError:
        say(f"Not a number: {text}")
        return
    if not f.low <= value <= f.high:
        say(f"{f.label} must be {f.low} to {f.high}.")
        return
    if value == save.get(f):
        changes.pop(f, None)
    else:
        changes[f] = value


def open_folder():
    if os.name == "nt":
        os.startfile(SAVEDG)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(SAVEDG)])


auto_on = threading.Event()
watcher_skip = threading.Event()       # set when this script itself wrote files


def stamps():
    result = {}
    try:
        for f in SAVEDG.iterdir():
            if is_game(f):
                result[f.stem] = max(result.get(f.stem, 0), f.stat().st_mtime)
    except FileNotFoundError:          # the game is rotating files
        return None
    return result


def watcher():
    """While switched on, keep a backup of every new save or autosave."""
    last = None
    while True:
        time.sleep(2)
        if not auto_on.is_set() or watcher_skip.is_set():
            watcher_skip.clear()
            last = None
            continue
        now = stamps()
        if now is None:
            continue
        if last is not None:
            for char, t in now.items():
                if last.get(char) != t:
                    time.sleep(2)
                    try:
                        store(char, "auto " + default_name())
                        say(f"Autosave captured: {char}")
                    except (SaveError, OSError) as e:
                        say(f"Autosave capture failed: {e}")
        last = stamps() or now


def main():
    threading.Thread(target=watcher, daemon=True).start()
    try:
        main_screen()
    except (KeyboardInterrupt, EOFError):
        pass


if __name__ == "__main__":
    main()
