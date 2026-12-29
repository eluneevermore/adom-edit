#!/usr/bin/env python3
"""ADOM save slots. Keeps running; press a key for each command.

Set the ADOM_SAVEDG environment variable if your savedg folder is elsewhere.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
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
SLOTS = HOME / "adom_slots"


def find_savedg():
    env = os.environ.get("ADOM_SAVEDG")
    if env:
        return Path(env)
    found = [p for p in CANDIDATES if p.is_dir()]
    if not found:
        raise SystemExit("savedg folder not found. Set ADOM_SAVEDG to its path.")
    return max(found, key=lambda p: p.stat().st_mtime)


SAVEDG = find_savedg()


def files_of(folder, char):
    """All files of one character: Name.svg, Name.bak, Name.au1 ..."""
    return [f for f in folder.iterdir() if f.is_file() and f.stem == char]


def characters():
    return sorted({f.stem for f in SAVEDG.iterdir() if f.suffix == ".svg" or f.suffix.startswith(".au")})


messages = []          # results to show after the screen is redrawn


def say(text):
    messages.append(text)


def clear():
    if sys.stdout.isatty():
        print("\033[2J\033[3J\033[H", end="", flush=True)


def is_game(f):
    return f.suffix == ".svg" or f.suffix.startswith(".au")


def slots():
    """All slots of all characters, newest first."""
    if not SLOTS.is_dir():
        return []
    found = [s for c in SLOTS.iterdir() if c.is_dir()
             for s in c.iterdir() if s.is_dir() and not s.name.startswith(".")]
    return sorted(found, key=lambda s: s.stat().st_mtime, reverse=True)


def created(slot):
    """When the slot was saved (renaming keeps it)."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(slot.stat().st_mtime))


def title(slot):
    return f"{created(slot)}  [{slot.parent.name}] {slot.name}"


def pick(items, what, show=str, group=None):
    """Numbered choice. Enter cancels."""
    if not items:
        say(f"No {what} found.")
        return None
    heading = None
    for i, item in enumerate(items, 1):
        if group and group(item) != heading:
            heading = group(item)
            print(f"\n{heading}")
        print(f"  {i}. {show(item)}")
    answer = input(f"Number of {what} (Enter = cancel): ").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(items):
        return items[int(answer) - 1]
    return None


def default_name():
    return time.strftime("%Y-%m-%d %H-%M-%S")


def clean(name):
    return "".join(c for c in name if c.isalnum() or c in "-_ ()").strip()


def store(char, name):
    """Copy the character into the slot, replacing a slot of the same name."""
    files = files_of(SAVEDG, char)
    if not files:
        say("Nothing to save. Did the game write a save yet?")
        return
    dest = SLOTS / char / name
    temp = SLOTS / char / ".temp"
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    for f in files:
        shutil.copy2(f, temp / f.name)
    shutil.rmtree(dest, ignore_errors=True)
    temp.rename(dest)
    os.utime(dest)
    say(f"Saved: [{char}] {name}")


def cmd_save():
    chars = characters()
    char = chars[0] if len(chars) == 1 else pick(chars, "character")
    if not char:
        return
    old = [s for s in slots() if s.parent.name == char]
    target = pick(["New slot"] + old, "slot",
                  lambda s: s if isinstance(s, str) else f"Overwrite {created(s)}  {s.name}")
    if target is None:
        return
    if target == "New slot":
        auto = default_name()
        name = clean(input(f"Name (Enter = {auto}): ")) or auto
        if (SLOTS / char / name).exists():
            name = f"{name} ({auto})"
    else:
        name = target.name
    store(char, name)


def load(slot):
    char = slot.parent.name
    # Read the slot first, so the undo copy below cannot disturb it.
    data = [(f.name, f.read_bytes(), f.stat().st_mtime, is_game(f))
            for f in slot.iterdir()]
    if files_of(SAVEDG, char):
        store(char, "undo (before last load)")
        for f in files_of(SAVEDG, char):
            f.unlink()
    for name, content, mtime, _ in data:
        (SAVEDG / name).write_bytes(content)
        os.utime(SAVEDG / name, (mtime, mtime))
    games = [d for d in data if d[3]]
    if games:          # a newer autosave becomes the game ADOM loads
        newest = max(games, key=lambda d: d[2])
        (SAVEDG / f"{char}.svg").write_bytes(newest[1])
    say(f"Loaded: {title(slot)}. Now restore the game in ADOM.")


def pick_slot(what):
    """Slots grouped by character, newest first within each group."""
    ordered = sorted(slots(), key=lambda s: s.parent.name.lower())  # stable sort
    return pick(ordered, what, lambda s: f"{created(s)}  {s.name}",
                group=lambda s: s.parent.name)


def cmd_reload():
    slot = pick_slot("save to load")
    if slot:
        load(slot)


def rename(slot):
    name = clean(input("New name (Enter = cancel): "))
    if not name or name == slot.name:
        return
    dest = slot.with_name(name)
    # samefile: allows changing only upper/lower case on a Mac
    if dest.exists() and not dest.samefile(slot):
        say(f"A save called '{name}' already exists.")
        return
    slot.rename(dest)
    say(f"Renamed to: {name}")


def cmd_list():
    slot = pick_slot("save to manage")
    if not slot:
        return
    print(f"{title(slot)}: (l)oad  (r)ename  (d)elete  other = cancel")
    action = key()
    if action == "l":
        load(slot)
    elif action == "r":
        rename(slot)
    elif action == "d":
        print("Delete it? (y/n)")
        if key() == "y":
            shutil.rmtree(slot)
            say("Deleted.")


def cmd_open():
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    if os.name == "nt":
        os.startfile(SAVEDG)
    else:
        subprocess.run([opener, str(SAVEDG)])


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


auto_on = threading.Event()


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
    """While switched on, keep a copy of every new save or autosave."""
    last = None
    while True:
        time.sleep(2)
        if not auto_on.is_set():
            last = None
            continue
        now = stamps()
        if now is None:
            continue
        if last is not None:
            for char, t in now.items():
                if last.get(char) != t:
                    time.sleep(2)
                    store(char, "auto " + default_name())
        last = stamps() or now


def main():
    print(f"Save folder: {SAVEDG}")
    threading.Thread(target=watcher, daemon=True).start()
    actions = {"r": cmd_reload, "s": cmd_save, "l": cmd_list, "o": cmd_open}
    while True:
        clear()
        print(f"Save folder: {SAVEDG}")
        state = "ON" if auto_on.is_set() else "off"
        print(f"\n(s)ave  (r)eload  (l)ist  (o)pen folder  "
              f"(a)utosave capture: {state}  (q)uit")
        while messages:
            print(messages.pop(0))
        try:
            cmd = key()
            if cmd == "q":
                break
            if cmd == "a":
                auto_on.clear() if auto_on.is_set() else auto_on.set()
            elif cmd in actions:
                clear()
                actions[cmd]()
        except (KeyboardInterrupt, EOFError):
            break
        except OSError as e:
            say(f"File error: {e}")


if __name__ == "__main__":
    main()
