"""The science block's dry run keeps every placement within build reach.

Build reach is 10 tiles (docs/protocol.md, decision 35) and a walk stops up to
1 tile short, so the script plans every spot within 9 tiles.
"""

import math
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills"
    / "factorio-rocket"
    / "scripts"
    / "science-block.py"
)
BUILD_REACH = 10.0
WALK_SHORTFALL = 1.0
SAFE_REACH = BUILD_REACH - WALK_SHORTFALL
LINE_SEGMENT = 24

Point = tuple[float, float]


def point(text: str) -> Point:
    x, y = text.split(",")
    return float(x), float(y)


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def dry_run(anchor: tuple[int, int]) -> list[tuple[list[str], float | None]]:
    """Each command the script would run, with its printed reach note if any."""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, anchor), "--dry-run"],
        capture_output=True,
        text=True,
        check=True,
    )
    steps: list[tuple[list[str], float | None]] = []
    for line in result.stdout.splitlines():
        command, _, comment = line.partition("#")
        arguments = command.split()
        if not arguments or arguments[0] != "fac":
            continue
        note = None
        if comment.strip().endswith("tiles from the body"):
            note = float(comment.split()[0])
        steps.append((arguments[1:], note))
    return steps


@pytest.mark.parametrize("anchor", [(0, 0), (-5, 5)])
def test_every_place_is_within_reach(anchor: tuple[int, int]) -> None:
    stand: Point | None = None
    placements = 0
    for arguments, _ in dry_run(anchor):
        if arguments[0] == "walk":
            stand = point(arguments[1])
            continue
        if arguments[0] != "place":
            continue
        assert stand is not None, "a place with no walk to stand on before it"
        start = point(arguments[2])
        assert distance(stand, start) <= SAFE_REACH, arguments
        placements += 1
        if "--to" in arguments:
            end = point(arguments[arguments.index("--to") + 1])
            stand = end
    assert placements > 130


@pytest.mark.parametrize("anchor", [(0, 0), (-5, 5)])
def test_dry_run_prints_each_place_and_its_standing_distance(
    anchor: tuple[int, int],
) -> None:
    stand: Point | None = None
    for arguments, note in dry_run(anchor):
        if arguments[0] == "walk":
            stand = point(arguments[1])
            continue
        if arguments[0] != "place":
            continue
        assert stand is not None and note is not None, arguments
        assert note == pytest.approx(distance(stand, point(arguments[2])), abs=0.05)
        if "--to" in arguments:
            stand = point(arguments[arguments.index("--to") + 1])


@pytest.mark.parametrize("anchor", [(0, 0), (-5, 5)])
def test_long_rows_are_segmented(anchor: tuple[int, int]) -> None:
    row_tiles = []
    for arguments, _ in dry_run(anchor):
        if arguments[0] == "place" and "--to" in arguments:
            start = point(arguments[2])
            end = point(arguments[arguments.index("--to") + 1])
            row_tiles.append(int(max(abs(end[0] - start[0]), abs(end[1] - start[1]))))
    assert row_tiles, "the block has belt rows"
    assert max(row_tiles) <= LINE_SEGMENT
