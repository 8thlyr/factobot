"""Which run `agentview` attaches to."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from factobot.agentview import main, newest_run


def test_newest_run_picks_a_run_still_booting(tmp_path: Path) -> None:
    # A finished run, then a new one whose world is booting: playtest.py makes
    # the run directory and world/ before the agent's transcript exists.
    old = tmp_path / "old-run"
    old.mkdir()
    (old / "transcript.jsonl").write_text("{}\n")
    os.utime(old, (1_000, 1_000))
    new = tmp_path / "new-run"
    (new / "world").mkdir(parents=True)
    os.utime(new, (2_000, 2_000))

    assert newest_run(tmp_path) == new


def test_newest_run_prefers_a_live_run_over_one_that_just_finished(tmp_path: Path) -> None:
    # Two overlapping runs: the older one finishes, and writing its
    # summary.json makes its directory the most recently modified.
    older = tmp_path / "older-run"
    (older / "world").mkdir(parents=True)
    (older / "transcript.jsonl").write_text("{}\n")
    live = tmp_path / "live-run"
    (live / "world").mkdir(parents=True)
    (live / "transcript.jsonl").write_text("{}\n")
    os.utime(live, (2_000, 2_000))
    (older / "summary.json").write_text("{}\n")
    os.utime(older, (3_000, 3_000))

    assert newest_run(tmp_path) == live


def test_a_directory_that_is_not_a_run_fails_instead_of_waiting(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()

    with pytest.raises(SystemExit, match="is not a playtest run directory"):
        main([str(tmp_path)])
