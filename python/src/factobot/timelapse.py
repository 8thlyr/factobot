"""A timelapse of a world: camera frames of the factory at a steady game-time
interval, and a video made from them (decision 89).

Capture asks the dev socket where the player force's buildings stand, moves the
picture's frame toward the box around the densest of them, and renders that
frame with the camera at noon. Each frame goes to `timelapse/frame-NNNNNN.png`
in the run directory with one line in `timelapse/frames.jsonl`: its tick, area,
building counts and the science and rocket milestones so far, which the video
turns into captions.

    python -m factobot.timelapse capture RUN_DIR [--every 30]   # attach to a running world
    python -m factobot.timelapse render RUN_DIR -o out.mp4      # make the video

A playtest started with `--timelapse SECONDS` captures as it runs, and also
films the first rocket launch into `timelapse/launch/` (decision 95). The video
has its own camera: it crops and enlarges the frames to follow the factory the
agent built (from the run's `world/calls.jsonl`), eases between aims so it never
jumps, and gives each frame time by how much the factory grew in it (decision
90). It ends on the launch clip when the run has one.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import time
from bisect import bisect_right
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from factobot.client import Client, FactobotError

TICKS_PER_SECOND = 60
# Pixels per tile at zoom 1.
TILE_PX = 32
FRAME_SIZE = (1920, 1080)
# Tiles of ground left around the factory.
MARGIN = 12.0
# The smallest frame, in tiles: zoom 1 on a 1920x1080 picture.
MIN_WIDTH = 60.0
# Share of the way a frame edge moves out toward the factory's edge per frame,
# so a new part of the factory zooms the picture out over a few frames instead
# of in one jump, and the slower share it moves in when the factory's box lies
# inside it, so the picture never pumps in and out.
GROW_RATE = 0.35
SHRINK_RATE = 0.08
# The frame holds the densest map chunks that together hold this share of the
# buildings. The rest are far outposts and the pole, pipe and belt lines to them:
# framing them too left the factory itself in a corner of an empty picture (seed
# 1, 2026-11-14: an oil outpost 250 tiles east held 2% of the buildings).
CORE_SHARE = 0.9
CHUNK_TILES = 32

# Building counts each frame records; types, except the names after them.
COUNTED_TYPES = (
    "mining-drill",
    "furnace",
    "assembling-machine",
    "lab",
    "transport-belt",
    "inserter",
    "boiler",
    "generator",
    "solar-panel",
    "rocket-silo",
)
COUNTED_NAMES = ("pumpjack", "oil-refinery", "chemical-plant")

# One dev `lua` call per frame: per map chunk, the count and box of the player
# force's buildings (not its character), keyed "x,y"; the character's position;
# the building counts. Read only: it changes nothing in the world.
FRAME_LUA = (
    "local s = game.surfaces[1] "
    "local chunks = {} "
    'for _, e in pairs(s.find_entities_filtered{force = "player"}) do '
    'if e.type ~= "character" then '
    "local p = e.position "
    f"local k = math.floor(p.x / {CHUNK_TILES}) .. ',' .. math.floor(p.y / {CHUNK_TILES}) "
    "local c = chunks[k] "
    "if c == nil then chunks[k] = {1, p.x, p.y, p.x, p.y} else c[1] = c[1] + 1 "
    "if p.x < c[2] then c[2] = p.x end if p.y < c[3] then c[3] = p.y end "
    "if p.x > c[4] then c[4] = p.x end if p.y > c[5] then c[5] = p.y end end end end "
    "local counts = {} "
    "for _, k in pairs({"
    + ", ".join(f'"{name}"' for name in COUNTED_TYPES)
    + '}) do counts[k] = s.count_entities_filtered{force = "player", type = k} end '
    "for _, k in pairs({"
    + ", ".join(f'"{name}"' for name in COUNTED_NAMES)
    + '}) do counts[k] = s.count_entities_filtered{force = "player", name = k} end '
    'local body = s.find_entities_filtered{type = "character", limit = 1}[1] '
    "return {tick = game.tick, chunks = chunks, counts = counts, "
    "body = body and {body.position.x, body.position.y} or {0, 0}}"
)

# The launch clip (decision 95). The 30 s frames never catch the rocket in
# flight: it stands in the silo about 14 s after the launch order, is out of
# sight by 17 s, and the game counts the launch at about 19 s. Once armed, the
# mod (launch_clip.lua) has the camera render the silo on its own ticks from
# the launch order until the rocket has left the picture; the runner then moves
# the shots to `timelapse/launch/` with their own `frames.jsonl`.
LAUNCH_DIR = "launch"
CAMERA_PLAYER = "factobot-camera"
# Where the mod writes the shots, under the camera client's script-output.
LAUNCH_SHOTS = "factobot/launch/"
# Zoom 0.5 on 1920x1080 shows 120 x 67.5 tiles; the silo sits 14 tiles below
# the centre, so the rocket stays in sight for its first 50 tiles of climb.
LAUNCH_ZOOM = 0.5
LAUNCH_LIFT = 14.0
# Ticks between shots while the rocket stands in the silo (7.5 a game second,
# one a video frame at the landscape cut's 4 times speed), and once it rises
# (30 a second, one a video frame at real speed). On the 2.5 million tick
# factory of a finished run the camera wrote 8 to 9 JPEGs a second, so it falls
# up to about 10 s behind and catches up after the rocket has gone; the game
# does not wait for it.
LAUNCH_EVERY = 8
LAUNCH_FLYING_EVERY = 2
# Ticks after the order when the mod stops filming whatever happens: the
# rocket is out of the picture by about 1030.
LAUNCH_LIMIT = 1500
# JPEG quality of the shots: a JPEG is a quarter of the PNG's size and the
# camera writes it faster.
LAUNCH_QUALITY = 90
# Seconds of wall time the runner waits, after the run ends, for the camera to
# write the shots, before it stops the world anyway.
LAUNCH_WAIT = 120.0
LAUNCH_ARM_LUA = (
    "storage.launch_clip = {"
    f'player = "{CAMERA_PLAYER}", path = "{LAUNCH_SHOTS}", '
    f"width = {FRAME_SIZE[0]}, height = {FRAME_SIZE[1]}, zoom = {LAUNCH_ZOOM}, "
    f"lift = {LAUNCH_LIFT}, every = {LAUNCH_EVERY}, flying_every = {LAUNCH_FLYING_EVERY}, "
    f"limit = {LAUNCH_LIMIT}, quality = {LAUNCH_QUALITY}, shots = {{}}}}"
)
# Autosaves of a run with --timelapse are armed too, so a run from a save
# without it disarms.
LAUNCH_DISARM_LUA = "storage.launch_clip = nil"
# The filming so far, or false before a launch order. Read only.
LAUNCH_READ_LUA = (
    "local c = storage.launch_clip "
    "if not (c and c.started) then return false end "
    "return {done = c.done == true, error = c.error, center = c.center, "
    "silo = c.silo_position, zoom = c.zoom, width = c.width, height = c.height, "
    "shots = c.shots}"
)
# The end of a JPEG file.
_JPEG_END = b"\xff\xd9"


@dataclass(frozen=True)
class Box:
    """A map area in tiles: left, top, right, bottom."""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)


def _fit(box: Box, aspect: float, min_width: float) -> Box:
    """`box` widened or heightened about its centre to `aspect` and at least `min_width`."""
    width = max(box.width, box.height * aspect, min_width)
    height = width / aspect
    x, y = box.center
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def core_box(chunks: dict[str, list[float]] | list[Any], share: float = CORE_SHARE) -> Box | None:
    """The box around the buildings in the fewest, densest chunks that hold `share`
    of them all. `chunks` maps a chunk to `[count, left, top, right, bottom]` of
    its buildings; Lua writes an empty table as a list."""
    if not chunks:
        return None
    assert isinstance(chunks, dict)
    densest = sorted(chunks.items(), key=lambda item: (-item[1][0], item[0]))
    total = sum(stats[0] for _, stats in densest)
    kept: list[list[float]] = []
    for _, stats in densest:
        kept.append(stats)
        if sum(held[0] for held in kept) >= share * total:
            break
    return Box(
        min(stats[1] for stats in kept),
        min(stats[2] for stats in kept),
        max(stats[3] for stats in kept),
        max(stats[4] for stats in kept),
    )


def next_frame(
    previous: Box | None,
    buildings: Box | None,
    body: tuple[float, float],
    *,
    aspect: float = FRAME_SIZE[0] / FRAME_SIZE[1],
    margin: float = MARGIN,
    min_width: float = MIN_WIDTH,
    grow: float = GROW_RATE,
    shrink: float = SHRINK_RATE,
) -> Box:
    """The map area the next frame shows.

    The goal is the buildings' box with `margin` around it (the area around the
    body before anything is built). The first frame is the goal at `aspect` and
    at least `min_width` tiles across. After that each edge moves `grow` of the
    way out to the goal's edge when the goal lies beyond it, and `shrink` of the
    way in when it lies inside, and the frame then widens or heightens to
    `aspect`: the picture zooms out quickly and smoothly as the factory grows,
    and settles in slowly when it can.
    """
    if buildings is None:
        x, y = body
        goal = Box(x, y, x, y)
    else:
        goal = Box(
            buildings.left - margin,
            buildings.top - margin,
            buildings.right + margin,
            buildings.bottom + margin,
        )
    fitted = _fit(goal, aspect, min_width)
    if previous is None:
        return fitted

    def toward(old: float, out: float, settled: float, outward: float) -> float:
        # Out to the factory's edge; in only as far as the whole goal at `aspect`,
        # so an edge the aspect holds out does not creep in while another grows.
        if (out - old) * outward > 0:
            return old + grow * (out - old)
        if (settled - old) * outward < 0:
            return old + shrink * (settled - old)
        return old

    moved = Box(
        toward(previous.left, goal.left, fitted.left, -1),
        toward(previous.top, goal.top, fitted.top, -1),
        toward(previous.right, goal.right, fitted.right, 1),
        toward(previous.bottom, goal.bottom, fitted.bottom, 1),
    )
    return _fit(moved, aspect, min_width)


def dev_socket(run_dir: Path) -> Path:
    """The dev socket of the world a playtest runs in `run_dir`."""
    return run_dir / "world" / "dev" / "dev.sock"


class Capture:
    """Takes a frame of the factory every `every` seconds of game time.

    `poll` is cheap when no frame is due (one `game.tick` read), so a runner can
    call it every few seconds. A frame that fails is logged and the next poll
    tries again; a timelapse must never end the run it records.

    `arm_launch` has the mod film the next rocket launch, and `finish_launch`
    collects that clip before the world stops (decision 95).
    """

    def __init__(
        self,
        dev: Client,
        out_dir: Path,
        every: float,
        size: tuple[int, int] = FRAME_SIZE,
    ) -> None:
        self.dev = dev
        self.dir = out_dir / "timelapse"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.every_ticks = max(1, round(every * TICKS_PER_SECOND))
        self.size = size
        self.index_path = self.dir / "frames.jsonl"
        self.launch_dir = self.dir / LAUNCH_DIR
        self.shots_dir = (
            out_dir / "world" / CAMERA_PLAYER / "write-data" / "script-output" / LAUNCH_SHOTS
        )
        # Shots of the launch clip moved to `launch_dir` so far.
        self.launched = 0
        # Continue a capture that was stopped: same frame numbering and framing.
        earlier = read_frames(self.dir)
        self.count = len(earlier)
        self.box: Box | None = Box(*earlier[-1]["box"]) if earlier else None
        self.next_tick = earlier[-1]["tick"] + self.every_ticks if earlier else 0

    def poll(self) -> dict[str, Any] | None:
        """Take a frame if one is due; returns its record."""
        try:
            if int(self.dev.call("lua", {"code": "game.tick"})) < self.next_tick:
                return None
            return self._frame()
        except (OSError, FactobotError, ValueError) as err:
            print(f"timelapse frame failed: {err}", file=sys.stderr, flush=True)
            return None

    def _frame(self) -> dict[str, Any]:
        seen = self.dev.call("lua", {"code": FRAME_LUA})
        buildings = core_box(seen["chunks"])
        body = (float(seen["body"][0]), float(seen["body"][1]))
        box = next_frame(self.box, buildings, body, aspect=self.size[0] / self.size[1])
        zoom = self.size[0] / (box.width * TILE_PX)
        name = f"frame-{self.count + 1:06d}.png"
        x, y = box.center
        shot = self.dev.call(
            "screenshot",
            {
                "x": x,
                "y": y,
                "zoom": zoom,
                "width": self.size[0],
                "height": self.size[1],
                "path": os.fspath((self.dir / name).absolute()),
            },
        )
        milestones = self.dev.call("milestones")
        record = {
            "frame": self.count + 1,
            "file": name,
            "tick": shot["tick"],
            "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "box": [box.left, box.top, box.right, box.bottom],
            "zoom": zoom,
            "counts": seen["counts"],
            "automated": {
                pack["name"]: pack["first_automated_research"]
                for pack in milestones["packs"]
                if pack.get("first_automated_research") is not None
            },
            "made_by_machine": {
                pack["name"]: pack["made_by_machine"]
                for pack in milestones["packs"]
                if pack["made_by_machine"]
            },
            "rocket_launched_tick": milestones.get("rocket_launched_tick"),
        }
        with self.index_path.open("a") as index:
            index.write(json.dumps(record) + "\n")
        self.count += 1
        self.box = box
        self.next_tick = int(seen["tick"]) + self.every_ticks
        return record

    def arm_launch(self) -> None:
        """Have the mod film the next rocket launch. A failure is logged and the
        run goes on without the clip."""
        try:
            # Shots an earlier world in this run directory left must not pass for new ones.
            shutil.rmtree(self.shots_dir, ignore_errors=True)
            self.dev.call("lua", {"code": LAUNCH_ARM_LUA})
        except (OSError, FactobotError) as err:
            print(f"launch clip not armed: {err}", file=sys.stderr, flush=True)

    def finish_launch(
        self, stop: Callable[[], bool] = lambda: False, wait: float = LAUNCH_WAIT
    ) -> int:
        """Wait while the camera writes the launch clip's shots, moving each to
        `timelapse/launch/` as it lands, until all are there, `wait` seconds have
        passed or `stop()` says so. Returns how many it moved; none when no launch
        was ordered. This runs in the last seconds of a run that took hours, so a
        failure of any kind is logged and ends the wait, keeping the shots moved."""
        self.launched = 0
        try:
            self._collect_launch(time.monotonic() + wait, stop)
        except Exception as err:
            print(
                f"launch clip failed after {self.launched} shots: {type(err).__name__}: {err}",
                file=sys.stderr,
                flush=True,
            )
        return self.launched

    def _collect_launch(self, deadline: float, stop: Callable[[], bool]) -> None:
        clip = self.dev.call("lua", {"code": LAUNCH_READ_LUA})
        if not clip:
            return
        shutil.rmtree(self.launch_dir, ignore_errors=True)
        self.launch_dir.mkdir(parents=True)
        index = self.launch_dir / "frames.jsonl"
        x, y = clip["center"]["x"], clip["center"]["y"]
        half_width = clip["width"] / (2 * TILE_PX * clip["zoom"])
        half_height = clip["height"] / (2 * TILE_PX * clip["zoom"])
        box = [x - half_width, y - half_height, x + half_width, y + half_height]
        silo = [clip["silo"]["x"], clip["silo"]["y"]]
        while True:
            # An empty Lua table reads as an empty object.
            shots = clip["shots"] if isinstance(clip["shots"], list) else []
            while self.launched < len(shots):
                number = self.launched + 1
                source = self.shots_dir / f"shot-{number:05d}.jpg"
                if not _jpeg_written(source):
                    break
                name = f"frame-{number:06d}.jpg"
                shutil.move(source, self.launch_dir / name)
                shot = shots[number - 1]
                record = {
                    "frame": number,
                    "file": name,
                    "tick": shot["tick"],
                    "box": box,
                    "zoom": clip["zoom"],
                    "silo": silo,
                    "rocket_y": shot.get("rocket_y"),
                }
                with index.open("a") as out:
                    out.write(json.dumps(record) + "\n")
                self.launched = number
            if clip["done"] and self.launched == len(shots):
                break
            if time.monotonic() >= deadline or stop():
                print(
                    "stopped waiting for the camera to write the launch clip",
                    file=sys.stderr,
                    flush=True,
                )
                break
            time.sleep(0.25)
            clip = self.dev.call("lua", {"code": LAUNCH_READ_LUA})
        if clip.get("error"):
            print(f"the mod stopped filming the launch: {clip['error']}", file=sys.stderr)
        print(
            f"launch clip: {self.launched} of {len(shots)} shots in {self.launch_dir}",
            file=sys.stderr,
            flush=True,
        )


def _jpeg_written(path: Path) -> bool:
    """Whether the camera has finished writing the JPEG at `path`."""
    try:
        with path.open("rb") as jpeg:
            jpeg.seek(-len(_JPEG_END), os.SEEK_END)
            return jpeg.read() == _JPEG_END
    except OSError:
        return False


def read_frames(directory: Path) -> list[dict[str, Any]]:
    """The records in `directory/frames.jsonl` whose PNG is on disk, in order."""
    index = directory / "frames.jsonl"
    if not index.exists():
        return []
    records = []
    for line in index.read_text().splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # a line cut short when the capture was killed
        if (directory / record["file"]).exists():
            records.append(record)
    return records


def capture(run_dir: Path, every: float, size: tuple[int, int], poll_seconds: float) -> None:
    """Attach to the world a playtest runs in `run_dir` and capture until the run
    has written its summary or the world's dev socket is gone."""
    frames = Capture(Client(dev_socket(run_dir)), run_dir, every, size)
    while dev_socket(run_dir).exists() and not (run_dir / "summary.json").exists():
        record = frames.poll()
        if record is not None:
            print(
                f"frame {record['frame']} at tick {record['tick']} "
                f"({record['box'][2] - record['box'][0]:.0f} tiles across)",
                file=sys.stderr,
                flush=True,
            )
        time.sleep(poll_seconds)
    print("the run ended; capture stops", file=sys.stderr, flush=True)


# A clip shot from a save (`shoot`): the world running at its own speed for a
# few seconds, at a zoom the frames cannot reach, for the video to cut to at a
# moment (decision 97). Shots are JPEGs, like the launch clip's. Square, 240
# tiles a side at zoom 0.5, so either cut's camera can meet it from the
# frames, which it may enlarge 2.5 times, and close in to 80 tiles across.
CLIP_SHOTS = "factobot/clip/"
CLIP_SIZE = (3840, 3840)
CLIP_ZOOM = 0.5
CLIP_EVERY = 2
CLIP_SECONDS = 5.0
# The camera's view, set for every shot; noon, so a clip matches the frames.
CLIP_SHOT_LUA = (
    "game.take_screenshot{{player = '{player}', by_player = '{player}', "
    "position = {{{x}, {y}}}, resolution = {{{width}, {height}}}, zoom = {zoom}, "
    "path = '{path}', quality = {quality}, show_gui = false, show_entity_info = true, "
    "daytime = 0, force_render = true}}"
)
CLIP_BODY_LUA = (
    'local body = game.surfaces[1].find_entities_filtered{type = "character", limit = 1}[1] '
    "return body and {body.position.x, body.position.y} or false"
)


def shoot(
    save: Path,
    out_dir: Path,
    *,
    at: tuple[float, float] | None,
    zoom: float = CLIP_ZOOM,
    size: tuple[int, int] = CLIP_SIZE,
    seconds: float = CLIP_SECONDS,
    every: int = CLIP_EVERY,
    wait: float = 120.0,
) -> Path:
    """Boot `save` with a camera and film `seconds` of game time around `at`
    (the character when None), a shot every `every` ticks, into `out_dir` with
    a `frames.jsonl` like the launch clip's. The camera renders a shot once the
    world steps past its tick; the world waits up to `wait` seconds of wall
    time for each before it steps on, since a camera left 24 square 4K shots
    behind stopped writing them (2026-11-17)."""
    from factobot.harness import start_world

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame-*.jpg"):
        old.unlink()
    with (
        tempfile.TemporaryDirectory(prefix="factobot-clip-") as scratch,
        start_world(save=save, camera=True, run_dir=scratch) as world,
    ):
        world.pause()
        world.lua(LAUNCH_DISARM_LUA)
        found = world.lua(CLIP_BODY_LUA)
        body = (float(found[0]), float(found[1])) if found else None
        if at is None:
            if body is None:
                raise SystemExit(f"{save} has no character to centre on; give --at")
            at = body
        x, y = at
        half_width = size[0] / (2 * TILE_PX * zoom)
        half_height = size[1] / (2 * TILE_PX * zoom)
        box = [x - half_width, y - half_height, x + half_width, y + half_height]
        shots_dir = Path(scratch) / CAMERA_PLAYER / "write-data" / "script-output" / CLIP_SHOTS
        records = []
        for number in range(1, round(seconds * TICKS_PER_SECOND / every) + 1):
            path = f"{CLIP_SHOTS}shot-{number:05d}.jpg"
            world.lua(
                CLIP_SHOT_LUA.format(
                    player=CAMERA_PLAYER,
                    x=x,
                    y=y,
                    width=size[0],
                    height=size[1],
                    zoom=zoom,
                    path=path,
                    quality=LAUNCH_QUALITY,
                )
            )
            records.append(
                {
                    "frame": number,
                    "file": f"frame-{number:06d}.jpg",
                    "tick": world.tick(),
                    "box": box,
                    "zoom": zoom,
                    "body": body,
                }
            )
            world.run_ticks(every)
            source = shots_dir / f"shot-{number:05d}.jpg"
            deadline = time.monotonic() + wait
            while not _jpeg_written(source):
                if time.monotonic() > deadline:
                    raise SystemExit(f"the camera did not write {source} in {wait:.0f} s")
                time.sleep(0.05)
            shutil.move(source, out_dir / records[-1]["file"])
    (out_dir / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    return out_dir


# Captions for the first machine-made pack of each tier labs research with.
PACK_TITLES = {
    "automation-science-pack": "Red science automated",
    "logistic-science-pack": "Green science automated",
    "military-science-pack": "Military science automated",
    "chemical-science-pack": "Blue science automated",
    "production-science-pack": "Purple science automated",
    "utility-science-pack": "Yellow science automated",
    "space-science-pack": "Space science automated",
}
# Captions for the first building of a kind, by its key in a frame's counts.
FIRST_BUILT = (
    ("generator", "Steam power online"),
    ("assembling-machine", "First assembling machine"),
    ("lab", "First lab"),
    ("pumpjack", "Oil pumping"),
    ("oil-refinery", "First oil refinery"),
    ("rocket-silo", "Rocket silo built"),
)


@dataclass(frozen=True)
class Event:
    """A milestone first seen in frame `frame` (an index into the frames), at `tick`."""

    frame: int
    tick: int
    title: str


def milestone_events(frames: Sequence[dict[str, Any]]) -> list[Event]:
    """The milestones the frames show happening, in order.

    What the first frame already holds (a run continued from a save) happened
    before the timelapse and gets no caption.
    """
    if not frames:
        return []

    def reached(record: dict[str, Any]) -> dict[str, int]:
        found = {key: record["tick"] for key, _ in FIRST_BUILT if record["counts"].get(key, 0) > 0}
        found.update(record["automated"])
        if record.get("rocket_launched_tick") is not None:
            found["rocket"] = record["rocket_launched_tick"]
        return found

    titles = {**dict(FIRST_BUILT), **PACK_TITLES, "rocket": "Rocket launched"}
    seen = set(reached(frames[0]))
    events = []
    for index, record in enumerate(frames[1:], start=1):
        for key, tick in reached(record).items():
            if key not in seen:
                seen.add(key)
                events.append(Event(index, tick, titles.get(key, key)))
    return events


@dataclass(frozen=True)
class Cut:
    """One video made from the frames: its size, where the factory's picture sits
    in it, and how its time is spent: title card, the frames, the closing push-in,
    the launch clip when the run has one, and the end card."""

    width: int
    height: int
    seconds: float
    intro: float
    finale: float
    outro: float
    # The factory's picture in the video: left, top, width and height in pixels.
    picture: tuple[int, int, int, int]
    # With a launch clip (decision 95): the push-in's shorter length, since it
    # only leads into the clip; how many times real speed the clip plays the
    # wait before lift-off at, and the flight at (slower than real time, since
    # the camera may stop filming within a second of lift-off); and the seconds
    # the clock runs on over its last shot.
    launch_finale: float = 3.0
    launch_speed: float = 4.0
    launch_flight: float = 0.4
    launch_hold: float = 1.0
    # Seconds the launch clip takes in this video; 0 without one.
    launch: float = 0.0
    fps: int = 30

    @property
    def vertical(self) -> bool:
        return self.height > self.width

    @property
    def aspect(self) -> float:
        return self.picture[2] / self.picture[3]

    @property
    def body(self) -> float:
        """Seconds the frames get; the title card sits over their first `intro`."""
        return self.seconds - self.finale - self.launch - self.outro


LANDSCAPE = Cut(1920, 1080, 64.0, intro=3.0, finale=6.5, outro=4.5, picture=(0, 0, 1920, 1080))
# The same video for a phone: the picture fills the screen and the text sits
# over it, sized to read there.
VERTICAL = replace(LANDSCAPE, width=1080, height=1920, picture=(0, 0, 1080, 1920))
BACKGROUND = (14, 14, 16)
# Seconds a caption stays up, and the least it stays when the next one is due
# sooner.
CAPTION_SECONDS = 3.1
MIN_CAPTION_SECONDS = 3.0
ORANGE = "&H001C9FFF"  # #FF9F1C, as ASS writes colours (alpha, blue, green, red)
ORANGE_RGB = (255, 159, 28)
GREY = "&H00C8C8C8"
URL = "github.com/8thlyr/factobot"
# Share of the picture's height the dark bands behind the text at its top and
# foot take, and how dark they are where they start (0 to 1).
SHADE_SHARE = 0.26
SHADE_DARK = 0.55
# Game seconds a video second below which the clock shows tenths.
SLOW_CLOCK = 3.0

# The video's own camera (decision 90). The frames are cropped and enlarged to
# follow the factory, from the buildings the agent placed (`world/calls.jsonl`).
# Items laid in long lines to outposts; they count toward how fast the factory
# grows, but not toward its box.
LINE_ITEMS = frozenset(
    {
        "transport-belt",
        "fast-transport-belt",
        "express-transport-belt",
        "underground-belt",
        "fast-underground-belt",
        "express-underground-belt",
        "splitter",
        "fast-splitter",
        "express-splitter",
        "pipe",
        "pipe-to-ground",
        "small-electric-pole",
        "medium-electric-pole",
        "big-electric-pole",
        "substation",
        "burner-inserter",
        "inserter",
        "long-handed-inserter",
        "fast-inserter",
        "bulk-inserter",
        "wooden-chest",
        "iron-chest",
        "steel-chest",
    }
)
# What one machine counts for against one placed tile of line, in growth.
MACHINE_WEIGHT = 4.0
# The factory is the largest group of machines in touching chunks; what is
# being built is the densest chunks holding this share of recent building in it.
FOCUS_SHARE = 0.85
# Building in this many game ticks before a frame counts as recent.
FOCUS_WINDOW = 45 * 60 * TICKS_PER_SECOND
# How far the picture leans from the whole factory toward what is being built
# (0 to 1), in position and in log size.
FOCUS_PULL = 0.6
# Tiles of ground around what the picture shows.
VIDEO_MARGIN = 6.0
# The most a frame's pixels are enlarged, and the fewest tiles the picture is tall.
MAX_ZOOM = 2.5
MIN_TILES = 24.0
# The most tiles the picture is tall, so machines stay readable however far the
# factory spreads, and the share of the factory's machines its active core holds.
MAX_TILES = 100.0
CORE_SHARE = 0.85
# The camera works in shots (decision 97): it holds one view for at least
# SHOT_SECONDS of video, the view a moment or a clip asks for for as long as
# it asks, and eases from one view to the next over SHOT_EASE seconds, so it
# never wanders or pumps in and out between them.
SHOT_SECONDS = 3.2
SHOT_EASE = 1.1
# Pacing: a frame's share of the video is this share of the mean growth plus its
# own growth, smoothed over a Gaussian of PACE_SIGMA frames. Growth is weighed
# against what was built before it: divided by (RELATIVE_FLOOR + built) to the
# RELATIVE_POWER (the 2026-11-15 rocket run's first 20 minutes got 0.7 s of 40
# without this, 3.9 s with it).
CALM_SHARE = 2.0
PACE_SIGMA = 4.0
RELATIVE_FLOOR = 100.0
RELATIVE_POWER = 0.7
# Seconds one frame takes to dissolve into the next when it is held longer.
FADE_SECONDS = 0.35
# Tiles tall the closing push-in ends at, and its shares: the move to where the
# last frame and the still meet ends at the first, the dissolve at the second.
FINALE_TILES = 30.0
FINALE_MEET = 0.45
FINALE_PUSH = 0.6
# A moment (a caption, from --highlights or the milestones) slows the video:
# this many seconds more, spread over a Gaussian of HOLD_SIGMA frames about
# the first frame at or after its tick, while the camera closes in on it.
HOLD_SECONDS = 1.6
HOLD_SIGMA = 1.2
# Video seconds before the clock reaches a moment that the camera heads for its
# map point, and after that it stays.
MOMENT_LEAD = 2.0
MOMENT_STAY = 2.2
# Game ticks after the agent's first machine that the title card and the second
# after it play over.
OPENING_TICKS = 4 * 60 * TICKS_PER_SECOND
# A clip from a save at a moment: seconds of video it plays (at the game's own
# speed), seconds it dissolves in and out over, seconds the camera takes to
# close in after the dissolve and to pull back before the next, and how close
# it comes, in pixels of the video per tile. Video seconds around it in which
# the camera already heads for it.
CLIP_PLAY = 4.0
CLIP_FADE = 0.5
CLIP_PUSH = 1.2
CLIP_VIEW_PX = 24.0
CLIP_LEAD = 2.0
# The ring over the character where it is too small to see: drawn in full
# below MARKER_FULL pixels of video per tile, fading out by MARKER_GONE; its
# radius as a share of the picture's longer side. A clip from a save (24 pixels
# a tile at its closest) keeps it: the camera client draws no character there.
MARKER_FULL = 20.0
MARKER_GONE = 40.0
MARKER_RADIUS = 0.0095


@dataclass(frozen=True)
class Placed:
    """A building the agent placed (`count` > 0), or anything it mined (< 0)."""

    tick: int
    x: float
    y: float
    item: str
    count: float

    @property
    def machine(self) -> bool:
        return self.item not in LINE_ITEMS


def read_placements(calls: Path) -> list[Placed]:
    """What the agent built and mined, in order, from a run's `calls.jsonl`. A
    line counts half its buildings at each end."""
    if not calls.exists():
        return []
    placed = []
    with calls.open() as lines:
        for line in lines:
            try:
                call = json.loads(line)
            except json.JSONDecodeError:
                continue
            response = call.get("response") or {}
            if not response.get("ok"):
                continue
            params = call.get("params") or {}
            result = response.get("result") or {}
            tick = call["tick"]
            if call["method"] == "place":
                placed.append(Placed(tick, params["x"], params["y"], params["item"], 1))
            elif call["method"] == "place_line":
                half = max(1, result.get("tiles", 1) // (params.get("spacing") or 1)) / 2
                placed.append(Placed(tick, params["x"], params["y"], params["item"], half))
                placed.append(Placed(tick, params["to_x"], params["to_y"], params["item"], half))
            elif call["method"] == "mine" and "target" in result:
                target = result["target"]
                at = target["position"]
                placed.append(Placed(tick, at["x"], at["y"], target["name"], -1))
    placed.sort(key=lambda p: p.tick)
    return placed


def read_bodies(calls: Path) -> list[tuple[int, float, float]]:
    """Where the character stood at each timelapse frame: the tick and position
    the frame's own read (FRAME_LUA) logged in a run's `calls.jsonl`."""
    if not calls.exists():
        return []
    bodies = []
    with calls.open() as lines:
        for line in lines:
            if '"chunks"' not in line:
                continue
            try:
                result = (json.loads(line).get("response") or {}).get("result")
            except json.JSONDecodeError:
                continue
            if isinstance(result, dict) and "body" in result and "tick" in result:
                x, y = result["body"]
                bodies.append((int(result["tick"]), float(x), float(y)))
    bodies.sort()
    return bodies


def _summary(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "summary.json"
    return json.loads(path.read_text()) if path.exists() else {}


@dataclass(frozen=True)
class Footage:
    """What a video is made from: the frames in order, each with its picture's
    `path` and the character's `body` position (or None), what the agent built,
    the launch clip's shots with their `path`, the last run's summary, and
    whether the first run began on a fresh map."""

    frames: list[dict[str, Any]]
    placements: list[Placed]
    launch: list[dict[str, Any]]
    summary: dict[str, Any]
    fresh: bool


def load_runs(run_dirs: Sequence[Path]) -> Footage:
    """The footage of one run, or of a run and the runs continued from its
    saves, joined on the game tick (decision 97). Each run is cut where the next
    one starts (its summary's `start_tick`, else its first frame), so what an
    earlier run did after the save the next one started from never shows."""
    summaries = [_summary(run) for run in run_dirs]
    frames: list[dict[str, Any]] = []
    placements: list[Placed] = []
    for n, run in enumerate(run_dirs):
        directory = run / "timelapse"
        end = math.inf
        if n + 1 < len(run_dirs):
            following = read_frames(run_dirs[n + 1] / "timelapse")
            end = summaries[n + 1].get("start_tick") or (
                following[0]["tick"] if following else math.inf
            )
        calls = run / "world" / "calls.jsonl"
        bodies = read_bodies(calls)
        body_ticks = [tick for tick, _, _ in bodies]
        for record in read_frames(directory):
            if record["tick"] >= end:
                break
            # The frame's read comes a few ticks before its screenshot.
            at = bisect_right(body_ticks, record["tick"]) - 1
            body = list(bodies[at][1:]) if at >= 0 else None
            frames.append({**record, "path": os.fspath(directory / record["file"]), "body": body})
        placements += [p for p in read_placements(calls) if p.tick < end]
    shots = run_dirs[-1] / "timelapse" / LAUNCH_DIR
    launch = [{**r, "path": os.fspath(shots / r["file"])} for r in read_frames(shots)]
    fresh = bool(summaries[0]) and summaries[0].get("save") is None
    return Footage(frames, placements, launch, summaries[-1], fresh)


@dataclass(frozen=True)
class Moment:
    """A caption at `tick` (`title`, or none), where the camera closes in: on
    `at`, else on the character; with `clip`, the shots of a clip from a save
    (`shoot`) that the video cuts to there, each with its `path`."""

    tick: int
    title: str | None
    at: tuple[float, float] | None = None
    clip: tuple[dict[str, Any], ...] = ()


def _game_ticks(text: str) -> int:
    """Ticks in a game time written H:MM:SS."""
    hours, minutes, seconds = (int(part) for part in text.split(":"))
    return ((hours * 60 + minutes) * 60 + seconds) * TICKS_PER_SECOND


def read_highlights(path: Path) -> list[Moment]:
    """The moments a JSON file lists, in order of tick. Each entry has a `title`
    and a `time` ("7:15:48") or `tick`, and may have `at` ([x, y], the map point
    the camera closes in on) and `clip` (a directory `shoot` wrote, relative to
    the file); a clip's moment is at its first shot unless a time is given."""
    moments = []
    for entry in json.loads(path.read_text()):
        clip: tuple[dict[str, Any], ...] = ()
        if "clip" in entry:
            directory = path.parent / entry["clip"]
            clip = tuple(
                {**r, "path": os.fspath(directory / r["file"])} for r in read_frames(directory)
            )
            if len(clip) < 2:
                raise SystemExit(f"{directory} has {len(clip)} shots; a clip needs 2 or more")
        if "tick" in entry:
            tick = int(entry["tick"])
        elif "time" in entry:
            tick = _game_ticks(entry["time"])
        elif clip:
            tick = clip[0]["tick"]
        else:
            raise SystemExit(f"{path}: {entry} has no time, tick or clip")
        at = (float(entry["at"][0]), float(entry["at"][1])) if "at" in entry else None
        moments.append(Moment(tick, entry.get("title"), at, clip))
    return sorted(moments, key=lambda moment: moment.tick)


def _dense_box(points: Iterable[tuple[float, float, float]], share: float) -> Box | None:
    """`core_box` of weighted points."""
    chunks: dict[str, list[float]] = {}
    for x, y, weight in points:
        key = f"{math.floor(x / CHUNK_TILES)},{math.floor(y / CHUNK_TILES)}"
        chunk = chunks.get(key)
        if chunk is None:
            chunks[key] = [weight, x, y, x, y]
        else:
            chunk[0] += weight
            chunk[1], chunk[2] = min(chunk[1], x), min(chunk[2], y)
            chunk[3], chunk[4] = max(chunk[3], x), max(chunk[4], y)
    return core_box(chunks, share)


def _cluster_box(points: Iterable[tuple[int, int]]) -> Box | None:
    """The box around the largest group of `points` in touching map chunks:
    the factory, without the outposts that empty chunks part from it."""
    chunks: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for x, y in points:
        chunks.setdefault((x // CHUNK_TILES, y // CHUNK_TILES), []).append((x, y))
    best: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for start in chunks:
        if start in seen:
            continue
        seen.add(start)
        group, todo = [], [start]
        while todo:
            cx, cy = todo.pop()
            group += chunks[(cx, cy)]
            for near in ((cx + dx, cy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                if near in chunks and near not in seen:
                    seen.add(near)
                    todo.append(near)
        if len(group) > len(best):
            best = group
    if not best:
        return None
    xs, ys = [x for x, _ in best], [y for _, y in best]
    return Box(min(xs), min(ys), max(xs), max(ys))


def _at(center: tuple[float, float], width: float, aspect: float) -> Box:
    x, y = center
    height = width / aspect
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _grow(box: Box, margin: float) -> Box:
    return Box(box.left - margin, box.top - margin, box.right + margin, box.bottom + margin)


def _inside(box: Box, area: Box) -> Box:
    """`box` shrunk about its centre if it must be, then moved, to lie in `area`."""
    scale = min(1.0, area.width / box.width, area.height / box.height)
    width, height = box.width * scale, box.height * scale
    x = min(max(box.center[0], area.left + width / 2), area.right - width / 2)
    y = min(max(box.center[1], area.top + height / 2), area.bottom - height / 2)
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _overlap(a: Box, b: Box) -> Box:
    """Where `a` and `b` overlap, or `a` when they do not."""
    box = Box(
        max(a.left, b.left), max(a.top, b.top), min(a.right, b.right), min(a.bottom, b.bottom)
    )
    return box if box.width > 0 and box.height > 0 else a


def _between(a: Box, b: Box, u: float) -> Box:
    """`u` of the way from `a` to `b`: centre in a line, size by ratio, so a zoom
    moves at an even pace."""
    width = a.width * (b.width / a.width) ** u
    center = (
        a.center[0] + (b.center[0] - a.center[0]) * u,
        a.center[1] + (b.center[1] - a.center[1]) * u,
    )
    return _at(center, width, a.width / a.height)


def _ease(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def _least(record: dict[str, Any], cut: Cut) -> float:
    """The fewest tiles across the picture may show of a frame: no more than
    MAX_ZOOM of its pixels to one of the video's, and MIN_TILES tall."""
    return max(cut.picture[2] / (TILE_PX * record["zoom"] * MAX_ZOOM), MIN_TILES * cut.aspect)


def camera_targets(
    frames: Sequence[dict[str, Any]], placements: Sequence[Placed], cut: Cut
) -> tuple[list[Box], list[float]]:
    """For each frame, the map area the picture aims at, and how much the agent
    built since the frame before.

    The aim leans FOCUS_PULL of the way from the whole factory (its machines,
    not the lines out to outposts) toward what was built in the last
    FOCUS_WINDOW ticks, no closer than the frame's pixels allow (MAX_ZOOM) and
    no less than MIN_TILES tall, and inside the area the frame shows."""
    aspect = cut.aspect
    machines: dict[tuple[int, int], None] = {}
    recent: deque[tuple[int, float, float, float]] = deque()
    targets, growth = [], []
    pending = iter(placements)
    upcoming = next(pending, None)
    for record in frames:
        tick = record["tick"]
        grown = 0.0
        while upcoming is not None and upcoming.tick <= tick:
            key = (round(upcoming.x), round(upcoming.y))
            if upcoming.count < 0:
                machines.pop(key, None)
            else:
                weight = upcoming.count * (MACHINE_WEIGHT if upcoming.machine else 1)
                grown += weight
                recent.append((upcoming.tick, upcoming.x, upcoming.y, weight))
                if upcoming.machine:
                    machines[key] = None
            upcoming = next(pending, None)
        while recent and recent[0][0] < tick - FOCUS_WINDOW:
            recent.popleft()
        growth.append(grown)
        shown = Box(*record["box"])
        least = _least(record, cut)
        factory = _cluster_box(machines)
        if factory is None:
            targets.append(_inside(_at(shown.center, max(least, shown.width), aspect), shown))
            continue
        # The active core: the densest chunks holding most of the factory's
        # machines, so a few far rows never zoom the picture out of reading.
        core = _dense_box(
            (
                (x, y, 1.0)
                for x, y in machines
                if factory.left <= x <= factory.right and factory.top <= y <= factory.bottom
            ),
            CORE_SHARE,
        )
        whole = _fit(_grow(core or factory, VIDEO_MARGIN), aspect, 0)
        if whole.width > MAX_TILES * aspect:
            whole = _at(whole.center, MAX_TILES * aspect, aspect)
        here = _grow(factory, CHUNK_TILES)
        building = (
            _dense_box(
                (
                    (x, y, w)
                    for _, x, y, w in recent
                    if here.left <= x <= here.right and here.top <= y <= here.bottom
                ),
                FOCUS_SHARE,
            )
            or factory
        )
        near = _fit(_grow(building, VIDEO_MARGIN), aspect, 0)
        aim = _between(whole, near, FOCUS_PULL)
        if aim.width < least:
            aim = _at(aim.center, least, aspect)
        aim = (
            _inside(aim, whole)
            if aim.width <= whole.width
            else _at(whole.center, aim.width, aspect)
        )
        targets.append(_inside(aim, shown))
    return targets, growth


def follow_targets(frames: Sequence[dict[str, Any]], cut: Cut) -> list[Box]:
    """For each frame, the map area the picture aims at to follow the character:
    centred on it, as close as the frame's pixels allow (`_least`), inside the
    area the frame shows. A frame without a body keeps the aim before it."""
    targets: list[Box] = []
    for record in frames:
        shown = Box(*record["box"])
        body = record.get("body")
        center = tuple(body) if body else (targets[-1].center if targets else shown.center)
        targets.append(_inside(_at(center, _least(record, cut), cut.aspect), shown))
    return targets


def _smooth(values: Sequence[float], sigma: float) -> list[float]:
    """`values` averaged over a Gaussian of `sigma` places."""
    reach = int(3 * sigma) + 1
    kernel = [math.exp(-(d * d) / (2 * sigma * sigma)) for d in range(-reach, reach + 1)]
    out = []
    for i in range(len(values)):
        total = weights = 0.0
        for d, k in zip(range(-reach, reach + 1), kernel, strict=True):
            if 0 <= i + d < len(values):
                total += k * values[i + d]
                weights += k
        out.append(total / weights)
    return out


def frame_durations(growth: Sequence[float], seconds: float) -> list[float]:
    """Seconds of video for each frame, `seconds` in all: frames where the
    factory grows fast for its size get more time than ones where it stands
    still. Growth counts against what was built before it (to the power
    RELATIVE_POWER, plus RELATIVE_FLOOR), so the first buildings of a fresh map
    do not pass in a blink beside the hundreds a late hour adds."""
    relative = []
    built = 0.0
    for value in growth:
        relative.append(value / (RELATIVE_FLOOR + built) ** RELATIVE_POWER)
        built += value
    smoothed = _smooth(relative, PACE_SIGMA)
    calm = CALM_SHARE * sum(smoothed) / len(smoothed)
    if calm <= 0:
        return [seconds / len(growth)] * len(growth)
    weights = [calm + value for value in smoothed]
    total = sum(weights)
    return [seconds * weight / total for weight in weights]


def hold_seconds(
    ticks: Sequence[int], moments: Iterable[int], hold: float = HOLD_SECONDS
) -> list[float]:
    """Seconds of video added to each frame, at `ticks`, to slow down at each of
    `moments` (ticks): `hold` spread over a Gaussian of HOLD_SIGMA frames about
    the first frame at or after it."""
    added = [0.0] * len(ticks)
    reach = int(3 * HOLD_SIGMA) + 1
    for tick in moments:
        middle = min(bisect_right(ticks, tick - 1), len(ticks) - 1)
        near = range(max(0, middle - reach), min(len(ticks), middle + reach + 1))
        weights = [math.exp(-((i - middle) ** 2) / (2 * HOLD_SIGMA**2)) for i in near]
        for i, weight in zip(near, weights, strict=True):
            added[i] += hold * weight / sum(weights)
    return added


def shot_camera(
    aims: Sequence[Box], areas: Sequence[Box], groups: Sequence[int | None], fps: int
) -> list[Box]:
    """The picture's map area in each video frame, given where it aims, the area
    its pictures cover there, and which moment or clip (a group) it belongs to.

    The video is cut into shots: each run of one group is a shot, and the
    frames between are cut into shots of at least SHOT_SECONDS. A shot holds
    one view: the middle of its aims (the median, so a walk away and back does
    not drag it) at the widest of them. A shot no wider or narrower than both
    its neighbours takes the nearer of their sizes, so the camera never zooms
    in for one shot and straight back out. It eases from one shot's view to the
    next over SHOT_EASE about the cut, and stays inside the pictures."""
    aspect = aims[0].width / aims[0].height
    shortest = round(SHOT_SECONDS * fps)
    starts = [0]
    n = 1
    while n <= len(aims):
        if n == len(aims) or groups[n] != groups[n - 1]:
            run_start = starts[-1]
            if groups[n - 1] is None and n - run_start >= 2 * shortest:
                pieces = (n - run_start) // shortest
                starts += [run_start + (n - run_start) * k // pieces for k in range(1, pieces)]
            if n < len(aims):
                starts.append(n)
        n += 1
    ends = [*starts[1:], len(aims)]
    views = []
    fits = []
    for start, end in zip(starts, ends, strict=True):
        xs = sorted(box.center[0] for box in aims[start:end])
        ys = sorted(box.center[1] for box in aims[start:end])
        width = max(box.width for box in aims[start:end])
        views.append(_at((xs[len(xs) // 2], ys[len(ys) // 2]), width, aspect))
        # As wide as every picture in the shot allows, so it never has to shrink.
        fits.append(min(min(a.width, a.height * aspect) for a in areas[start:end]))
    widths = [view.width for view in views]
    for k in range(1, len(views) - 1):
        low, high = sorted((widths[k - 1], widths[k + 1]))
        widths[k] = min(max(widths[k], low), high)
    views = [
        _at(view.center, min(width, fit), aspect)
        for view, width, fit in zip(views, widths, fits, strict=True)
    ]
    half = round(SHOT_EASE * fps / 2)
    path = []
    for k, (start, end) in enumerate(zip(starts, ends, strict=True)):
        for n in range(start, end):
            view = views[k]
            if k > 0 and n < start + half:
                u = 0.5 + (n - start) / (2 * half)
                view = _between(views[k - 1], views[k], _ease(u))
            elif k + 1 < len(views) and n >= end - half:
                u = (n - (end - half)) / (2 * half)
                view = _between(views[k], views[k + 1], _ease(u))
            path.append(_inside(view, areas[n]))
    return path


@dataclass(frozen=True)
class Layer:
    """A picture of the map `area` covers, blended in at `weight`."""

    path: str
    area: Box
    weight: float


@dataclass(frozen=True)
class Shot:
    """One video frame: the layers, the map area the picture shows, and where
    the character stands, for the ring over it (None: no ring)."""

    layers: tuple[Layer, ...]
    camera: Box
    body: tuple[float, float] | None = None


def _still(path: Path, area: Box, camera: Box) -> Shot:
    return Shot((Layer(os.fspath(path), area, 1.0),), _inside(camera, area))


def body_layers(
    files: Sequence[Path],
    areas: Sequence[Box],
    starts: Sequence[float],
    durations: Sequence[float],
    count: int,
    fps: int,
) -> list[tuple[tuple[Layer, ...], Box, int]]:
    """For each of `count` video frames at `fps`: the frames blended there, the
    map area they all cover, and the frame on screen. Each frame is held for its
    duration, then dissolves into the next over FADE_SECONDS or its whole
    duration, whichever is shorter."""
    shown = []
    index = 0
    for n in range(count):
        t = n / fps
        while index + 1 < len(files) and starts[index + 1] <= t:
            index += 1
        following = min(index + 1, len(files) - 1)
        fade = min(durations[index], FADE_SECONDS)
        weight = 0.0
        if following != index:
            weight = _ease((t - starts[index] - durations[index] + fade) / fade)
        layers = [Layer(os.fspath(files[index]), areas[index], 1 - weight)]
        area = areas[index]
        if weight > 0:
            layers.append(Layer(os.fspath(files[following]), areas[following], weight))
            area = _overlap(area, areas[following])
        shown.append((tuple(layers), area, index))
    return shown


def finale_shots(
    last: Path,
    last_area: Box,
    least: float,
    camera: Box,
    focus: tuple[float, float],
    still: tuple[Path, Box] | None,
    cut: Cut,
    end_tiles: float = FINALE_TILES,
) -> list[Shot]:
    """A slow push-in on `focus` (the rocket silo) from where the frames end.

    With `still`, a sharper picture of the map area its box covers, the camera
    first moves to the largest view that both pictures cover, dissolves into the
    still there, then pushes in on it until it is `end_tiles` tall. Without one
    it pushes in on the last frame as far as MAX_ZOOM allows (`least` tiles
    across)."""
    count = round(cut.finale * cut.fps)
    aspect = cut.aspect
    end_width = end_tiles * aspect
    if still is None:
        end = _inside(_at(focus, max(end_width, least), aspect), last_area)
        return [
            _still(last, last_area, _between(camera, end, _ease(n / max(1, count - 1))))
            for n in range(count)
        ]
    still_path, still_area = still
    meet = _inside(_at(focus, camera.width, aspect), _overlap(last_area, still_area))
    end = _inside(_at(focus, end_width, aspect), still_area)
    shots = []
    for n in range(count):
        u = n / max(1, count - 1)
        if u < FINALE_MEET:
            shots.append(_still(last, last_area, _between(camera, meet, _ease(u / FINALE_MEET))))
        elif u < FINALE_PUSH:
            weight = _ease((u - FINALE_MEET) / (FINALE_PUSH - FINALE_MEET))
            layers = (
                Layer(os.fspath(last), last_area, 1 - weight),
                Layer(os.fspath(still_path), still_area, weight),
            )
            shots.append(Shot(layers, meet))
        else:
            push = _between(meet, end, _ease((u - FINALE_PUSH) / (1 - FINALE_PUSH)))
            shots.append(_still(still_path, still_area, push))
    return shots


def launch_camera(area: Box, cut: Cut) -> Box:
    """The picture's map area during the launch clip: all of the shots' `area`
    that fits the picture's shape, about its centre."""
    return _inside(_at(area.center, min(area.width, area.height * cut.aspect), cut.aspect), area)


def launch_timeline(shots: Sequence[dict[str, Any]], cut: Cut) -> tuple[list[float], float]:
    """For each video frame of the launch clip, the game tick it shows (the
    picture blends the shots either side of it); and the video time, from the
    clip's start, of lift-off, when the outcome comes up.

    The wait from the launch order to lift-off plays at `cut.launch_speed`
    times real speed and the flight at `cut.launch_flight`; the clock then runs
    on at that pace over the last shot for `cut.launch_hold`."""
    first, last = shots[0]["tick"], shots[-1]["tick"]
    silo_y = shots[0]["silo"][1]
    lift = next(
        (
            shot["tick"]
            for shot in shots
            if shot.get("rocket_y") is not None and shot["rocket_y"] < silo_y
        ),
        last,
    )
    speed = cut.launch_speed * TICKS_PER_SECOND
    flight = cut.launch_flight * TICKS_PER_SECOND
    wait = (lift - first) / speed
    count = round((wait + (last - lift) / flight + cut.launch_hold) * cut.fps)
    shown = [
        first + n / cut.fps * speed if n / cut.fps < wait else lift + (n / cut.fps - wait) * flight
        for n in range(count)
    ]
    return shown, wait


def _launch_layers(shots: Sequence[dict[str, Any]], tick: float, area: Box) -> tuple[Layer, ...]:
    """The launch shots either side of `tick`, blended by how near each is."""
    ticks = [shot["tick"] for shot in shots]
    at = max(0, bisect_right(ticks, tick + 1e-6) - 1)
    if at + 1 >= len(shots):
        return (Layer(shots[-1]["path"], area, 1.0),)
    weight = (tick - ticks[at]) / (ticks[at + 1] - ticks[at])
    return (
        Layer(shots[at]["path"], area, 1 - weight),
        Layer(shots[at + 1]["path"], area, weight),
    )


def caption_times(wanted: Sequence[float], end: float) -> list[tuple[float, float] | None]:
    """When each caption shows, given the video time its milestone happens at.

    A caption starts on time, or when the one before it ends, and stays up
    CAPTION_SECONDS, cut short to no less than MIN_CAPTION_SECONDS when the next
    one is due. One that would start more than MIN_CAPTION_SECONDS late, or
    after `end`, is left out (None): a caption long after the picture shows it
    no longer says what is happening.
    """
    shown: list[tuple[float, float] | None] = []
    free = float("-inf")
    for index, at in enumerate(wanted):
        start = max(at, free)
        if start - at > MIN_CAPTION_SECONDS or start >= end:
            shown.append(None)
            continue
        stop = start + CAPTION_SECONDS
        if index + 1 < len(wanted) and wanted[index + 1] < stop:
            stop = max(start + MIN_CAPTION_SECONDS, wanted[index + 1])
        stop = min(stop, end)
        shown.append((start, stop))
        free = stop
    return shown


def _clock(seconds: float, *, compact: bool = False) -> str:
    """Hours and minutes with their units, "8h 39m" ("8h39m" when compact), so
    a time is never read as minutes and seconds."""
    minutes = int(seconds // 60)
    return f"{minutes // 60}h{'' if compact else ' '}{minutes % 60:02d}m"


def _hms(tick: float) -> str:
    """A game time as H:MM:SS."""
    seconds = int(tick // TICKS_PER_SECOND)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def _ass_time(seconds: float) -> str:
    centis = max(0, round(seconds * 100))
    return (
        f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"
    )


def model_name(model: str) -> str:
    """A model id as people say it: "claude-opus-5-5" is "Claude Opus 5.5"."""
    words: list[str] = []
    version: list[str] = []
    for part in model.split("-"):
        if part.isdigit():
            version.append(part)
            continue
        if version:
            words.append(".".join(version))
            version = []
        words.append(part.capitalize())
    if version:
        words.append(".".join(version))
    return " ".join(words)


@dataclass(frozen=True)
class Caption:
    """A lower third from `start` to `stop` seconds: the game time `when` a
    moment happened, above its `title`."""

    start: float
    stop: float
    when: str
    title: str


@dataclass(frozen=True)
class Look:
    """Type sizes and places for one cut, in pixels."""

    pad: int
    clock: int
    label: int
    when: int
    title: int
    bar: int
    card: int


def _look(cut: Cut) -> Look:
    if cut.vertical:
        return Look(pad=64, clock=84, label=32, when=42, title=62, bar=430, card=72)
    return Look(pad=64, clock=72, label=27, when=36, title=58, bar=400, card=84)


def _ass_styles(look: Look) -> str:
    # name, font, size, bold, colour, spacing. No boxes: the dark bands drawn
    # under the top and foot of the picture keep white text readable.
    styles = [
        ("Clock", "JetBrains Mono", look.clock, 1, "&H00FFFFFF", 0),
        ("Label", "DejaVu Sans", look.label, 1, GREY, 4),
        ("When", "JetBrains Mono", look.when, 1, ORANGE, 0),
        ("Title", "DejaVu Sans", look.title, 1, "&H00FFFFFF", 0),
        ("Card", "DejaVu Sans", look.card, 1, "&H00FFFFFF", 0),
        ("Shape", "DejaVu Sans", 20, 0, "&H00FFFFFF", 0),
    ]
    lines = [
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    margin = look.pad + 22
    for name, font, size, bold, colour, spacing in styles:
        shadow = 0 if name == "Shape" else 2
        lines.append(
            f"Style: {name},{font},{size},{colour},{colour},&H00000000,&H80000000,{bold},0,0,0,"
            f"100,100,{spacing},0,1,0,{shadow},7,{margin},{look.pad},0,1"
        )
    return "\n".join(lines)


def _rect(left: float, top: float, width: float, height: float) -> str:
    """An ASS drawing of a rectangle, for a \\p1 event."""
    right, bottom = left + width, top + height
    return (
        f"m {left:.0f} {top:.0f} l {right:.0f} {top:.0f} {right:.0f} {bottom:.0f} "
        f"{left:.0f} {bottom:.0f}"
    )


def overlay_ass(
    cut: Cut,
    *,
    ticks: Sequence[float],
    captions: Sequence[Caption],
    card: str,
    end_card: str,
    target: float | None,
) -> str:
    """The video's text as an ASS subtitle script: the title card over the
    intro, then the game clock (from `ticks`, one per video frame) with a bar
    from 0 to `target` ticks when there is one, and the lower-third captions,
    then the end card over the outro."""
    look = _look(cut)
    fps = cut.fps
    end = cut.seconds
    hud_start, hud_end = cut.intro, end - cut.outro
    pad = look.pad
    rows: list[str] = []

    def add(layer: int, start: float, stop: float, style: str, text: str) -> None:
        rows.append(
            f"Dialogue: {layer},{_ass_time(start)},{_ass_time(stop)},{style},,0,0,0,,{text}"
        )

    middle = f"\\an5\\pos({cut.width // 2},{cut.height // 2})"
    dim = f"{{\\an7\\pos(0,0)\\1c&H000000&\\1a&H48&\\p1}}{_rect(0, 0, cut.width, cut.height)}"
    # The title card dims the picture less, so the first drills show through.
    light = dim.replace("\\1a&H48&", "\\1a&H98&")
    add(0, 0, cut.intro, "Shape", f"{{\\fad(0,600)}}{light}")
    add(1, 0, cut.intro, "Card", f"{{\\fad(250,600){middle}}}{card}")
    add(0, hud_end, end, "Shape", f"{{\\fad(600,0)}}{dim}")
    add(1, hud_end, end, "Card", f"{{\\fad(600,0){middle}}}{end_card}")

    # The clock and the bar change when their text or width does.
    top = round(pad * (1.6 if cut.vertical else 0.75))
    clock_y = top + look.label + 8
    bar_y = clock_y + round(look.clock * 1.3)
    label = "GAME TIME"
    if target:
        label += f" · TARGET {_hms(target)[:-3]}"
        track = _rect(pad, bar_y, look.bar, 7)
        add(2, hud_start, hud_end, "Shape", f"{{\\an7\\pos(0,0)\\1a&HA8&\\p1}}{track}")
    add(2, hud_start, hud_end, "Label", f"{{\\fad(400,0)\\pos({pad},{top})}}{label}")
    first = round(hud_start * fps)
    last = min(len(ticks), round(hud_end * fps))

    def runs(values: Sequence[Any]) -> Iterable[tuple[float, float, Any]]:
        start = first
        for n in range(first + 1, last + 1):
            if n == last or values[n] != values[start]:
                yield start / fps, n / fps, values[start]
                start = n

    # Where the game runs slower than SLOW_CLOCK game seconds a video second (a
    # clip, the launch), the clock adds tenths, so it never seems to stop.
    texts = []
    for n, tick in enumerate(ticks):
        ahead = ticks[min(n + fps, len(ticks) - 1)] - tick
        text = _hms(tick)
        if ahead < SLOW_CLOCK * TICKS_PER_SECOND:
            text += f".{int(tick % TICKS_PER_SECOND * 10 // TICKS_PER_SECOND)}"
        texts.append(text)
    for start, stop, text in runs(texts):
        add(3, start, stop, "Clock", f"{{\\pos({pad - 3},{clock_y})}}{text}")
    if target:
        widths = [round(look.bar * min(1.0, tick / target)) for tick in ticks]
        for start, stop, width in runs(widths):
            if width > 0:
                fill = _rect(pad, bar_y, width, 7)
                add(3, start, stop, "Shape", f"{{\\an7\\pos(0,0)\\1c&H1C9FFF&\\p1}}{fill}")

    # Lower thirds: an orange rule, the time above the title, sliding in.
    base = cut.height - round(pad * (3.2 if cut.vertical else 1.5))
    rule_top = base - look.title - look.when - 18
    x = pad + 22
    rule = _rect(pad, rule_top, 7, base - rule_top)
    for caption in captions:

        def slide(y: int) -> str:
            return f"\\an1\\fad(220,320)\\move({x - 28},{y},{x},{y},0,260)"

        add(
            4,
            caption.start,
            caption.stop,
            "Shape",
            f"{{\\an7\\fad(220,320)\\move(-28,0,0,0,0,260)\\1c&H1C9FFF&\\p1}}{rule}",
        )
        when_y = rule_top + look.when + 4
        add(4, caption.start, caption.stop, "When", f"{{{slide(when_y)}}}{caption.when}")
        add(4, caption.start, caption.stop, "Title", f"{{{slide(base + 6)}}}{caption.title}")
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {cut.width}\nPlayResY: {cut.height}\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
    )
    events_head = (
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    return header + _ass_styles(look) + "\n\n" + events_head + "\n".join(rows) + "\n"


def _cards(
    cut: Cut,
    *,
    title: str,
    model: str | None,
    fresh: bool,
    skilled: bool,
    reached: str,
    hours: str,
    note: str | None,
) -> tuple[str, str]:
    """The title card and the end card, as ASS text. `reached` is what the run
    got to ("a rocket"), `hours` its game time, `note` an extra line."""
    look = _look(cut)
    brand = f"{{\\fs{round(look.card * 0.4)}\\c{ORANGE}\\fsp8}}FACTOBOT"
    where = "a fresh map" if fresh else "a saved game"
    wrap = "\\N" if cut.vertical else " "
    plain = f"{{\\fs{round(look.card * 0.48)}\\b0\\c{GREY}\\fsp0}}"
    big = f"{{\\fsp0\\c&HFFFFFF&\\fs{look.card}}}"
    card = (
        f"{brand}\\N{big}{title.replace(' plays ', wrap + 'plays ')}"
        f"\\N{plain}From {where}, in real time,{wrap}through a command-line tool"
    )
    lines = [
        brand,
        f"{big}{model_name(model) if model else 'An AI agent'}",
        f"{{\\fs{round(look.card * 0.55)}\\b0}}Factorio from {where}{wrap}to {reached}",
        f"{{\\fnJetBrains Mono\\fs{round(look.card * 0.8)}\\b1\\c{ORANGE}}}{hours}"
        f"{{\\fnDejaVu Sans\\fs{round(look.card * 0.45)}\\b0\\c&HFFFFFF&}} game time",
    ]
    facts = [note] if note else []
    if skilled:
        facts.append("assisted by a Factorio skill")
    if facts:
        joined = ("\\N" if cut.vertical else " · ").join(facts)
        lines.append(f"{plain}{joined[0].upper()}{joined[1:]}")
    lines.append(f"{plain}{URL}")
    return card, "\\N".join(lines)


# Each drawing process keeps the last few pictures it decoded: neighbouring
# video frames share them.
_pictures: dict[str, Image.Image] = {}
_cut: Cut = LANDSCAPE
_shade: Image.Image | None = None


def _start_drawing(cut: Cut) -> None:
    global _cut, _shade
    _cut = cut
    # Dark bands fading in from the top and foot of the picture.
    height = cut.picture[3]
    band = max(1, round(height * SHADE_SHARE))
    column = [0] * height
    for y in range(band):
        dark = round(255 * SHADE_DARK * (1 - y / band) ** 1.6)
        column[y] = max(column[y], dark)
        column[height - 1 - y] = max(column[height - 1 - y], dark)
    shade = Image.new("L", (1, height))
    shade.putdata(column)
    _shade = shade.resize((cut.picture[2], height))


def _picture(path: str) -> Image.Image:
    picture = _pictures.get(path)
    if picture is None:
        if len(_pictures) >= 6:
            del _pictures[next(iter(_pictures))]
        with Image.open(path) as opened:
            picture = opened.convert("RGB")
        _pictures[path] = picture
    return picture


def _ring(out: Image.Image, shot: Shot) -> None:
    """Draw the ring over the character where it is too small to see."""
    if shot.body is None:
        return
    camera = shot.camera
    scale = out.width / camera.width
    strength = min(1.0, max(0.0, (MARKER_GONE - scale) / (MARKER_GONE - MARKER_FULL)))
    if strength <= 0:
        return
    x = (shot.body[0] - camera.left) * scale
    y = (shot.body[1] - camera.top) * scale
    radius = MARKER_RADIUS * max(out.width, out.height)
    if not (-radius < x < out.width + radius and -radius < y < out.height + radius):
        return
    size = round(radius * 2 + 16)
    patch = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(patch)
    middle = size / 2
    alpha = round(255 * strength)
    width = max(3, round(radius / 5))
    edge = radius + 2
    draw.ellipse(
        (middle - edge, middle - edge, middle + edge, middle + edge),
        outline=(0, 0, 0, alpha // 2),
        width=width + 4,
    )
    draw.ellipse(
        (middle - radius, middle - radius, middle + radius, middle + radius),
        outline=(*ORANGE_RGB, alpha),
        width=width,
    )
    out.paste(patch, (round(x - middle), round(y - middle)), patch)


def _draw(shot: Shot) -> bytes:
    """A video frame as raw RGB."""
    x, y, width, height = _cut.picture
    camera = shot.camera
    out: Image.Image | None = None
    held = 0.0
    for layer in shot.layers:
        if layer.weight <= 0:
            continue
        picture = _picture(layer.path)
        area = layer.area
        sx, sy = picture.width / area.width, picture.height / area.height
        box = (
            max(0.0, (camera.left - area.left) * sx),
            max(0.0, (camera.top - area.top) * sy),
            min(float(picture.width), (camera.right - area.left) * sx),
            min(float(picture.height), (camera.bottom - area.top) * sy),
        )
        part = picture.resize((width, height), Image.Resampling.LANCZOS, box=box)
        held += layer.weight
        out = part if out is None else Image.blend(out, part, layer.weight / held)
    assert out is not None and _shade is not None
    _ring(out, shot)
    out = Image.composite(Image.new("RGB", out.size), out, _shade)
    if (x, y, width, height) == (0, 0, _cut.width, _cut.height):
        return out.tobytes()
    canvas = Image.new("RGB", (_cut.width, _cut.height), BACKGROUND)
    canvas.paste(out, (x, y))
    return canvas.tobytes()


def _silo(placements: Sequence[Placed]) -> tuple[float, float] | None:
    silos = [p for p in placements if p.item == "rocket-silo" and p.count > 0]
    return (silos[-1].x, silos[-1].y) if silos else None


@dataclass(frozen=True)
class Beat:
    """One video frame of the body before the camera is set: the pictures
    blended there, the map area they all cover, where the camera aims, the game
    tick on the clock, where the character stands, the frame on screen, and
    the moment or clip it belongs to (one shot of the camera), if any."""

    layers: tuple[Layer, ...]
    area: Box
    aim: Box
    tick: float
    body: tuple[float, float] | None
    index: int
    group: int | None = None


def _body(record: dict[str, Any]) -> tuple[float, float] | None:
    body = record.get("body")
    return (float(body[0]), float(body[1])) if body else None


def frame_beats(
    frames: Sequence[dict[str, Any]], aims: Sequence[Box], durations: Sequence[float], fps: int
) -> list[Beat]:
    """The video frames the frames make, each held for its duration: the clock
    runs evenly from one frame's tick to the next's, and the character's ring
    moves with the dissolve between them."""
    starts = [sum(durations[:i]) for i in range(len(durations))]
    files = [Path(record["path"]) for record in frames]
    areas = [Box(*record["box"]) for record in frames]
    count = round(sum(durations) * fps)
    beats = []
    for n, (layers, area, i) in enumerate(body_layers(files, areas, starts, durations, count, fps)):
        following = min(i + 1, len(frames) - 1)
        u = min(1.0, max(0.0, (n / fps - starts[i]) / durations[i]))
        tick = frames[i]["tick"] + u * (frames[following]["tick"] - frames[i]["tick"])
        body, after = _body(frames[i]), _body(frames[following])
        weight = layers[1].weight if len(layers) > 1 else 0.0
        if body is not None and after is not None and weight > 0:
            body = (
                body[0] + (after[0] - body[0]) * weight,
                body[1] + (after[1] - body[1]) * weight,
            )
        beats.append(Beat(layers, area, aims[i], tick, body, i))
    return beats


def splice_clips(
    beats: Sequence[Beat], clips: Sequence[Moment], cut: Cut
) -> tuple[list[Beat], list[tuple[Box, float] | None]]:
    """The beats with each clip played in where the clock reaches its first shot
    (decision 97), and for each beat where a clip's camera closes in: the view
    and how far (0 to 1) of the way from the camera's path.

    For CLIP_LEAD seconds about it the camera heads for the clip's middle at the
    frames' own closest; the clip dissolves in there over CLIP_FADE, plays at
    the game's own speed for CLIP_PLAY seconds while the camera closes in to
    CLIP_VIEW_PX pixels a tile and pulls back out, and dissolves out into the
    frame it came from."""
    fps = cut.fps
    ticks = [beat.tick for beat in beats]
    aims = [beat.aim for beat in beats]
    groups = [beat.group for beat in beats]
    lead = round(CLIP_LEAD * fps)
    plans = []
    for number, moment in enumerate(sorted(clips, key=lambda m: m.tick)):
        at = min(bisect_right(ticks, moment.clip[0]["tick"]), len(beats) - 1)
        area = Box(*moment.clip[0]["box"])
        focus = moment.at or area.center
        meet = _inside(_at(focus, beats[at].aim.width, cut.aspect), _overlap(beats[at].area, area))
        group = -1 - number
        for i in range(max(0, at - lead), min(len(beats), at + lead)):
            aims[i] = _inside(meet, beats[i].area)
            groups[i] = group
        view = _inside(_at(focus, cut.picture[2] / CLIP_VIEW_PX, cut.aspect), area)
        plans.append((at, moment, area, meet, view, group))
    out: list[Beat] = []
    pushes: list[tuple[Box, float] | None] = []
    done = 0
    for at, moment, area, meet, view, group in plans:
        out += [replace(beats[i], aim=aims[i], group=groups[i]) for i in range(done, at)]
        pushes += [None] * (at - done)
        done = at
        base = beats[at]
        shots = moment.clip
        every = shots[1]["tick"] - shots[0]["tick"]
        for n in range(round(CLIP_PLAY * fps)):
            u = n / fps
            shot = shots[min(len(shots) - 1, int(u * TICKS_PER_SECOND / every))]
            weight = _ease(min(u, CLIP_PLAY - u) / CLIP_FADE)
            layers = tuple(
                replace(layer, weight=layer.weight * (1 - weight)) for layer in base.layers
            )
            layers += (Layer(shot["path"], area, weight),)
            covered = area if weight >= 1 else _overlap(base.area, area)
            push = _ease(min(u - CLIP_FADE, CLIP_PLAY - CLIP_FADE - u) / CLIP_PUSH)
            body = _body(shot) or base.body
            out.append(Beat(layers, covered, meet, shot["tick"], body, base.index, group))
            pushes.append((view, push))
    out += [replace(beats[i], aim=aims[i], group=groups[i]) for i in range(done, len(beats))]
    pushes += [None] * (len(beats) - done)
    return out, pushes


def aim_at_moments(
    beats: Sequence[Beat], moments: Sequence[Moment], frames: Sequence[dict[str, Any]], cut: Cut
) -> list[Beat]:
    """The beats with each moment's own shot, from MOMENT_LEAD seconds before
    the clock reaches it to MOMENT_STAY after: aimed at its map point, as close
    as the frames allow, when it has one."""
    ticks = [beat.tick for beat in beats]
    aimed = list(beats)
    for number, moment in enumerate(moments):
        if moment.clip:
            continue
        at = bisect_right(ticks, moment.tick - 1)
        first = max(0, at - round(MOMENT_LEAD * cut.fps))
        for n in range(first, min(len(beats), at + round(MOMENT_STAY * cut.fps))):
            beat = beats[n]
            aim = beat.aim
            if moment.at is not None:
                aim = _inside(
                    _at(moment.at, _least(frames[beat.index], cut), cut.aspect), beat.area
                )
            aimed[n] = replace(beat, aim=aim, group=number)
    return aimed


def _caption_when(tick: float) -> str:
    minutes = int(tick // TICKS_PER_SECOND // 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def render(
    run_dirs: Sequence[Path],
    out: Path,
    cut: Cut,
    *,
    seconds: float | None = None,
    title: str | None = None,
    end_still: tuple[Path, Box] | None = None,
    follow: bool = False,
    highlights: Path | None = None,
    target: float | None = None,
    note: str | None = None,
    ffmpeg: str = "ffmpeg",
) -> Path:
    """Make the video of the frames captured in `run_dirs` (one run, or a run
    and the runs continued from its saves, decision 97) and write it to `out`.

    `seconds` is its length; by default the cut's, plus what the launch clip
    adds when the last run has one (decision 95). `end_still` is a sharper
    picture of the map area its box covers, for the closing push-in of a run
    without one. `follow` has the camera follow the character; `highlights` is
    a JSON file of moments (`read_highlights`) to caption instead of the
    milestones; `target` is the game hours the clock's bar runs to; `note` is a
    line for the end card."""
    footage = load_runs(run_dirs)
    frames = footage.frames
    if len(frames) < 2:
        names = ", ".join(map(str, run_dirs))
        raise SystemExit(f"{len(frames)} frames in {names}; a video needs 2 or more")
    launch = footage.launch
    clip: list[float] = []
    lift_in_clip = 0.0
    if len(launch) >= 2:
        clip, lift_in_clip = launch_timeline(launch, cut)
        clip_seconds = len(clip) / cut.fps
        if seconds is None:
            seconds = cut.seconds - cut.finale + cut.launch_finale + clip_seconds
        cut = replace(cut, finale=cut.launch_finale, launch=clip_seconds)
        if end_still is not None:
            print("the run has a launch clip; --end-still is not used", file=sys.stderr)
            end_still = None
    if seconds is not None:
        cut = replace(cut, seconds=seconds)
    summary = footage.summary
    # A run that stops at the launch stops its world before the next frame, so
    # the launch is in the summary and not in the frames.
    launched = summary.get("milestone_tick") if summary.get("until") == "rocket" else None
    launched = launched if launched is not None else frames[-1].get("rocket_launched_tick")
    if highlights is not None:
        moments = read_highlights(highlights)
    else:
        moments = [
            Moment(event.tick, event.title)
            for event in milestone_events(frames)
            if event.title != "Rocket launched"
        ]
    moments = [m for m in moments if frames[0]["tick"] <= m.tick <= frames[-1]["tick"]]
    clips = [m for m in moments if m.clip]

    targets, growth = camera_targets(frames, footage.placements, cut)
    if follow:
        targets = follow_targets(frames, cut)
    ticks = [record["tick"] for record in frames]
    holds = hold_seconds(ticks, [m.tick for m in moments if not m.clip])
    # The title card and the second after it play over the first OPENING_TICKS
    # after the agent's first machine, evenly, so the video opens on its first
    # drills at work rather than racing past them.
    built = next((p for p in footage.placements if p.machine and p.count > 0), None)
    opening = [
        i for i, tick in enumerate(ticks) if built is None or tick <= built.tick + OPENING_TICKS
    ][: max(1, len(ticks) // 20)]
    for i in opening:
        holds[i] += (cut.intro + 1) / len(opening)
    left = cut.body - len(clips) * CLIP_PLAY - sum(holds)
    if left < CAPTION_SECONDS:
        raise SystemExit(f"{cut.seconds:g} s leaves the frames {left:.1f} s; give more")
    durations = [d + h for d, h in zip(frame_durations(growth, left), holds, strict=True)]
    beats = aim_at_moments(frame_beats(frames, targets, durations, cut.fps), moments, frames, cut)
    # The opening is one shot on that first machine.
    if built is not None:
        for n in range(min(len(beats), round((cut.intro + 1) * cut.fps))):
            beat = beats[n]
            if beat.group is None:
                aim = _at((built.x, built.y), _least(frames[beat.index], cut), cut.aspect)
                beats[n] = replace(beat, aim=_inside(aim, beat.area), group=len(moments))
    beats, pushes = splice_clips(beats, clips, cut)
    cameras = shot_camera(
        [beat.aim for beat in beats],
        [beat.area for beat in beats],
        [beat.group for beat in beats],
        cut.fps,
    )
    for n, push in enumerate(pushes):
        if push is not None and push[1] > 0:
            cameras[n] = _inside(_between(cameras[n], push[0], push[1]), beats[n].area)
    # The title card sits over the frames' first seconds, which already move.
    body = [
        Shot(beat.layers, camera, beat.body) for beat, camera in zip(beats, cameras, strict=True)
    ]
    least = _least(frames[-1], cut)
    body_end = len(body) / cut.fps
    last = Path(frames[-1]["path"])
    last_area = Box(*frames[-1]["box"])
    if clip:
        # Push in to the clip's view and dissolve into its first shot.
        clip_area = Box(*launch[0]["box"])
        view = launch_camera(clip_area, cut)
        finale = finale_shots(
            last,
            last_area,
            least,
            body[-1].camera,
            view.center,
            (Path(launch[0]["path"]), clip_area),
            cut,
            end_tiles=view.height,
        )
        finale += [Shot(_launch_layers(launch, tick, clip_area), view) for tick in clip]
        start, order = float(frames[-1]["tick"]), float(launch[0]["tick"])
        count = round(cut.finale * cut.fps)
        finale_ticks = [start + (order - start) * n / count for n in range(count)] + clip
        outcome_at = body_end + cut.finale + lift_in_clip
    else:
        focus = _silo(footage.placements) or body[-1].camera.center
        finale = finale_shots(last, last_area, least, body[-1].camera, focus, end_still, cut)
        finale_ticks = [float(frames[-1]["tick"])] * len(finale)
        outcome_at = body_end + cut.finale * FINALE_MEET
    shots = body + finale
    total = round(cut.seconds * cut.fps)
    shots += [shots[-1]] * (total - len(shots))
    clock = [beat.tick for beat in beats] + finale_ticks
    clock += [clock[-1]] * (total - len(clock))
    for n in range(1, len(clock)):
        # A clip plays seconds that the frames after it then pass again.
        clock[n] = max(clock[n], clock[n - 1])

    # A moment's caption comes up as the clock reaches it, or once its clip has
    # dissolved in; the launch's over the clip once the rocket is above its
    # middle, or over the push-in.
    def clip_start(moment: Moment) -> float:
        first = moment.clip[0]["path"]
        n = next(i for i, beat in enumerate(beats) if beat.layers[-1].path == first)
        return n / cut.fps + CLIP_FADE

    titled = [m for m in moments if m.title]
    wanted = [
        clip_start(moment) if moment.clip else bisect_right(clock, moment.tick - 1) / cut.fps
        for moment in titled
    ]
    captions = [
        Caption(*times, _caption_when(moment.tick), moment.title or "")
        for moment, times in zip(titled, caption_times(wanted, body_end), strict=True)
        if times is not None
    ]
    if launched is not None:
        captions.append(
            Caption(outcome_at, cut.seconds - cut.outro, _caption_when(launched), "Rocket launched")
        )
    model = summary.get("model")
    card, end_card = _cards(
        cut,
        title=title or f"{model_name(model) if model else 'An AI agent'} plays Factorio",
        model=model,
        fresh=footage.fresh,
        skilled=bool(summary.get("skills") or summary.get("skill_sha256")),
        reached="a rocket" if launched is not None else _hms(frames[-1]["tick"]),
        hours=_clock((launched if launched is not None else frames[-1]["tick"]) / TICKS_PER_SECOND),
        note=note,
    )

    with tempfile.TemporaryDirectory(prefix="factobot-timelapse-") as scratch:
        ass = Path(scratch) / "overlay.ass"
        ass.write_text(
            overlay_ass(
                cut,
                ticks=clock,
                captions=captions,
                card=card,
                end_card=end_card,
                target=target * 3600 * TICKS_PER_SECOND if target else None,
            )
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{cut.width}x{cut.height}",
            "-r",
            str(cut.fps),
            "-i",
            "-",
            "-vf",
            f"ass='{ass}',format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "18",
            # Under the upload limits of the common video sites (X takes 512 MB):
            # grass and ore are noisy and need many bits.
            "-maxrate",
            "16M",
            "-bufsize",
            "32M",
            "-movflags",
            "+faststart",
            os.fspath(out),
        ]
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE)
        assert encoder.stdin is not None
        with multiprocessing.Pool(initializer=_start_drawing, initargs=(cut,)) as pool:
            for picture in pool.imap(_draw, shots, chunksize=8):
                encoder.stdin.write(picture)
        encoder.stdin.close()
        if encoder.wait() != 0:
            raise SystemExit(f"ffmpeg failed with exit code {encoder.returncode}")
    return out


def _size(text: str) -> tuple[int, int]:
    width, _, height = text.partition("x")
    return int(width), int(height)


def _area(text: str) -> tuple[float, float, float]:
    x, y, across = (float(part) for part in text.split(","))
    return x, y, across


def _point(text: str) -> tuple[float, float]:
    x, y = (float(part) for part in text.split(","))
    return x, y


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m factobot.timelapse",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    take = commands.add_parser("capture", help="capture frames of a running playtest's world")
    take.add_argument("run_dir", type=Path)
    take.add_argument("--every", type=float, default=30.0, help="game seconds between frames")
    take.add_argument("--size", type=_size, default=FRAME_SIZE, help="WIDTHxHEIGHT pixels")
    film = commands.add_parser(
        "shoot",
        help="film a few seconds of a save up close, for the video to cut to at a moment",
        description="Boot SAVE with a camera and film it running at its own speed into OUT, "
        "with a frames.jsonl. Name OUT in a --highlights file as a moment's clip. Example: "
        "shoot target/playtests/<run>/world/write-data/saves/autosave-1.zip -o clips/silo",
    )
    film.add_argument("save", type=Path)
    film.add_argument("-o", "--out", type=Path, required=True, help="the directory to write")
    film.add_argument(
        "--at",
        type=_point,
        metavar="X,Y",
        help="the map point to centre on [default: the character]",
    )
    film.add_argument("--zoom", type=float, default=CLIP_ZOOM, help="the camera's zoom")
    film.add_argument("--size", type=_size, default=CLIP_SIZE, help="WIDTHxHEIGHT pixels")
    film.add_argument("--seconds", type=float, default=CLIP_SECONDS, help="game seconds to film")
    film.add_argument("--every", type=int, default=CLIP_EVERY, help="ticks between shots")
    make = commands.add_parser("render", help="make the video from runs' frames")
    make.add_argument(
        "run_dirs",
        type=Path,
        nargs="+",
        metavar="RUN_DIR",
        help="a run, or a run and the runs continued from its saves, in order: joined on the "
        "game tick, each cut where the next starts",
    )
    make.add_argument("-o", "--out", type=Path, required=True, help="the .mp4 to write")
    make.add_argument(
        "--vertical",
        action="store_true",
        help=f"{VERTICAL.width}x{VERTICAL.height} instead of {LANDSCAPE.width}x{LANDSCAPE.height}",
    )
    make.add_argument(
        "--seconds",
        type=float,
        help=f"length of the video [default: {LANDSCAPE.seconds:g}, plus about 4 for a "
        "launch clip]",
    )
    make.add_argument("--title", help="the title card's headline [default: from the model]")
    make.add_argument(
        "--follow",
        action="store_true",
        help="follow the character, as close as the frames allow, with a ring over it where "
        "it is too small to see",
    )
    make.add_argument(
        "--highlights",
        type=Path,
        help="a JSON list of moments to caption instead of the milestones, each "
        '{"time": "7:15:48", "title": "Rocket silo placed"}, with "at": [x, y] to close in '
        'on and "clip": a directory `shoot` wrote (relative to the file) to cut to',
    )
    make.add_argument(
        "--target", type=float, metavar="HOURS", help="a bar under the clock up to this game time"
    )
    make.add_argument("--note", help="a line for the end card, such as a fact about the run")
    make.add_argument(
        "--end-still",
        type=Path,
        help="a sharper picture to push in on at the end, such as a 4K screenshot of the "
        "rocket silo from the run's last save; needs --end-still-area. Not used when the "
        "run has a launch clip",
    )
    make.add_argument(
        "--end-still-area",
        type=_area,
        metavar="X,Y,TILES",
        help="the map point at the centre of --end-still and how many tiles across it shows",
    )
    args = parser.parse_args(argv)
    if args.command == "capture":
        capture(args.run_dir, args.every, args.size, poll_seconds=2.0)
    elif args.command == "shoot":
        print(
            shoot(
                args.save,
                args.out,
                at=args.at,
                zoom=args.zoom,
                size=args.size,
                seconds=args.seconds,
                every=args.every,
            )
        )
    else:
        cut = VERTICAL if args.vertical else LANDSCAPE
        if args.seconds is not None:
            shortest = cut.intro + cut.finale + cut.outro + CAPTION_SECONDS
            if args.seconds <= shortest:
                parser.error(f"--seconds must be more than {shortest:g}")
        if (args.end_still is None) != (args.end_still_area is None):
            parser.error("--end-still and --end-still-area go together")
        if shutil.which("ffmpeg") is None:
            parser.error("render needs ffmpeg on PATH")
        still = None
        if args.end_still is not None:
            x, y, across = args.end_still_area
            with Image.open(args.end_still) as picture:
                aspect = picture.width / picture.height
            still = (args.end_still, _at((x, y), across, aspect))
        print(
            render(
                args.run_dirs,
                args.out,
                cut,
                seconds=args.seconds,
                title=args.title,
                end_still=still,
                follow=args.follow,
                highlights=args.highlights,
                target=args.target,
                note=args.note,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
