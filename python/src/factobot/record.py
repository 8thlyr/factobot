"""Pre-committed attempts and artifact manifests for a record run.

An attempt names the seed, task, skills, agent, model and base commit before
the world is created, so a run cannot pick any of them after seeing the map.
The runner copies the attempt into the run directory and refuses one that
does not match its arguments. `verify` re-hashes every published artifact and
re-checks that binding, so a later edit is visible.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = 1
MANIFEST = "MANIFEST.sha256"
SEED_MAX = 2**32 - 1


def utc_now() -> str:
    """Current time in UTC, as `YYYY-MM-DDTHH:MM:SS.ffffffZ`."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(root: Path) -> str:
    """SHA-256 of the files under `root`, in sorted relative-path order.

    Each file updates the digest with its `/`-separated path, a NUL, its bytes
    and a NUL. A file symbolic link counts as the file it points at. A directory
    symbolic link is not walked.
    """
    digest = hashlib.sha256()
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    for rel in files:
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update((root / rel).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def git_state() -> dict[str, Any] | None:
    """Commit and dirty flag of the checkout that contains the working directory.

    None outside a checkout, and when git cannot name HEAD. `dirty` is true when
    `git status --porcelain` prints anything (staged, unstaged or untracked).
    """
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            env=_git_env(),
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
            env=_git_env(),
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    sha = (commit.stdout or "").strip()
    if not sha:
        return None
    return {"commit": sha, "dirty": bool((status.stdout or "").strip())}


def is_ancestor(base: str, head: str) -> bool:
    """Whether `base` is an ancestor of `head` in the checkout's history."""
    try:
        proc = subprocess.run(
            ["git", "merge-base", "--is-ancestor", base, head],
            check=False,
            capture_output=True,
            text=True,
            env=_git_env(),
        )
    except OSError:
        return False
    return proc.returncode == 0


def create_attempt(
    path: Path,
    *,
    task: Path,
    skills: Sequence[Path] = (),
    agent: str,
    model: str,
    seed: int | None = None,
    max_resumes: int = 100,
    camera: bool = True,
    timelapse: float | None = 30.0,
    allow_dirty: bool = False,
) -> dict[str, Any]:
    """Write an attempt manifest; the caller commits it before the run."""
    if path.exists():
        raise SystemExit(f"{path} already exists")
    state = git_state()
    if state is None:
        raise SystemExit("an attempt needs a git checkout; no HEAD here")
    if state["dirty"] and not allow_dirty:
        raise SystemExit("commit or stash the checkout before creating an attempt")
    seed = secrets.randbelow(SEED_MAX) + 1 if seed is None else seed
    if not 1 <= seed <= SEED_MAX:
        raise SystemExit(f"seed must be between 1 and {SEED_MAX}")
    if not task.is_file():
        raise SystemExit(f"no task file at {task}")
    for skill in skills:
        if not (skill / "SKILL.md").is_file():
            raise SystemExit(f"no SKILL.md in {skill}")
    manifest = {
        "schema": SCHEMA,
        "id": path.stem,
        "created_at": utc_now(),
        "seed": seed,
        "task": os.fspath(task),
        "task_sha256": sha256_text(task.read_text()),
        "skills": {skill.name: sha256_tree(skill) for skill in skills},
        "agent": agent,
        "model": model,
        "base_commit": state["commit"],
        "base_dirty": state["dirty"],
        "map": {"peaceful_mode": True, "enemy_base": {"frequency": 0, "size": 0}},
        "rules": {
            "save": False,
            "notes": False,
            "max_resumes": max_resumes,
            "camera": camera,
            "timelapse": timelapse,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def load_attempt(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as err:
        raise SystemExit(f"cannot read attempt {path}: {err}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"attempt {path} is not a JSON object")
    if data.get("schema") != SCHEMA:
        raise SystemExit(f"attempt {path} has schema {data.get('schema')!r}, want {SCHEMA}")
    seed = data.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 1 <= seed <= SEED_MAX:
        raise SystemExit(f"attempt {path} has no valid seed")
    for key in ("id", "task_sha256", "agent", "model", "base_commit"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise SystemExit(f"attempt {path} has no {key}")
    skills = data.get("skills")
    if not isinstance(skills, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in skills.items()
    ):
        raise SystemExit(f"attempt {path} has no skills map")
    return data


def write_manifest(out_dir: Path) -> Path:
    """Write `MANIFEST.sha256` for every file in the run directory."""
    manifest = out_dir / MANIFEST
    lines = []
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file() or path == manifest or path.name.startswith(".summary."):
            continue
        lines.append(f"{sha256_file(path)}  {path.relative_to(out_dir).as_posix()}")
    manifest.write_text("\n".join(lines) + "\n")
    return manifest


def verify_run(run_dir: Path) -> list[str]:
    """Return what does not check out; an empty list is a pass."""
    errors: list[str] = []
    manifest = run_dir / MANIFEST
    if not manifest.is_file():
        return [f"no {MANIFEST} in {run_dir}"]
    for line in manifest.read_text().splitlines():
        if not line.strip():
            continue
        digest, _, rel = line.partition("  ")
        path = run_dir / rel
        if not path.is_file():
            errors.append(f"missing {rel}")
        elif sha256_file(path) != digest:
            errors.append(f"changed {rel}")
    summary_path = run_dir / "summary.json"
    if not summary_path.is_file():
        return [*errors, "no summary.json"]
    try:
        summary = json.loads(summary_path.read_text())
    except json.JSONDecodeError as err:
        return [*errors, f"summary.json is not JSON: {err}"]
    attempt = summary.get("attempt")
    if not isinstance(attempt, dict):
        return [*errors, "summary.json has no attempt"]
    attempt_path = run_dir / "attempt.json"
    if not attempt_path.is_file():
        return [*errors, "no attempt.json"]
    if sha256_file(attempt_path) != attempt.get("sha256"):
        errors.append("attempt.json does not match the summary's sha256")
    try:
        manifest_attempt = load_attempt(attempt_path)
    except SystemExit as err:
        return [*errors, str(err)]
    if manifest_attempt["seed"] != summary.get("seed"):
        errors.append("summary seed does not match the attempt")
    if manifest_attempt["task_sha256"] != summary.get("task_sha256"):
        errors.append("summary task does not match the attempt")
    if manifest_attempt["skills"] != summary.get("skill_sha256"):
        errors.append("summary skills do not match the attempt")
    if manifest_attempt["agent"] != summary.get("agent"):
        errors.append("summary agent does not match the attempt")
    if manifest_attempt["model"] != summary.get("model"):
        errors.append("summary model does not match the attempt")
    if summary.get("save") is not None:
        errors.append("an attempt must start from a fresh map, not a save")
    start_tick = summary.get("start_tick")
    if not isinstance(start_tick, int) or start_tick > 1000:
        errors.append(f"start_tick {start_tick!r} is not a fresh map")
    map_facts = summary.get("map")
    if not isinstance(map_facts, dict):
        errors.append("summary has no map facts")
    else:
        if not map_facts.get("settings_sha256"):
            errors.append("no map settings hash")
        if not map_facts.get("world_hash_start"):
            errors.append("no world_hash_start")
        if not map_facts.get("world_hash_end"):
            errors.append("no world_hash_end")
    clock = summary.get("clock")
    if not isinstance(clock, dict):
        errors.append("summary has no clock samples")
    else:
        if not clock.get("samples"):
            errors.append("no clock samples")
        if clock.get("speed_changes"):
            errors.append("game speed changed during the run")
        if clock.get("paused_samples"):
            errors.append("the game was paused during the run")
        if clock.get("speed_min") not in (None, 1, 1.0) or clock.get("speed_max") not in (
            None,
            1,
            1.0,
        ):
            errors.append("game speed was not 1")
    if summary.get("git") is None:
        errors.append("summary has no git state at the start")
    if summary.get("git_end") is None:
        errors.append("summary has no git state at the end")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m factobot.record",
        description="Create a pre-committed attempt or verify a finished run.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="write an attempt manifest to commit before the run")
    new.add_argument("path", type=Path, help="manifest to write, e.g. attempts/rocket-1.json")
    new.add_argument("--task", type=Path, required=True)
    new.add_argument("--skill", action="append", default=[], type=Path)
    new.add_argument("--agent", choices=["claude", "omp"], default="omp")
    new.add_argument("--model", default="claude-opus-5-5")
    new.add_argument("--seed", type=int, help="use this seed instead of a random one")
    new.add_argument("--max-resumes", type=int, default=100)
    new.add_argument("--no-camera", action="store_true")
    new.add_argument("--timelapse", type=float, default=30.0)
    new.add_argument("--allow-dirty", action="store_true")
    verify = sub.add_parser("verify", help="re-hash a run and check its attempt")
    verify.add_argument("run_dir", type=Path)
    args = parser.parse_args(argv)
    if args.command == "new":
        manifest = create_attempt(
            args.path,
            task=args.task,
            skills=args.skill,
            agent=args.agent,
            model=args.model,
            seed=args.seed,
            max_resumes=args.max_resumes,
            camera=not args.no_camera,
            timelapse=args.timelapse,
            allow_dirty=args.allow_dirty,
        )
        print(json.dumps(manifest, indent=2))
        return 0
    errors = verify_run(args.run_dir)
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
