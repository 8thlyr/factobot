"""The pre-committed attempt and the artifact manifest."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from factobot import record


def _skill(root: Path) -> Path:
    skill = root / "factorio-rocket"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# skill\n")
    return skill


def _attempt(tmp_path: Path, task: Path, skill: Path) -> tuple[Path, dict[str, object]]:
    path = tmp_path / "attempts" / "rocket-1.json"
    manifest = record.create_attempt(
        path,
        task=task,
        skills=[skill],
        agent="omp",
        model="claude-opus-5-5",
        seed=12345,
        allow_dirty=True,
    )
    return path, manifest


def test_an_attempt_names_the_seed_and_the_task(tmp_path: Path) -> None:
    task = tmp_path / "rocket.md"
    task.write_text("launch a rocket\n")
    skill = _skill(tmp_path)
    path, manifest = _attempt(tmp_path, task, skill)
    loaded = record.load_attempt(path)
    assert loaded["seed"] == 12345
    assert loaded["task_sha256"] == record.sha256_text("launch a rocket\n")
    assert loaded["skills"] == {"factorio-rocket": record.sha256_tree(skill)}
    assert loaded["agent"] == "omp"
    assert loaded["model"] == "claude-opus-5-5"
    assert manifest["base_dirty"] is not None


def test_a_manifest_verifies_and_a_changed_file_fails(tmp_path: Path) -> None:
    task = tmp_path / "rocket.md"
    task.write_text("launch a rocket\n")
    skill = _skill(tmp_path)
    path, manifest = _attempt(tmp_path, task, skill)
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy2(path, run / "attempt.json")
    summary = {
        "schema": 2,
        "seed": manifest["seed"],
        "task_sha256": manifest["task_sha256"],
        "skill_sha256": manifest["skills"],
        "agent": manifest["agent"],
        "model": manifest["model"],
        "save": None,
        "start_tick": 200,
        "map": {
            "settings_sha256": "s",
            "world_hash_start": {"hash": "a"},
            "world_hash_end": {"hash": "b"},
        },
        "clock": {
            "samples": 10,
            "speed_min": 1,
            "speed_max": 1,
            "speed_changes": 0,
            "paused_samples": 0,
        },
        "git": {"commit": "c", "dirty": False},
        "git_end": {"commit": "c", "dirty": False},
        "attempt": {"id": "rocket-1", "sha256": record.sha256_file(path)},
    }
    (run / "summary.json").write_text(json.dumps(summary) + "\n")
    record.write_manifest(run)
    assert record.verify_run(run) == []

    (run / "extra.txt").write_text("one\n")
    record.write_manifest(run)
    assert record.verify_run(run) == []
    (run / "extra.txt").write_text("two\n")
    assert "changed extra.txt" in record.verify_run(run)


def test_a_save_or_a_paused_clock_fails_verification(tmp_path: Path) -> None:
    task = tmp_path / "rocket.md"
    task.write_text("launch a rocket\n")
    skill = _skill(tmp_path)
    path, manifest = _attempt(tmp_path, task, skill)
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy2(path, run / "attempt.json")
    summary = {
        "schema": 2,
        "seed": manifest["seed"],
        "task_sha256": manifest["task_sha256"],
        "skill_sha256": manifest["skills"],
        "agent": manifest["agent"],
        "model": manifest["model"],
        "save": "/somewhere/save.zip",
        "start_tick": 200,
        "map": {
            "settings_sha256": "s",
            "world_hash_start": {"hash": "a"},
            "world_hash_end": {"hash": "b"},
        },
        "clock": {
            "samples": 10,
            "speed_min": 1,
            "speed_max": 2,
            "speed_changes": 1,
            "paused_samples": 3,
        },
        "git": {"commit": "c", "dirty": False},
        "git_end": {"commit": "c", "dirty": False},
        "attempt": {"id": "rocket-1", "sha256": record.sha256_file(path)},
    }
    (run / "summary.json").write_text(json.dumps(summary) + "\n")
    record.write_manifest(run)
    errors = record.verify_run(run)
    assert "an attempt must start from a fresh map, not a save" in errors
    assert "game speed changed during the run" in errors
    assert "the game was paused during the run" in errors
