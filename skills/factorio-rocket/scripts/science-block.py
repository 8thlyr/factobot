#!/usr/bin/env python3
"""Build the tested red, green and 16-lab science block from a chosen anchor.

The block is the one in `references/science.md`: red cells, the trunks through
the block, the green strip and feed belt, the 16-lab chain and the mall. This
script reads that build order, moves every coordinate by the anchor tile, and
runs the `fac` commands, walking the standing spots the reference tested. It
does not build power, smelting or oil; those must already reach the anchor.

    python3 .../scripts/science-block.py ANCHOR_X ANCHOR_Y [--no-mall] [--dry-run]

ANCHOR_X and ANCHOR_Y are the iron trunk tile where the block starts, the
reference's `@`. The reference's coordinates are for that tile at (0, 0).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
REFERENCE = SKILL / "references" / "science.md"
COORD = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?![\w.])")
SECTION = re.compile(r"^### (\d+)\.")
SKIP = ("fac insert ", "fac take ", "fac inspect ", "fac research ", "fac screenshot ")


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
        if not line.startswith("fac ") or line.startswith(SKIP) or "<" in line or ">" in line:
            continue
        args = shifted(line[len("fac ") :], ax, ay).split()
        if args:
            commands.append(args)
    return commands


def run(arguments: list[str], dry_run: bool) -> None:
    command = ["fac", *arguments]
    if dry_run:
        print(" ".join(command))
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
    parser.add_argument("anchor_x", type=float, help="iron trunk tile x where the block starts")
    parser.add_argument("anchor_y", type=float, help="iron trunk tile y where the block starts")
    parser.add_argument("--no-mall", action="store_true", help="stop before the mall")
    parser.add_argument("--dry-run", action="store_true", help="print the commands, run none")
    args = parser.parse_args()
    if shutil.which("fac") is None and not args.dry_run:
        parser.error("fac is not on PATH; run this inside the factobot sandbox")
    if not REFERENCE.is_file():
        parser.error(f"no {REFERENCE}")
    commands = build_order(args.anchor_x, args.anchor_y, not args.no_mall)
    print(f"{len(commands)} commands for anchor {args.anchor_x:g},{args.anchor_y:g}", flush=True)
    for arguments in commands:
        run(arguments, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
