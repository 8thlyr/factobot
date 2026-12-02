#!/usr/bin/env python3
"""Build the tested red, green and 16-lab science block from a chosen anchor.

The block is the one in `references/science.md`: red cells, the trunks through
the block, the green strip and feed belt, the 16-lab chain and the mall. This
script reads that build order, moves every coordinate by the anchor tile, and
runs the `fac` commands, walking the standing spots the reference tested. It
does not build power, smelting or oil; those must already reach the anchor.

    python3 .../scripts/science-block.py ANCHOR_X ANCHOR_Y [--no-mall] [--check] [--dry-run] [--force]

ANCHOR_X and ANCHOR_Y are the iron trunk tile where the block starts, the
reference's `@`. The reference's coordinates are for that tile at (0, 0).
`--check` only reads the inventory; a real run checks it first and stops once
with the missing buildings instead of failing one place at a time.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
REFERENCE = SKILL / "references" / "science.md"
COORD = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?![\w.])")
SECTION = re.compile(r"^### (\d+)\.")
SKIP = ("fac insert ", "fac take ", "fac inspect ", "fac research ", "fac screenshot ")

# `place` needs the body within build reach of the building's nearest edge
# (decision 35, docs/protocol.md), which is 10 tiles. A walk ends up to its
# `within` (default 1) tile short of the spot asked for, so the body may stand
# 1 tile farther away than planned. Keep every planned spot within 9 tiles and
# even a short walk still places in reach.
BUILD_REACH = 10.0
WALK_SHORTFALL = 1.0
SAFE_REACH = BUILD_REACH - WALK_SHORTFALL
# A long `place --to` is split into segments of at most this many tiles. The
# line job walks beside the segment, so only the first tile must be in reach.
LINE_SEGMENT = 24


Point = tuple[float, float]


def point(text: str) -> Point:
    x, y = text.split(",")
    return float(x), float(y)


def coords(p: Point) -> str:
    return f"{p[0]:g},{p[1]:g}"


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def standing_spot(target: Point, stand: Point | None) -> Point:
    """A spot that leaves room for a walk to stop a tile short."""
    if stand is None:
        return target[0] + 3.0, target[1]
    dx = stand[0] - target[0]
    dy = stand[1] - target[1]
    length = math.hypot(dx, dy)
    step = SAFE_REACH - WALK_SHORTFALL
    return target[0] + dx / length * step, target[1] + dy / length * step


def segments(start: Point, end: Point) -> list[tuple[Point, Point]]:
    """Split a straight tile line into contiguous chunks of LINE_SEGMENT tiles."""
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    steps = int(max(abs(dx), abs(dy)))
    if steps < 1:
        return [(start, end)]
    ux = dx / steps
    uy = dy / steps
    tiles = [start]
    for i in range(1, steps + 1):
        tiles.append((start[0] + ux * i, start[1] + uy * i))
    chunks = [tiles[i : i + LINE_SEGMENT] for i in range(0, len(tiles), LINE_SEGMENT)]
    return [(chunk[0], chunk[-1]) for chunk in chunks]


def plan(commands: list[list[str]]) -> list[tuple[list[str], float | None]]:
    """Insert walks so every placement starts within reach.

    Each step is the command and, for a placement, its distance from the spot
    the body stands on when it runs. A `place --to` ends beside the far end
    (decision 58), so the body is modelled there for the next command, and a
    long line is cut into segments between which that end is within reach.
    """
    steps: list[tuple[list[str], float | None]] = []
    stand: Point | None = None

    def approach(target: Point) -> Point:
        nonlocal stand
        if stand is None or distance(stand, target) > SAFE_REACH:
            stand = standing_spot(target, stand)
            steps.append((["walk", coords(stand), "--wait"], None))
        return stand

    for arguments in commands:
        verb = arguments[0]
        if verb == "walk":
            stand = point(arguments[1])
            steps.append((arguments, None))
            continue
        if verb != "place":
            steps.append((arguments, None))
            continue
        item = arguments[1]
        start = point(arguments[2])
        if "--to" not in arguments:
            here = approach(start)
            steps.append((arguments, distance(here, start)))
            continue
        split = arguments.index("--to")
        end = point(arguments[split + 1])
        tail = arguments[split + 2 :]
        for seg_start, seg_end in segments(start, end):
            here = approach(seg_start)
            steps.append(
                (
                    ["place", item, coords(seg_start), "--to", coords(seg_end), *tail],
                    distance(here, seg_start),
                )
            )
            stand = seg_end
    return steps


def shifted(text: str, ax: float, ay: float) -> str:
    def move(match: re.Match[str]) -> str:
        x = float(match.group(1)) + ax
        y = float(match.group(2)) + ay
        return f"{x:g},{y:g}"

    return COORD.sub(move, text)


def build_order(ax: float, ay: float, mall: bool) -> list[list[str]]:
    """The `fac` argument lists from sections 1 to 11, moved to the anchor."""
    last = 11 if mall else 10
    commands: list[list[str]] = []
    section = 0
    in_code = False
    for line in REFERENCE.read_text().splitlines():
        heading = SECTION.match(line)
        if heading:
            section = int(heading.group(1))
            in_code = False
            continue
        if line.startswith("```sh"):
            in_code = True
            continue
        if line.startswith("```"):
            in_code = False
            continue
        if not in_code or not 1 <= section <= last:
            continue
        if (
            not line.startswith("fac ")
            or line.startswith(SKIP)
            or "<" in line
            or ">" in line
        ):
            continue
        args = shifted(line[len("fac ") :], ax, ay).split()
        if args:
            commands.append(args)
    return commands


def required(commands: list[list[str]]) -> Counter[str]:
    """Building counts the block places one at a time.

    Rows (`--to`) are left out: belts and pipes are counted by the trunk and
    feed-belt supply, and the script cannot know what the agent already laid.
    """
    counts: Counter[str] = Counter()
    for arguments in commands:
        if arguments[0] == "place" and "--to" not in arguments:
            counts[arguments[1]] += 1
    return counts


def carried() -> dict[str, int] | None:
    result = subprocess.run(
        ["fac", "inventory"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if isinstance(data.get("result"), dict):
        data = data["result"]
    items = data.get("inventory")
    if not isinstance(items, list):
        return None
    return {
        item["name"]: int(item["count"])
        for item in items
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def preflight(commands: list[list[str]], force: bool) -> bool:
    """Stop once with the missing buildings instead of failing one place at a time."""
    need = required(commands)
    have = carried()
    if have is None:
        print(
            "could not read the inventory; run it anyway and watch the first failures"
        )
        return True
    missing = []
    fast_need = need.get("fast-inserter", 0)
    basic_need = need.get("inserter", 0)
    fast_have = have.get("fast-inserter", 0)
    basic_have = have.get("inserter", 0)
    for item, count in sorted(need.items()):
        if item == "fast-inserter" or (item == "inserter" and fast_need):
            continue
        short = count - have.get(item, 0)
        if short > 0:
            missing.append(f"{item} {short}")
    if fast_need and fast_have + basic_have < fast_need + basic_need:
        missing.append(
            f"fast-inserter or inserter {fast_need + basic_need - fast_have - basic_have}"
        )
    if not missing:
        return True
    print("craft these before the block:", ", ".join(missing))
    if force:
        print("--force: placing anyway")
        return True
    return False


def run(arguments: list[str], dry_run: bool, reach: float | None = None) -> None:
    command = ["fac", *arguments]
    if dry_run:
        note = f"  # {reach:.1f} tiles from the body" if reach is not None else ""
        print(" ".join(command) + note)
        return
    print(" ".join(command), flush=True)
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode == 0:
        return
    # Before fast inserters are researched, the lab chain uses basic inserters.
    if arguments[0] == "place" and arguments[1] == "fast-inserter":
        retry = ["place", "inserter", *arguments[2:]]
        print("no fast inserter yet; placing a basic inserter", flush=True)
        run(retry, dry_run)
        return
    raise SystemExit(f"failed: {result.returncode}: {' '.join(command)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "anchor_x", type=float, help="iron trunk tile x where the block starts"
    )
    parser.add_argument(
        "anchor_y", type=float, help="iron trunk tile y where the block starts"
    )
    parser.add_argument("--no-mall", action="store_true", help="stop before the mall")
    parser.add_argument(
        "--dry-run", action="store_true", help="print the commands, run none"
    )
    parser.add_argument(
        "--check", action="store_true", help="only check the inventory, place nothing"
    )
    parser.add_argument(
        "--force", action="store_true", help="place even when the inventory is short"
    )
    args = parser.parse_args()
    if shutil.which("fac") is None and not args.dry_run:
        parser.error("fac is not on PATH; run this inside the factobot sandbox")
    if not REFERENCE.is_file():
        parser.error(f"no {REFERENCE}")
    commands = build_order(args.anchor_x, args.anchor_y, not args.no_mall)
    steps = plan(commands)
    print(
        f"{len(steps)} commands for anchor {args.anchor_x:g},{args.anchor_y:g}",
        flush=True,
    )
    if args.check:
        return 0 if preflight(commands, args.force) else 1
    if not args.dry_run and not preflight(commands, args.force):
        return 1
    for arguments, reach in steps:
        run(arguments, args.dry_run, reach)
    return 0


if __name__ == "__main__":
    sys.exit(main())
