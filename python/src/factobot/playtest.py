"""Playtest the `fac` CLI with a real coding agent before it is benchmarked.

    python -m factobot.playtest playtests/smoke.md --model sonnet

Boots a fresh world, then runs Claude Code headless in an empty workspace
where the only thing it can do is run `fac` commands against the agent
socket. Everything lands in one directory for review: the agent's transcript,
the daemon's call log and a summary.

This is a development tool, not the benchmark sandbox. Claude Code's
permission rules limit the agent to `fac ...` commands, and the `fac` on its
PATH refuses the harness-only subcommands; the benchmark itself will run
agents in a real sandbox.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from factobot.harness import find_fac, start_world

PREAMBLE = """\
You are playing Factorio through the `fac` command-line tool. The game is
running in real time. Run `fac --help` to see the commands; every command
prints one JSON object. Only `fac` commands are available to you.

Your task:

"""

# Harness-only parts of `fac` that a playtest agent must not reach.
WRAPPER = """\
#!/bin/sh
for arg in "$@"; do
  case "$arg" in
    dev|daemon|watch|--dev-socket|--dev-socket=*)
      echo '{{"ok":false,"error":{{"code":"forbidden","message":"not available to agents"}}}}'
      exit 1
      ;;
  esac
done
exec {fac} "$@"
"""

CLAUDE_FLAGS = [
    "--output-format",
    "stream-json",
    "--verbose",
    "--tools",
    "Bash",
    "--allowedTools",
    "Bash(fac:*)",
    "--permission-mode",
    "dontAsk",
    # No user settings, CLAUDE.md, skills or MCP servers from the host.
    "--setting-sources",
    "local",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
]


def run_playtest(
    task: str,
    out_dir: Path,
    *,
    model: str,
    seed: int,
    camera: bool,
    timeout: float,
    setup: str | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # agentview orders runs by this file's mtime: when the run started.
    (out_dir / "started").touch()
    # The agent works in an empty directory outside any project, so neither
    # it nor the tools it runs pick up repository files or configuration.
    workspace = Path(tempfile.mkdtemp(prefix="factobot-playtest-"))
    (workspace / "bin").mkdir()
    wrapper = workspace / "bin" / "fac"
    wrapper.write_text(WRAPPER.format(fac=shlex.quote(os.fspath(find_fac().absolute()))))
    wrapper.chmod(0o755)

    transcript = out_dir / "transcript.jsonl"
    started = time.monotonic()
    with start_world(seed=seed, camera=camera, setup=setup, run_dir=out_dir / "world") as world:
        env = {
            "PATH": f"{workspace / 'bin'}:/usr/local/bin:/usr/bin:/bin",
            "HOME": os.environ["HOME"],
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "FACTOBOT_SOCKET": os.fspath(world.agent_socket),
        }
        claude = shutil.which("claude")
        if claude is None:
            raise FileNotFoundError("claude (Claude Code) is not on PATH")
        command = [claude, "-p", PREAMBLE + task, "--model", model, *CLAUDE_FLAGS]
        with transcript.open("w") as out:
            try:
                completed = subprocess.run(
                    command,
                    cwd=workspace,
                    env=env,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                )
                exit_code: int | None = completed.returncode
            except subprocess.TimeoutExpired:
                exit_code = None
        agent_calls = [call for call in world.calls() if call["surface"] == "agent"]
    shutil.rmtree(workspace, ignore_errors=True)

    result = next(
        (
            event
            for event in map(_json_or_none, reversed(transcript.read_text().splitlines()))
            if event and event.get("type") == "result"
        ),
        {},
    )
    summary = {
        "task": task.strip().splitlines()[0] if task.strip() else "",
        "model": model,
        "seed": seed,
        "exit_code": exit_code,
        "timed_out": exit_code is None,
        "wall_seconds": round(time.monotonic() - started, 1),
        "turns": result.get("num_turns"),
        "cost_usd": result.get("total_cost_usd"),
        "fac_calls": len(agent_calls),
        "fac_errors": sum(1 for call in agent_calls if not call["response"]["ok"]),
        "methods": sorted({call["method"] for call in agent_calls if call["method"]}),
        "final_answer": result.get("result"),
        "out_dir": os.fspath(out_dir),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def _json_or_none(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m factobot.playtest",
        description="Run Claude Code against a fresh world with only the fac CLI.",
        epilog="Example: python -m factobot.playtest playtests/smoke.md --model sonnet",
    )
    parser.add_argument(
        "task",
        type=Path,
        help="Markdown file with the task for the agent; a .lua file of the same name "
        "next to it, if any, sets up the world first",
    )
    parser.add_argument("--model", default="sonnet", help="Claude Code model alias or name")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--camera", action="store_true", help="also start a camera client")
    parser.add_argument(
        "--timeout", type=float, default=1800, help="seconds before the agent is stopped"
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="output directory [default: target/playtests/<task>-<timestamp>]",
    )
    args = parser.parse_args(argv)

    out = (
        args.out or Path("target/playtests") / f"{args.task.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    )
    setup_file = args.task.with_suffix(".lua")
    summary = run_playtest(
        args.task.read_text(),
        out.absolute(),
        model=args.model,
        seed=args.seed,
        camera=args.camera,
        timeout=args.timeout,
        setup=setup_file.read_text() if setup_file.exists() else None,
    )
    print(json.dumps(summary, indent=2))
    return 0 if summary["exit_code"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
