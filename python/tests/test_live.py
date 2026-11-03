"""End-to-end: Python client -> fac daemon -> headless server -> factobot mod."""

from __future__ import annotations

import contextlib
import os
import select
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from factobot import FactobotError
from factobot.client import Client
from factobot.harness import World, find_fac, start_world

pytestmark = pytest.mark.live

CHEST = 'game.surfaces[1].create_entity{name="wooden-chest", position={3.5, 3.5}, force="player"}'


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    with start_world(seed=1) as world:
        yield world


def test_world_runs_in_real_time_without_players(world: World) -> None:
    first = world.agent.status()
    time.sleep(1.0)
    second = world.agent.status()

    game = second["game"]
    assert game["game_version"] == os.environ.get("FACTORIO_VERSION", game["game_version"])
    assert game["connected_players"] == 0
    assert game["tick_paused"] is False
    # 1 s at 60 UPS; allow scheduling slack but catch an auto-paused server.
    assert second["game"]["tick"] - first["game"]["tick"] >= 30


def test_unknown_method_is_a_typed_error(world: World) -> None:
    with pytest.raises(FactobotError) as raised:
        world.agent.call("no_such_method")
    assert raised.value.code == "unknown_method"


def test_agent_socket_has_no_harness_tools(world: World) -> None:
    for method, params in [("lua", {"code": "game.speed = 1000"}), ("world_hash", None)]:
        with pytest.raises(FactobotError) as raised:
            world.agent.call(method, params)
        assert raised.value.code == "unknown_method"
    assert world.lua("game.speed") == 1


def test_calls_are_logged_with_game_ticks(world: World) -> None:
    world.agent.status()
    entry = world.calls()[-1]
    assert entry["surface"] == "agent"
    assert entry["method"] == "status"
    assert entry["tick"] == entry["response"]["result"]["game"]["tick"]


def test_rejected_calls_are_logged_with_game_ticks(world: World) -> None:
    before = world.agent.status()["game"]["tick"]
    with pytest.raises(FactobotError):
        world.agent.call("craft", {"recipe": "no-such-recipe"})
    entry = world.calls()[-1]
    after = world.agent.status()["game"]["tick"]

    assert entry["method"] == "craft"
    assert entry["response"]["error"]["code"] == "rejected"
    assert before <= entry["tick"] <= after


def test_world_is_base_game_peaceful_without_enemy_bases(world: World) -> None:
    assert world.lua("game.surfaces[1].peaceful_mode") is True
    enemies = world.lua('game.surfaces[1].count_entities_filtered{force="enemy"}')
    assert enemies == 0
    # Base game only: the headless build bundles expansion content packs.
    assert set(world.lua("script.active_mods")) == {"base", "factobot"}


def test_daemon_fails_when_the_server_dies() -> None:
    with start_world(seed=4) as world:
        server = subprocess.run(
            ["pgrep", "-f", "--", f"--config {world.run_dir}/config.ini"],
            capture_output=True,
            text=True,
            check=True,
        )
        os.kill(int(server.stdout.split()[0]), signal.SIGKILL)
        assert world.process.wait(timeout=10) != 0
    # A failed daemon keeps its run directory as evidence.
    assert (world.run_dir / "server.log").exists()
    shutil.rmtree(world.run_dir)


def world_processes(world: World) -> list[int]:
    """Every process of a world: the harness starts the daemon in a session of
    its own, and the server and clients stay in it."""
    pids = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if os.getsid(int(entry.name)) == world.process.pid:
                    pids.append(int(entry.name))
            except ProcessLookupError:
                pass
    return pids


def test_sigterm_to_every_process_of_a_world_keeps_its_save(tmp_path: Path) -> None:
    """`systemctl stop` signals every process of the unit, server included, and
    signals them again once the unit's main process exits. A second signal used
    to kill the server mid-save and leave the world as it was at the start."""
    with start_world(seed=3, run_dir=tmp_path / "world") as world:
        # Enough entities that saving takes longer than the gap between signals.
        world.lua(
            "local s = game.surfaces[1] for x = -150, 150 do for y = -150, 150 do "
            "s.create_entity{name='wooden-chest', position={x + 0.5, y + 200.5}, force='player'} "
            "end end"
        )
        world.lua(CHEST)
        world.run_ticks(60)
        world.lua("game.tick_paused = false")
        processes = world_processes(world)
        assert len(processes) >= 2
        for _ in range(2):
            for pid in processes:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGTERM)
            time.sleep(0.02)
        assert world.process.wait(timeout=90) == 0

    assert not (tmp_path / "world" / "save.tmp.zip").exists()
    with start_world(save=tmp_path / "world" / "save.zip") as restored:
        restored.pause()
        # Every chest: a save cut short, or one from before the chests, has fewer.
        count = "game.surfaces[1].count_entities_filtered{name='wooden-chest'}"
        assert restored.lua(count) == 301 * 301 + 1
        chest = "game.surfaces[1].find_entity('wooden-chest', {3.5, 3.5})"
        assert restored.lua(f"{chest} ~= nil") is True


def _free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_sighup_from_a_closed_terminal_keeps_its_save(tmp_path: Path) -> None:
    """A closed terminal sends SIGHUP and fails every later write to it. The
    daemon's stopping message used to panic there, before the save, and the
    server died with the world unsaved."""
    run_dir = tmp_path / "world"
    dev_sock = run_dir / "dev" / "dev.sock"
    master_fd, terminal = os.openpty()
    # A file object, so closing it again in the finally is harmless.
    master = os.fdopen(master_fd, "rb", buffering=0)
    try:
        daemon = subprocess.Popen(
            [
                os.fspath(find_fac()),
                "daemon",
                "--run-dir",
                os.fspath(run_dir),
                "--rcon-port",
                str(_free_port(socket.SOCK_STREAM)),
                "--game-port",
                str(_free_port(socket.SOCK_DGRAM)),
                "--seed",
                "3",
            ],
            env={
                **os.environ,
                "FACTOBOT_SOCKET": os.fspath(run_dir / "agent" / "fac.sock"),
                "FACTOBOT_DEV_SOCKET": os.fspath(dev_sock),
            },
            stdin=subprocess.DEVNULL,
            stdout=terminal,
            stderr=terminal,
            start_new_session=True,
        )
    except BaseException:
        master.close()
        raise
    finally:
        os.close(terminal)
    try:
        output = b""
        deadline = time.monotonic() + 120
        while b"daemon ready" not in output:
            assert time.monotonic() < deadline, output
            if select.select([master], [], [], 1.0)[0]:
                output += master.read(4096)
        dev = Client(dev_sock)
        dev.call("lua", {"code": CHEST})
        dev.close()
        # The terminal goes away, then the kernel hangs up its processes.
        master.close()
        daemon.send_signal(signal.SIGHUP)
        assert daemon.wait(timeout=90) == 0
    finally:
        master.close()
        if daemon.poll() is None:
            os.killpg(daemon.pid, signal.SIGKILL)
            daemon.wait()

    assert not (run_dir / "save.tmp.zip").exists()
    with start_world(save=run_dir / "save.zip") as restored:
        restored.pause()
        chest = "game.surfaces[1].find_entity('wooden-chest', {3.5, 3.5})"
        assert restored.lua(f"{chest} ~= nil") is True


def scripted_run(seed: int) -> dict[str, object]:
    """The same inputs at the same ticks, from a fresh world."""
    with start_world(seed=seed, speed=20) as world:
        world.run_to_tick(300)
        world.lua(CHEST)
        world.run_to_tick(900)
        return world.world_hash()


def test_same_seed_and_inputs_give_the_same_world() -> None:
    first, second = scripted_run(7), scripted_run(7)
    assert first == second
    assert first["tick"] == 900
    assert scripted_run(8)["hash"] != first["hash"]


def test_snapshot_restores_the_world(tmp_path: Path) -> None:
    snapshot = tmp_path / "chest.zip"
    with start_world(seed=3, speed=20) as world:
        world.lua(CHEST)
        tick = world.run_ticks(60)
        before = world.world_hash()
        world.snapshot(snapshot)
        assert world.world_hash() == before

    with start_world(save=snapshot) as restored:
        restored.pause()
        assert restored.tick() == tick
        assert restored.world_hash() == before
