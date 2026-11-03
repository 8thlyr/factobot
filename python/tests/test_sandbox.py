"""What an agent can reach from inside the playtest sandbox: `fac` and the agent socket only."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from factobot import sandbox
from factobot.harness import World, find_fac, start_world

pytestmark = pytest.mark.live

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    # Under the repo, as a playtest's run directory is, so its absence inside
    # the sandbox shows the repo is not mounted (all of /tmp is hidden anyway).
    run_dir = Path(tempfile.mkdtemp(prefix="sandbox-test-", dir=REPO / "target"))
    try:
        with start_world(seed=1, run_dir=run_dir) as world:
            yield world
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def in_sandbox(world: World, tmp_path: Path, script: str) -> str:
    home = tmp_path / "home"
    (home / "work").mkdir(parents=True)
    sandbox.write_wrapper(tmp_path / "bin")
    command = sandbox.bwrap_command(
        ["/bin/sh", "-c", script],
        home=home,
        socket_dir=world.agent_socket.parent,
        fac=find_fac().absolute(),
        wrapper_dir=tmp_path / "bin",
        binaries={},
    )
    done = subprocess.run(
        command, env=sandbox.base_env(), capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_agent_reaches_the_game_through_fac(world: World, tmp_path: Path) -> None:
    out = in_sandbox(world, tmp_path, "fac observe")
    assert '"ok":true' in out


def test_harness_subcommands_are_refused(world: World, tmp_path: Path) -> None:
    out = in_sandbox(world, tmp_path, "fac dev lua game.tick; fac daemon; true")
    assert out.count('"code":"forbidden"') == 2


def test_harness_files_are_absent(world: World, tmp_path: Path) -> None:
    run_dir = world.run_dir
    hidden = [
        REPO,
        REPO / "AGENTS.md",
        run_dir,
        run_dir / "config.ini",
        run_dir / "calls.jsonl",
        run_dir / "dev" / "dev.sock",
        find_fac().absolute(),
        Path.home(),
        Path(f"/run/user/{os.getuid()}"),
    ]
    script = "; ".join(f"test -e '{path}' && echo 'visible {path}'" for path in hidden)
    out = in_sandbox(world, tmp_path, f"{script}; ls -A /tmp /run/factobot")
    assert "visible" not in out
    # /tmp is empty and the socket directory holds the agent socket alone.
    assert out.split() == ["/run/factobot:", "fac.sock", "/tmp:"]


def test_real_fac_cannot_reach_the_dev_socket(world: World, tmp_path: Path) -> None:
    dev_socket = world.run_dir / "dev" / "dev.sock"
    out = in_sandbox(
        world,
        tmp_path,
        f"/opt/factobot/libexec/fac --dev-socket {dev_socket} dev lua game.tick 2>&1; true",
    )
    assert '"ok":true' not in out


def test_other_processes_are_invisible(world: World, tmp_path: Path) -> None:
    # The server's command line holds the RCON password.
    server = world.process.pid
    out = in_sandbox(
        world,
        tmp_path,
        f"test -e /proc/{server} && echo 'daemon visible'; "
        "cat /proc/[0-9]*/cmdline | tr '\\0' ' ' | grep -c -e '--rcon-''password'; true",
    )
    assert "daemon visible" not in out
    assert out.split() == ["0"]
