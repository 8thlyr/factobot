"""The camera client: real renders, and watching never changes the world."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from factobot.harness import start_world

pytestmark = pytest.mark.live

ASSEMBLER = (
    'game.surfaces[1].create_entity{name="assembling-machine-1", position={2.5, 2.5}, '
    'force="player"}'
)


def png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def test_camera_renders_the_map_without_joining_it(tmp_path: Path) -> None:
    with start_world(seed=5, camera=True, setup=ASSEMBLER) as world:
        camera = world.lua(
            'local p = game.get_player("factobot-camera"); '
            "return {spectator = p.controller_type == defines.controllers.spectator, "
            "body = p.character ~= nil}"
        )
        assert camera == {"spectator": True, "body": False}
        # The only character on the map is the agent's own body.
        assert world.lua('game.surfaces[1].count_entities_filtered{type="character"}') == 1

        shot = world.screenshot(tmp_path / "base.png", at=(2.5, 2.5), zoom=2, size=(640, 480))
        assert png_size(shot) == (640, 480)
        # A real render is mostly varied terrain and sprites, never a blank
        # frame: the compressed image of a flat colour is a few hundred bytes.
        assert shot.stat().st_size > 50_000


def test_spectators_do_not_change_the_world() -> None:
    def hash_at(tick: int, camera: bool) -> dict[str, object]:
        with start_world(seed=11, camera=camera) as world:
            world.lua("game.speed = 30")
            world.run_to_tick(tick)
            return world.world_hash()

    assert hash_at(9000, camera=True) == hash_at(9000, camera=False)
