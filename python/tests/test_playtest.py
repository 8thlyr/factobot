"""The playtest harness stops Claude Code and cleans up its workspace even when
a harness call fails mid-run."""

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
