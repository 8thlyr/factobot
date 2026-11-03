"""Spectator clients: real renders, remote watchers, and watching never changes the world."""

from __future__ import annotations

import contextlib
import os
import struct
import subprocess
import time
from pathlib import Path

import pytest

from factobot.harness import World, start_world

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


# Input actions a spectator could otherwise send: research, console and chat,
# entity and train settings, admin and permission edits.
DENIED = [
    "start_research",
    "cancel_research",
    "move_research",
    "write_to_console",
    "admin_action",
    "edit_permission_group",
    "open_gui",
    "set_filter",
    "rotate_entity",
    "build",
    "deconstruct",
    "craft",
    "launch_rocket",
    "lua_shortcut",
    "change_multiplayer_config",
]


def test_spectators_may_only_look() -> None:
    with start_world(seed=5, camera=True) as world:
        before = world.world_hash()
        seen = world.lua(
            'local g = game.get_player("factobot-camera").permission_group; '
            "local t = {} for name, a in pairs(defines.input_action) do "
            "if g.allows_action(a) then t[#t + 1] = name end end; table.sort(t); "
            "return {group = g.name, allowed = t}"
        )
        assert seen["group"] == "factobot-spectators"
        allowed = set(seen["allowed"])
        assert "start_walking" in allowed
        assert not set(DENIED) & allowed
        # Everything allowed only moves the view or opens a read-only window.
        assert all(
            a == "start_walking"
            or a.startswith(("open_", "remote_view_"))
            or a in ("spectator_change_surface", "toggle_show_entity_info")
            for a in allowed
        ), allowed
        # The agent is a character with no player, so the camera is the only
        # player; the daemon's RCON commands still work and change nothing.
        assert world.lua("#game.players") == 1
        assert world.world_hash()["hash"] == before["hash"]


def spectator(world: World, name: str) -> dict[str, object] | None:
    return world.lua(
        f'local p = game.get_player("{name}"); '
        "if not (p and p.connected) then return nil end; "
        "return {spectator = p.controller_type == defines.controllers.spectator, "
        "body = p.character ~= nil, group = p.permission_group.name}"
    )


def test_fac_watch_joins_a_listening_daemon_as_a_spectator(tmp_path: Path) -> None:
    # 127.0.0.2 stands in for a tailnet address: the daemon's own camera has
    # to follow the server there, and `fac watch` joins from outside.
    with start_world(seed=5, camera=True, listen="127.0.0.2") as world:
        assert spectator(world, "factobot-camera") == {
            "spectator": True,
            "body": False,
            "group": "factobot-spectators",
        }

        env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
        env["XDG_STATE_HOME"] = os.fspath(tmp_path)
        # Any name joins as a spectator, not only the harness's `factobot-*`.
        fac = os.environ["FACTOBOT_FAC"]
        watcher = subprocess.Popen(
            ["xvfb-run", "-a", fac, "watch", f"127.0.0.2:{world.game_port}", "--name", "jc"],
            env=env,
            start_new_session=True,
        )
        log = tmp_path / "factobot/watch/jc/client.log"
        try:
            deadline = time.monotonic() + 180
            while (seen := spectator(world, "jc")) is None:
                assert watcher.poll() is None, (
                    log.read_text()
                    if log.exists()
                    else f"fac watch exited {watcher.returncode} before writing {log}"
                )
                assert time.monotonic() < deadline, "fac watch did not join"
                time.sleep(0.5)
            assert seen == {"spectator": True, "body": False, "group": "factobot-spectators"}
            # The only character on the map is still the agent's own body.
            assert world.lua('game.surfaces[1].count_entities_filtered{type="character"}') == 1
        finally:
            # The group is already gone when fac watch died early.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(watcher.pid, 15)
            watcher.wait(timeout=30)
