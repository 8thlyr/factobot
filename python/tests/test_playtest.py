"""The playtest harness stops Claude Code and cleans up its workspace even when
a harness call fails mid-run, never starts it on a milestone already reached,
and on SIGTERM stops the agent, saves the world and writes its summary."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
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


class FreshWorld:
    """A new map: tick 0, no science packs made."""

    game_port = 0

    def __init__(self, socket: Path) -> None:
        self.agent_socket = socket

    def milestones(self) -> dict[str, Any]:
        return {"tick": 0, "packs": []}

    def calls(self) -> list[dict[str, Any]]:
        return []


def test_stop_during_world_boot_never_starts_the_agent(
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
    stop = threading.Event()

    @contextmanager
    def start_world(**_: Any) -> Iterator[FreshWorld]:
        # The stop signal lands while the world boots.
        stop.set()
        yield FreshWorld(tmp_path / "agent.sock")

    monkeypatch.setattr(playtest, "start_world", start_world)

    summary = playtest.run_playtest(
        "task", tmp_path / "out", model="sonnet", seed=1, camera=False, timeout=5, stop=stop
    )

    assert not started.exists()
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
    assert summary["exit_code"] is None


class SavingWorld:
    """A world whose daemon got the stop signal and is saving: every poll fails."""

    game_port = 0

    def __init__(self, socket: Path) -> None:
        self.agent_socket = socket

    def milestones(self) -> dict[str, Any]:
        raise ConnectionError("daemon closed the connection")

    def calls(self) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize("fails", ["daemon-exits", "first-poll"])
@pytest.mark.parametrize("stopped", [True, False], ids=["stopped", "not-stopped"])
def test_world_that_fails_to_boot_after_a_stop_still_writes_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: str, stopped: bool
) -> None:
    """`systemctl stop` during boot signals the daemon too, so it exits before
    it is ready or stops answering before the runner's first poll."""
    started = tmp_path / "agent-started"
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    claude = stub_dir / "claude"
    claude.write_text(f"#!/bin/sh\ntouch {started}\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub_dir}:{os.environ['PATH']}")
    monkeypatch.setattr(playtest, "find_fac", lambda: tmp_path / "fac")
    monkeypatch.setattr(playtest, "STOP_SIGNAL_GRACE", 0.1)
    stop = threading.Event()

    @contextmanager
    def start_world(**_: Any) -> Iterator[SavingWorld]:
        if stopped:
            stop.set()
        if fails == "daemon-exits":
            raise RuntimeError("fac daemon did not start:\n")
        yield SavingWorld(tmp_path / "agent.sock")

    monkeypatch.setattr(playtest, "start_world", start_world)
    # A reused --out: an earlier run's transcript must not leak into this summary.
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "transcript.jsonl").write_text(
        json.dumps({"type": "result", "num_turns": 42, "total_cost_usd": 1.5, "result": "old"})
        + "\n"
    )

    def run() -> dict[str, Any]:
        return playtest.run_playtest(
            "task",
            tmp_path / "out",
            model="sonnet",
            seed=1,
            camera=False,
            timeout=5,
            until="automation-science-pack",
            stop=stop,
        )

    if not stopped:
        # Without a stop signal a world that fails to boot is an error.
        with pytest.raises((RuntimeError, ConnectionError)):
            run()
        assert not (tmp_path / "out" / "summary.json").exists()
        return

    summary = run()

    assert not started.exists()
    assert json.loads((tmp_path / "out" / "summary.json").read_text()) == summary
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
    assert summary["exit_code"] is None
    assert summary["milestone_tick"] is None
    assert summary["start_tick"] is None
    assert summary["end_tick"] is None
    assert summary["packs"] is None
    assert summary["turns"] is None
    assert summary["cost_usd"] is None
    assert summary["final_answer"] is None


def start_runner(tmp_path: Path) -> tuple[subprocess.Popen[bytes], int]:
    """A playtest run, with a stub agent that sleeps, once the agent is up.
    Returns the runner and the agent's pid."""
    pid_file = tmp_path / "agent.pid"
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    claude = stub_dir / "claude"
    claude.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 600\n")
    claude.chmod(0o755)
    task = tmp_path / "task.md"
    task.write_text("Look around.\n")
    runner = subprocess.Popen(
        [sys.executable, "-m", "factobot.playtest", task, "--out", tmp_path / "out", "--seed", "3"],
        env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
    )
    deadline = time.monotonic() + 180
    while not pid_file.exists() or not pid_file.read_text().strip():
        if runner.poll() is not None or time.monotonic() > deadline:
            runner.kill()
            raise RuntimeError("the playtest runner did not start its agent")
        time.sleep(0.1)
    return runner, int(pid_file.read_text())


def world_processes(runner: subprocess.Popen[bytes]) -> list[int]:
    """The daemon the runner started and every process in its session: server
    and clients."""
    children = Path(f"/proc/{runner.pid}/task/{runner.pid}/children").read_text().split()
    daemon = next(int(pid) for pid in children if os.getsid(int(pid)) == int(pid))
    pids = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(ProcessLookupError):
                if os.getsid(int(entry.name)) == daemon:
                    pids.append(int(entry.name))
    return pids


@pytest.mark.live
def test_sigterm_stops_the_agent_then_saves_the_world(tmp_path: Path) -> None:
    out = tmp_path / "out"
    runner, agent = start_runner(tmp_path)
    try:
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
        os.kill(agent, 0)
    summary = json.loads((out / "summary.json").read_text())
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
    assert not (out / "world" / "save.tmp.zip").exists()
    with start_world(save=out / "world" / "save.zip") as restored:
        restored.pause()
        assert restored.lua(f"{chest} ~= nil") is True


@pytest.mark.live
def test_summary_is_written_when_the_daemon_got_the_stop_signal_first(tmp_path: Path) -> None:
    """`systemctl stop` signals the daemon too, which starts saving and stops
    answering before the runner reads its final milestones."""
    out = tmp_path / "out"
    runner, _ = start_runner(tmp_path)
    try:
        for pid in world_processes(runner):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        time.sleep(0.5)
        runner.send_signal(signal.SIGTERM)
        assert runner.wait(timeout=120) == 1
    finally:
        if runner.poll() is None:
            runner.kill()

    summary = json.loads((out / "summary.json").read_text())
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
    assert summary["end_tick"] >= summary["start_tick"]
    assert (out / "world" / "save.zip").exists()


@pytest.mark.live
def test_stopped_when_the_agent_dies_of_the_signal_first(tmp_path: Path) -> None:
    """A closed terminal hangs up the agent too, and it can die before the
    runner sees its own SIGHUP."""
    out = tmp_path / "out"
    runner, agent = start_runner(tmp_path)
    try:
        os.kill(agent, signal.SIGHUP)
        time.sleep(0.2)
        runner.send_signal(signal.SIGHUP)
        assert runner.wait(timeout=120) == 1
    finally:
        if runner.poll() is None:
            runner.kill()

    summary = json.loads((out / "summary.json").read_text())
    assert summary["exit_code"] == -signal.SIGHUP
    assert summary["stopped"] is True
    assert summary["timed_out"] is False
