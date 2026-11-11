"""A playtest summary names the schema, the checkout, the versions and the settings."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import factobot.playtest as playtest
from factobot.client import PROTOCOL_VERSION


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _sha256_tree(root: Path) -> str:
    """The skill digest from docs/run-record.md, computed here rather than by the runner."""
    digest = hashlib.sha256()
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    for rel in files:
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update((root / rel).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


class VersionWorld:
    """A stand-in world that reports mods and speed, and the research table otherwise."""

    game_port = 0

    def __init__(self, socket: Path, run_dir: Path) -> None:
        self.agent_socket = socket
        self.run_dir = run_dir

    def milestones(self) -> dict[str, Any]:
        return {"tick": 0, "packs": []}

    def lua(self, code: str) -> Any:
        if "active_mods" in code:
            return {"mods": {"base": "2.1.24", "factobot": "0.5.0"}, "speed": 1}
        if "server_save" in code:
            return 0
        return {"tick": 0, "names": {}}

    def calls(self) -> list[dict[str, Any]]:
        return []


def _patch_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    @contextmanager
    def start_world(**kwargs: Any) -> Iterator[VersionWorld]:
        yield VersionWorld(tmp_path / "agent.sock", Path(kwargs["run_dir"]))

    monkeypatch.setattr(playtest, "start_world", start_world)
    monkeypatch.setattr(playtest, "find_agent_fac", lambda: tmp_path / "fac")


def test_summary_records_the_commit_task_and_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "checkout"
    repo.mkdir()
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)
    monkeypatch.chdir(repo)
    _git("init", "-q")
    _git("config", "user.email", "factobot@example.com")
    _git("config", "user.name", "factobot")
    (repo / "README").write_text("checkout\n")
    _git("add", "README")
    _git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "init")
    commit = _git("rev-parse", "HEAD")

    agent = tmp_path / "agent"
    agent.write_text("#!/bin/sh\nexit 0\n")
    agent.chmod(0o755)
    (tmp_path / "fac").touch()
    _patch_world(tmp_path, monkeypatch)

    task = "Build a known factory.\nThen stop.\n"
    setup = "game.print('ready')\n"

    def run(text: str, out: Path, *, setup_text: str | None) -> dict[str, Any]:
        return playtest.run_playtest(
            text,
            out,
            command=[os.fspath(agent), "{prompt}"],
            seed=4,
            camera=True,
            timeout=42.5,
            setup=setup_text,
            listen="203.0.113.5",
            max_resumes=7,
            autosave_minutes=3.5,
        )

    summary = run(task, tmp_path / "out", setup_text=setup)

    assert summary["schema"] == 1
    assert summary["git"] == {"commit": commit, "dirty": False}
    assert summary["task_sha256"] == _sha256_text(task)
    assert summary["setup_sha256"] == _sha256_text(setup)
    assert summary["config"] == {
        "timeout": 42.5,
        "max_resumes": 7,
        "autosave_minutes": 3.5,
        "camera": True,
        "listen": "203.0.113.5",
    }
    assert summary["versions"] == {
        "factobot": importlib.metadata.version("factobot"),
        "game": "2.1.24",
        "mod": "0.5.0",
        "protocol": PROTOCOL_VERSION,
    }
    assert summary["game_speed"] == 1
    assert summary["skill_sha256"] == {}
    started = datetime.strptime(summary["started_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    ended = datetime.strptime(summary["ended_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    assert ended >= started
    assert json.loads((tmp_path / "out" / "summary.json").read_text()) == summary
    assert list((tmp_path / "out").glob(".summary.*.tmp")) == []

    other_task = "Build a different factory.\n"
    other = run(other_task, tmp_path / "out-2", setup_text=None)
    assert other["task_sha256"] == _sha256_text(other_task)
    assert other["task_sha256"] != summary["task_sha256"]
    assert other["setup_sha256"] is None


def test_summary_records_each_skill_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host_home = tmp_path / "host-home"
    (host_home / ".claude").mkdir(parents=True)
    (host_home / ".claude" / ".credentials.json").write_text(
        json.dumps({"claudeAiOauth": {"accessToken": "a", "refreshToken": "r", "expiresAt": 1}})
    )
    monkeypatch.setenv("HOME", os.fspath(host_home))
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text("#!/bin/sh\nexit 0\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{claude.parent}:{os.environ['PATH']}")
    (tmp_path / "fac").touch()
    _patch_world(tmp_path, monkeypatch)

    skill = tmp_path / "skills" / "zebra"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text("alpha\n")
    (skill / "references" / "note.txt").write_text("beta\n")
    (skill / "link.md").symlink_to("SKILL.md")

    summary = playtest.run_playtest(
        "task\n",
        tmp_path / "out",
        agent="claude",
        model="opus",
        skills=[skill],
        seed=1,
        camera=False,
        timeout=30,
    )

    assert summary["skills"] == ["zebra"]
    assert summary["skill_sha256"] == {"zebra": _sha256_tree(skill)}
