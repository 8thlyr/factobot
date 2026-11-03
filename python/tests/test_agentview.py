"""Which run `agentview` attaches to."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from factobot.agentview import main, newest_run


def make_run(root: Path, name: str, *, started: int, transcript: bool, summary: bool) -> Path:
    # What playtest.py leaves: `started` and world/ as the run begins, the
    # transcript once the agent starts, summary.json only on a normal finish.
    run = root / name
    (run / "world").mkdir(parents=True)
    (run / "started").touch()
    os.utime(run / "started", (started, started))
    if transcript:
        (run / "transcript.jsonl").write_text("{}\n")
    if summary:
        (run / "summary.json").write_text("{}\n")
    return run


def test_newest_run_picks_a_run_still_booting(tmp_path: Path) -> None:
    old = make_run(tmp_path, "old-run", started=1_000, transcript=True, summary=True)
    os.utime(old, (1_500, 1_500))
    new = make_run(tmp_path, "new-run", started=2_000, transcript=False, summary=False)
    os.utime(new, (2_000, 2_000))

    assert newest_run(tmp_path) == new


def test_newest_run_prefers_a_live_run_over_one_that_just_finished(tmp_path: Path) -> None:
    # Two overlapping runs: the older one finishes, and writing its
    # summary.json makes its directory the most recently modified.
    live = make_run(tmp_path, "live-run", started=2_000, transcript=True, summary=False)
    os.utime(live, (2_000, 2_000))
    older = make_run(tmp_path, "older-run", started=1_000, transcript=True, summary=True)
    os.utime(older, (3_000, 3_000))

    assert newest_run(tmp_path) == live


def test_newest_run_passes_over_an_old_run_that_never_finished(tmp_path: Path) -> None:
    # A run stopped with Ctrl-C (or whose world failed to boot) never writes
    # summary.json; a later run that finished normally is still the newest.
    aborted = make_run(tmp_path, "aborted-old", started=1_000, transcript=True, summary=False)
    os.utime(aborted, (1_000, 1_000))
    finished = make_run(tmp_path, "finished-new", started=4_000, transcript=True, summary=True)
    os.utime(finished, (5_000, 5_000))

    assert newest_run(tmp_path) == finished


def test_a_directory_that_is_not_a_run_fails_instead_of_waiting(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()

    with pytest.raises(SystemExit, match="is not a playtest run directory"):
        main([str(tmp_path)])
