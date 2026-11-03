"""Which run `agentview` attaches to by default."""

from __future__ import annotations

import os
from pathlib import Path

from factobot.agentview import newest_run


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
