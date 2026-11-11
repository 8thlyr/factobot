"""Refuse a run directory that already holds a world, still run one that holds
only an old transcript, and pick two different default directories in the same
second."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import factobot.playtest as playtest


def _files(root: Path) -> dict[str, bytes]:
    return {
        os.fspath(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


class _FreshWorld:
    """A new map that answers the polls a run makes before the agent exits."""

    game_port = 0

    def __init__(self, socket: Path) -> None:
        self.agent_socket = socket

    def milestones(self) -> dict[str, Any]:
        return {"tick": 0, "packs": []}

    def lua(self, _code: str) -> Any:
        return {"tick": 0, "names": {}}

    def calls(self) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize("name", ["save.zip", "calls.jsonl"])
def test_a_run_directory_that_holds_a_world_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    out = tmp_path / "out"
    world = out / "world"
    world.mkdir(parents=True)
    (world / name).write_bytes(b"earlier")
    (out / "transcript.jsonl").write_text("old transcript\n")
    before = _files(out)

    def start_world(**_: Any) -> None:
        raise AssertionError("start_world entered")

    def mkdtemp(*_args: Any, **_kwargs: Any) -> str:
        raise AssertionError("agent home created")

    monkeypatch.setattr(playtest, "start_world", start_world)
    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)

    save = world / "save.zip"
    with pytest.raises(SystemExit) as raised:
        playtest.run_playtest(
            "task",
            out,
            command=["/bin/true", "{prompt}"],
            seed=1,
            camera=False,
            timeout=5,
        )

    assert str(raised.value) == (
        f"{out} holds an earlier run's world. Continue it with --save {save} --out <new directory>"
    )
    assert _files(out) == before


def test_a_directory_with_only_a_transcript_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = tmp_path / "agent"
    agent.write_text("#!/bin/sh\nexit 0\n")
    agent.chmod(0o755)
    (tmp_path / "fac").touch()
    monkeypatch.setattr(playtest, "find_agent_fac", lambda: tmp_path / "fac")
    entered = False

    @contextmanager
    def start_world(**_: Any) -> Iterator[_FreshWorld]:
        nonlocal entered
        entered = True
        yield _FreshWorld(tmp_path / "agent.sock")

    monkeypatch.setattr(playtest, "start_world", start_world)
    out = tmp_path / "out"
    out.mkdir()
    (out / "transcript.jsonl").write_text(
        json.dumps({"type": "result", "num_turns": 42, "total_cost_usd": 1.5, "result": "old"})
        + "\n"
    )

    summary = playtest.run_playtest(
        "task",
        out,
        command=[os.fspath(agent), "{prompt}"],
        seed=1,
        camera=False,
        timeout=30,
    )

    assert entered
    assert summary["exit_code"] == 0
    assert json.loads((out / "summary.json").read_text()) == summary
    assert "old" not in (out / "transcript.jsonl").read_text()


def test_default_run_directories_in_the_same_second_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = tmp_path / "smoke.md"
    task.write_text("mine iron\n")
    outs: list[Path] = []

    def run_playtest(_task: str, out: Path, **_kwargs: Any) -> dict[str, Any]:
        outs.append(out)
        return {"exit_code": 0}

    monkeypatch.setattr(playtest, "run_playtest", run_playtest)
    monkeypatch.setattr(playtest, "_set_on_signals", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(time, "strftime", lambda *_args, **_kwargs: "20261111-031100")

    argv = [os.fspath(task), "--", "true"]
    assert playtest.main(argv) == 0
    assert playtest.main(argv) == 0

    assert outs[0] != outs[1]
    for out in outs:
        assert out.parent == Path("target/playtests").absolute()
        assert out.name.startswith("smoke-20261111-031100-")
        assert out.name.removeprefix("smoke-20261111-031100-")
