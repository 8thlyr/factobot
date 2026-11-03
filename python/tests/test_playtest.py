"""The playtest harness stops Claude Code and cleans up its workspace even when
a harness call fails mid-run, never starts it on a milestone already reached,
and on SIGTERM stops the agent, saves the world and writes its summary."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import factobot.playtest as playtest
from factobot.client import Client
from factobot.harness import start_world


class BrokenWorld:
    """A world whose daemon dies once the agent is running."""

    game_port = 0

    def __init__(self, socket: Path) -> None:
        self.agent_socket = socket
        self.milestone_reads = 0

    def milestones(self) -> dict[str, Any]:
        self.milestone_reads += 1
        if self.milestone_reads > 1:
            raise ConnectionError("daemon is gone")
        return {"tick": 0, "packs": [{"name": "automation-science-pack"}]}

    def calls(self) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize("ignores_sigterm", [False, True], ids=["terminated", "killed"])
def test_agent_is_stopped_and_workspace_removed_when_harness_call_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ignores_sigterm: bool
) -> None:
    pid_file = tmp_path / "agent.pid"
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    claude = stub_dir / "claude"
    trap = "trap '' TERM\n" if ignores_sigterm else ""
    claude.write_text(f"#!/bin/sh\n{trap}echo $$ > {pid_file}\nexec sleep 600\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub_dir}:{os.environ['PATH']}")

    workspaces = tmp_path / "tmp"
    workspaces.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", os.fspath(workspaces))
    monkeypatch.setattr(playtest, "find_fac", lambda: tmp_path / "fac")
    monkeypatch.setattr(playtest, "AGENT_STOP_GRACE", 0.5)

    @contextmanager
    def start_world(**_: Any) -> Iterator[BrokenWorld]:
        yield BrokenWorld(tmp_path / "agent.sock")

    monkeypatch.setattr(playtest, "start_world", start_world)

    with pytest.raises(ConnectionError, match="daemon is gone"):
        playtest.run_playtest(
            "task",
            tmp_path / "out",
            model="sonnet",
            seed=1,
            camera=False,
            timeout=0.2,
            until="automation-science-pack",
        )

    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert list(workspaces.iterdir()) == []


class ReachedWorld:
    """A world, say from a save, that reached red science before this run."""

    game_port = 0

    def __init__(self, socket: Path) -> None:
        self.agent_socket = socket

    def milestones(self) -> dict[str, Any]:
        return {
            "tick": 90000,
            "packs": [{"name": "automation-science-pack", "first_automated_research": 54321}],
        }

    def calls(self) -> list[dict[str, Any]]:
        return []


def test_until_refuses_a_milestone_the_world_already_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = tmp_path / "agent-started"
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    claude = stub_dir / "claude"
    claude.write_text(f"#!/bin/sh\ntouch {started}\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub_dir}:{os.environ['PATH']}")
    monkeypatch.setattr(playtest, "find_fac", lambda: tmp_path / "fac")

    @contextmanager
    def start_world(**_: Any) -> Iterator[ReachedWorld]:
        yield ReachedWorld(tmp_path / "agent.sock")

    monkeypatch.setattr(playtest, "start_world", start_world)

    with pytest.raises(ValueError, match="already reached automation-science-pack at tick 54321"):
        playtest.run_playtest(
            "task",
            tmp_path / "out",
            model="sonnet",
            seed=1,
            camera=False,
            timeout=5,
            until="automation-science-pack",
            save=tmp_path / "save.zip",
        )

    assert not started.exists()
    assert not (tmp_path / "out" / "summary.json").exists()


@pytest.mark.live
def test_sigterm_stops_the_agent_then_saves_the_world(tmp_path: Path) -> None:
    pid_file = tmp_path / "agent.pid"
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    claude = stub_dir / "claude"
    claude.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 600\n")
    claude.chmod(0o755)
    task = tmp_path / "task.md"
    task.write_text("Look around.\n")
    out = tmp_path / "out"
    runner = subprocess.Popen(
        [sys.executable, "-m", "factobot.playtest", task, "--out", out, "--seed", "3"],
        env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
    )
    try:
        deadline = time.monotonic() + 180
        while not pid_file.exists():
            assert runner.poll() is None and time.monotonic() < deadline
            time.sleep(0.1)
        place = "game.surfaces[1].create_entity{name='wooden-chest', position={3.5, 3.5}}"
        chest = "game.surfaces[1].find_entity('wooden-chest', {3.5, 3.5})"
        dev = Client(out / "world" / "dev" / "dev.sock")
        dev.call("lua", {"code": place})
        dev.close()
        # As `systemctl stop` does: a second SIGTERM once the unit's main process exits.
        runner.send_signal(signal.SIGTERM)
        time.sleep(0.02)
        runner.send_signal(signal.SIGTERM)
        assert runner.wait(timeout=120) == 1
    finally:
        if runner.poll() is None:
            runner.kill()

    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    summary = json.loads((out / "summary.json").read_text())
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
    assert not (out / "world" / "save.tmp.zip").exists()
    with start_world(save=out / "world" / "save.zip") as restored:
        restored.pause()
        assert restored.tick() >= summary["end_tick"]
        assert restored.lua(f"{chest} ~= nil") is True
