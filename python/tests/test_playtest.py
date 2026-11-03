"""The playtest harness stops the agent and cleans up its sandbox home even when
a harness call fails mid-run."""

from __future__ import annotations

import os
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import factobot.playtest as playtest


def processes_named(name: str) -> list[int]:
    """Host pids whose argv[0] is `name`; the agent's own pids live in the sandbox's namespace."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv0 = (entry / "cmdline").read_bytes().split(b"\0", 1)[0]
        except OSError:
            continue
        if argv0 == name.encode():
            found.append(int(entry.name))
    return found


class BrokenWorld:
    """A world whose daemon dies once the agent is running."""

    game_port = 0

    def __init__(self, socket: Path, agent_name: str) -> None:
        self.agent_socket = socket
        self.agent_name = agent_name
        self.milestone_reads = 0

    def milestones(self) -> dict[str, Any]:
        self.milestone_reads += 1
        if self.milestone_reads > 1:
            # Fail only once the agent is really running in the sandbox.
            give_up = time.monotonic() + 10
            while not processes_named(self.agent_name):
                assert time.monotonic() < give_up, "the agent never started"
                time.sleep(0.05)
            raise ConnectionError("daemon is gone")
        return {"tick": 0, "packs": [{"name": "automation-science-pack"}]}

    def calls(self) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize("ignores_sigterm", [False, True], ids=["terminated", "killed"])
def test_agent_is_stopped_and_home_removed_when_harness_call_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ignores_sigterm: bool
) -> None:
    agent_name = f"factobot-test-agent-{uuid.uuid4().hex}"
    agent = tmp_path / "agent"
    trap = "trap '' TERM\n" if ignores_sigterm else ""
    agent.write_text(f"#!/bin/bash\n{trap}exec -a {agent_name} sleep 600\n")
    agent.chmod(0o755)

    homes = tmp_path / "tmp"
    homes.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", os.fspath(homes))
    fac = tmp_path / "fac"
    fac.touch()
    monkeypatch.setattr(playtest, "find_fac", lambda: fac)
    monkeypatch.setattr(playtest, "AGENT_STOP_GRACE", 0.5)
    socket_dir = tmp_path / "socket"
    socket_dir.mkdir()

    @contextmanager
    def start_world(**_: Any) -> Iterator[BrokenWorld]:
        yield BrokenWorld(socket_dir / "fac.sock", agent_name)

    monkeypatch.setattr(playtest, "start_world", start_world)

    with pytest.raises(ConnectionError, match="daemon is gone"):
        playtest.run_playtest(
            "task",
            tmp_path / "out",
            command=[os.fspath(agent), "{prompt}"],
            seed=1,
            camera=False,
            timeout=0.2,
            until="automation-science-pack",
        )

    assert processes_named(agent_name) == []
    assert list(homes.iterdir()) == []
