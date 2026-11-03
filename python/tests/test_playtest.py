"""The playtest harness stops Claude Code and cleans up its workspace even when
a harness call fails mid-run, and never starts it on a milestone already reached."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import factobot.playtest as playtest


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
