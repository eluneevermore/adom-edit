#!/usr/bin/env python3
"""Show hidden values (piety, alignment stones, potential attributes ...)
from an ADOM 3.3.4 save. Read-only: the save file is never changed.

  adom_stats.py               every character in the savedg folder
  adom_stats.py FILE_OR_DIR   one save file, or the newest save in a slot folder

Offsets come from savadomer (https://gitlab.com/mikesc/savadomer, doc/format.md).
"""
import struct
import sys
import time
from pathlib import Path

from adom_saves import SAVEDG

ATTRS = ["St", "Le", "Wi", "Dx", "To", "Ch", "Ap", "Ma", "Pe"]
GODS = ["chaotic", "neutral", "lawful"]

# offsets inside the save (player section, fixed in 3.3.4)
NAME = 16
PC_LEVEL = 4121084
TURN = 4121086
EXP = 4121122
ATTRIBUTES = 4121190
POTENTIAL = 4121226
TRAIN_MARKS = 4121334
LVNF_TAG = 4121646
SATIATION = 4759386
ALIGNMENT_STONES = 4759466
PIETY = 4759470
STARTING_PIETY = 4759494
CAT_KILLS = 4759522
SAVE_COUNT = 4759910
IS_CROWNED = 4759918
CORRUPTION = 4759946
BIRTH_OMEN = 4760125
BASE_SPEED = 4760165


def is_game(f):
    return f.suffix in (".svg", ".bak") or f.suffix.startswith(".au")


def newest_game(files):
    games = [f for f in files if f.is_file() and is_game(f)]
    return max(games, key=lambda f: f.stat().st_mtime) if games else None


def read(path):
    data = path.read_bytes()
    if data[0:4] != b"ADOM" or data[8:12] != b"PLYR" or data[LVNF_TAG:LVNF_TAG + 4] != b"LVNF":
        raise ValueError("not an ADOM 3.3.4 save (section tags are not where expected)")
    return data


def one(data, pos, fmt):
    return struct.unpack_from("<" + fmt, data, pos)[0]


def many(data, pos, fmt, n):
    return struct.unpack_from(f"<{n}{fmt}", data, pos)


def show(path):
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))
    print(f"== {path}  ({when})")
    try:
        d = read(path)
    except (OSError, ValueError, struct.error) as e:
        print(f"   cannot read: {e}\n")
        return
    name = d[NAME:NAME + 13].split(b"\0")[0].decode("latin-1")
    print(f"   {name}, level {one(d, PC_LEVEL, 'h')}, turn {one(d, TURN, 'i')}, "
          f"exp {one(d, EXP, 'q')}, saved {one(d, SAVE_COUNT, 'i')} times")

    print(f"   Alignment stones: {one(d, ALIGNMENT_STONES, 'i')}")
    piety, start = many(d, PIETY, "q", 3), many(d, STARTING_PIETY, "q", 3)
    for god, p, s in zip(GODS, piety, start):
        print(f"   Piety {god:8} {p:8}   (start {s})")

    print("        " + "".join(f"{a:>5}" for a in ATTRS))
    for label, pos in (("now", ATTRIBUTES), ("max", POTENTIAL), ("marks", TRAIN_MARKS)):
        print(f"   {label:5}" + "".join(f"{v:5}" for v in many(d, pos, "i", 9)))

    print(f"   Corruption points {one(d, CORRUPTION, 'q')}, satiation {one(d, SATIATION, 'i')}, "
          f"base speed {one(d, BASE_SPEED, 'i')}")
    print(f"   Cats killed {one(d, CAT_KILLS, 'i')}, crowned {'yes' if one(d, IS_CROWNED, 'i') else 'no'}, "
          f"birth omen {one(d, BIRTH_OMEN, 'i')}\n")


def main():
    if len(sys.argv) > 1:
        target = Path(sys.argv[1]).expanduser()
        path = newest_game(target.iterdir()) if target.is_dir() else target
        if not path:
            raise SystemExit(f"No save file in {target}")
        show(path)
        return
    files = list(SAVEDG.iterdir())
    for char in sorted({f.stem for f in files if is_game(f)}):
        show(newest_game(f for f in files if f.stem == char))


if __name__ == "__main__":
    main()
