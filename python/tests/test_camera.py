"""Spectator clients: real renders, remote watchers, and watching never changes the world."""

from __future__ import annotations

import contextlib
import json
import math
import os
import signal
import struct
import subprocess
import time
from pathlib import Path

import pytest
from PIL import Image

from factobot import sandbox
from factobot.client import FactobotError
from factobot.harness import World, find_agent_fac, start_world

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


SCREEN = (1920, 1080)
TILE_PX = 32  # at zoom 1


def on_screen(
    position: tuple[float, float], center: dict[str, float], zoom: float
) -> tuple[float, float]:
    """Where map `position` lands in a SCREEN-sized shot centred on `center` at `zoom`."""
    return (
        SCREEN[0] / 2 + (position[0] - center["x"]) * TILE_PX * zoom,
        SCREEN[1] / 2 + (position[1] - center["y"]) * TILE_PX * zoom,
    )


def warning_yellow(
    path: Path, machine: tuple[float, float], center: dict[str, float], zoom: float
) -> list[tuple[int, int]]:
    """Pixels of the yellow of a warning icon (the unplugged plug), whatever
    the daylight (no blue, green about 0.78 of red), within two tiles of where
    `machine` lands in the shot at `path`."""
    x, y = on_screen(machine, center, zoom)
    reach = 2 * TILE_PX * zoom
    left, top, right, bottom = (
        round(edge) for edge in (x - reach, y - reach, x + reach, y + reach)
    )
    data = Image.open(path).crop((left, top, right, bottom)).convert("RGB").tobytes()
    return [
        (left + i % (right - left), top + i // (right - left))
        for i, (r, g, b) in enumerate(zip(data[0::3], data[1::3], data[2::3], strict=True))
        if b < 25 and r > 120 and abs(g - 0.78 * r) < 0.1 * r
    ]


def assert_warning_icon_at(
    path: Path, machine: tuple[float, float], center: dict[str, float], zoom: float
) -> None:
    """The shot at `path`, centred on `center` at `zoom`, shows the warning
    icon of the 3x3 machine at `machine` at that zoom's size, where its offset
    from the centre puts it."""
    pixels = warning_yellow(path, machine, center, zoom)
    # About 420 pixels at zoom 1, a quarter of that at 0.5.
    assert 150 * zoom**2 < len(pixels) < 600 * zoom**2
    # The icon's yellow is centred a quarter of a tile above the machine's
    # centre; a shot centred a tile off would put it a whole tile away.
    icon = (
        sum(x for x, _ in pixels) / len(pixels),
        sum(y for _, y in pixels) / len(pixels),
    )
    expected = on_screen(machine, center, zoom)
    assert math.dist(icon, expected) < 0.4 * TILE_PX * zoom, (icon, expected)


def fac_in_sandbox(world: World, home: Path, script: str) -> list[dict[str, object]]:
    """Run `fac` commands as a playtest agent does, in its sandbox; one result per line."""
    (home / "work").mkdir(parents=True, exist_ok=True)
    with sandbox.start(
        ["/bin/sh", "-c", script],
        env=sandbox.base_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        home=home,
        socket_dir=world.agent_socket.parent,
        fac=find_agent_fac(),
        binaries={},
    ) as process:
        stdout, stderr = process.communicate(timeout=180)
    assert process.returncode == 0, stdout.decode() + stderr.decode()
    return [json.loads(line) for line in stdout.decode().splitlines()]


def test_fac_screenshot_shows_the_agents_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with start_world(seed=5, camera=True) as world:
        world.pause()
        here = world.agent.call("observe", {"radius": 1})["position"]
        # Several tiles from where it spawned, and off the tile grid.
        world.lua(f"storage.agent.character.teleport{{{here['x'] + 4.3}, {here['y'] - 3.6}}}")
        body = world.lua("storage.agent.character.position")
        # An assembler in no pole's supply area, up and to the left of the agent.
        machine = (math.floor(body["x"]) - 19.5, math.floor(body["y"]) - 9.5)
        world.lua(
            'local a = game.surfaces[1].create_entity{name="assembling-machine-1", '
            f'position={{{machine[0]}, {machine[1]}}}, force="player"}}; '
            'a.set_recipe("iron-gear-wheel")'
        )
        tick = world.run_ticks(2)

        # As a playtest agent runs it: the agent's `fac` in the sandbox,
        # writing into its working directory.
        home = tmp_path / "home"
        first, second = fac_in_sandbox(world, home, "fac screenshot && fac screenshot")
        shot = first["result"]
        assert isinstance(shot, dict)
        assert shot["path"] == f"/home/agent/work/screenshot-{tick}.png"
        # A second shot on the same tick goes to a new file.
        assert second["result"] == {**shot, "path": f"/home/agent/work/screenshot-{tick}-2.png"}
        assert (shot["tick"], shot["width"], shot["height"], shot["zoom"]) == (tick, *SCREEN, 1)
        center = {"x": round(body["x"], 2), "y": round(body["y"], 2)}
        assert shot["center"] == center
        half = (SCREEN[0] / TILE_PX / 2, SCREEN[1] / TILE_PX / 2)  # 30 x 16.875 tiles
        assert shot["area"] == {
            "left_top": {
                "x": pytest.approx(body["x"] - half[0], abs=0.01),
                "y": pytest.approx(body["y"] - half[1], abs=0.01),
            },
            "right_bottom": {
                "x": pytest.approx(body["x"] + half[0], abs=0.01),
                "y": pytest.approx(body["y"] + half[1], abs=0.01),
            },
        }
        png = home / "work" / f"screenshot-{tick}.png"
        assert Image.open(png).size == SCREEN

        # The image is centred on the body: the plug icon a player sees over
        # an unplugged machine is where the machine's offset from the body
        # puts it, to within a fraction of a tile.
        assert_warning_icon_at(png, machine, body, zoom=1)

        # A player zooms out as far as the map the body has revealed: at 0.5
        # the machine is half as far from the centre, and its icon half as wide.
        far = world.agent.screenshot(tmp_path / "far.png", zoom=0.5)
        assert far["area"]["right_bottom"]["x"] - far["area"]["left_top"]["x"] == pytest.approx(120)
        assert Image.open(tmp_path / "far.png").size == SCREEN
        assert_warning_icon_at(tmp_path / "far.png", machine, body, zoom=0.5)
        # And in to 3, no further either way.
        for zoom in (0.49, 3.01):
            with pytest.raises(FactobotError) as refused:
                world.agent.call("screen", {"zoom": zoom})
            assert refused.value.code == "bad_request"
            assert "0.5 to 3" in refused.value.message

        # Powered, the same machine shows no warning: the yellow was the icon.
        world.lua(
            "local s = game.surfaces[1]; "
            f's.create_entity{{name="small-electric-pole", position={{{machine[0] + 2}, '
            f'{machine[1] + 2}}}, force="player"}}; '
            f'local e = s.create_entity{{name="electric-energy-interface", position={{'
            f'{machine[0] + 4.5}, {machine[1] + 2.5}}}, force="player"}}; '
            "e.power_production = 1e6; e.electric_buffer_size = 1e7"
        )
        world.run_ticks(60)
        # A relative path comes back absolute, as `fac screenshot` prints it.
        monkeypatch.chdir(tmp_path)
        powered = world.agent.screenshot("powered.png")
        assert powered["center"] == center
        assert powered["path"] == os.fspath(tmp_path / "powered.png")
        assert len(warning_yellow(tmp_path / "powered.png", machine, body, zoom=1)) < 15

        # The grid: a line along the tile edge every 10 tiles, where the
        # shot's own coordinates put it, and none when asked for none. The
        # world is paused, so the two shots differ only by the grid.
        plain = world.agent.screenshot(tmp_path / "plain.png", grid=False)
        assert powered["grid_tiles"] == 10
        assert "grid_tiles" not in plain

        def column(name: str, x: int) -> float:
            strip = Image.open(tmp_path / name).convert("L").crop((x, 0, x + 1, SCREEN[1]))
            return sum(strip.tobytes()) / SCREEN[1]

        line = round(on_screen((math.ceil(body["x"] / 10) * 10, 0), body, 1)[0])
        lighter = max(
            column("powered.png", x) - column("plain.png", x) for x in range(line - 1, line + 2)
        )
        assert lighter > 15
        # Six pixels left of the line, away from the labels on its right: no grid.
        assert abs(column("powered.png", line - 6) - column("plain.png", line - 6)) < 3

        # The call log keeps the image's size, not megabytes of it.
        logged = [
            call["response"]["result"]
            for call in world.calls()
            if call["method"] == "screen" and call["response"]["ok"]
        ]
        assert len(logged) == 5
        for result in logged:
            assert "png_base64" not in result
            assert result["png_base64_bytes"] > 1_000_000


def test_fac_screenshot_needs_a_camera(tmp_path: Path) -> None:
    with start_world(seed=5) as world:
        ran = subprocess.run(
            [find_agent_fac(), "screenshot"],
            cwd=tmp_path,
            env={**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)},
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert ran.returncode != 0
    error = json.loads(ran.stdout)["error"]
    assert error["code"] == "unavailable"
    assert "started with a camera" in error["message"]
    assert list(tmp_path.iterdir()) == []


def test_fac_screenshot_fails_once_the_camera_has_left(tmp_path: Path) -> None:
    with start_world(seed=5, camera=True) as world:
        # The camera client dies after joining: the world has a camera, but
        # not in the game.
        config = os.fspath(world.run_dir / "factobot-camera" / "config.ini").encode()
        camera: list[int] = []
        for proc in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                if config in (proc / "cmdline").read_bytes().split(b"\0"):
                    camera.append(int(proc.name))
        assert len(camera) == 1
        os.kill(camera[0], signal.SIGKILL)
        deadline = time.monotonic() + 120
        while world.lua('game.get_player("factobot-camera").connected'):
            assert time.monotonic() < deadline, "the server still has the killed camera"
            time.sleep(0.5)

        ran = subprocess.run(
            [find_agent_fac(), "screenshot"],
            cwd=tmp_path,
            env={**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)},
            capture_output=True,
            text=True,
            timeout=60,
        )
        # Only the screenshot is lost: the agent plays on.
        assert "position" in world.agent.call("observe", {"radius": 1})
    assert ran.returncode != 0
    error = json.loads(ran.stdout)["error"]
    assert error["code"] == "unavailable"
    assert error["message"] == "the camera is not connected"
    assert list(tmp_path.iterdir()) == []


def test_spectators_do_not_change_the_world() -> None:
    def hash_at(tick: int, camera: bool) -> dict[str, object]:
        with start_world(seed=11, camera=camera) as world:
            world.lua("game.speed = 30")
            world.run_to_tick(tick)
            return world.world_hash()

    assert hash_at(9000, camera=True) == hash_at(9000, camera=False)


# Exactly what the spectator group allows (SPECTATOR_ACTIONS in
# mod/factobot/control.lua, decision 38): moving the view and read-only windows.
ALLOWED = {
    "start_walking",
    "remote_view_surface",
    "remote_view_entity",
    "spectator_change_surface",
    "toggle_show_entity_info",
    "open_production_gui",
    "open_bonus_gui",
    "open_achievements_gui",
    "open_trains_gui",
    "open_logistics_gui",
    "open_global_electric_network_gui",
}


def test_spectators_may_only_look() -> None:
    with start_world(seed=5, camera=True) as world:
        seen = world.lua(
            'local g = game.get_player("factobot-camera").permission_group; '
            "local t = {} for name, a in pairs(defines.input_action) do "
            "if g.allows_action(a) then t[#t + 1] = name end end; table.sort(t); "
            "return {group = g.name, allowed = t}"
        )
        assert seen["group"] == "factobot-spectators"
        assert set(seen["allowed"]) == ALLOWED
        # The agent is a character with no player, so the camera is the only
        # player. The world hash with and without a camera is checked by
        # test_spectators_do_not_change_the_world.
        assert world.lua("#game.players") == 1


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
