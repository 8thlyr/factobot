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
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from factobot.client import FactobotError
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

# Seconds the agent gets to exit after SIGTERM before it is killed.
AGENT_STOP_GRACE = 10.0
# Seconds to wait for the runner's own stop signal once the agent or the daemon
# has gone from one: systemd and a closed terminal signal every process of the
# run, in no set order.
STOP_SIGNAL_GRACE = 2.0
# How often the runner checks for its stop signal while it waits for one.
STOP_POLL_INTERVAL = 0.05


def _stop_within(stop: threading.Event | None, seconds: float) -> bool:
    """Whether `stop` is set now or within `seconds`.

    Polls `is_set()` rather than calling `stop.wait()`: the signal handler sets
    `stop` on this same thread, and `Event.wait` holds the event's lock, which
    `Event.set` in a handler that interrupts it would then block on forever.
    `is_set()` takes no lock.
    """
    if stop is None:
        return False
    deadline = time.monotonic() + seconds
    while not stop.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(STOP_POLL_INTERVAL, remaining))
    return True


def _set_on_signals(stop: threading.Event, signums: tuple[signal.Signals, ...]) -> None:
    """Set `stop` on the first of `signums`; later ones are swallowed.

    The handler runs on the main thread and `Event.set` takes the event's lock,
    so a second signal whose handler set `stop` again while the first still
    held that lock would block forever. The first call swaps in a no-op before
    it takes the lock, and the main thread only ever calls `is_set()`.
    """

    def on_signal(*_: object) -> None:
        for signum in signums:
            signal.signal(signum, lambda *_: None)
        stop.set()

    for signum in signums:
        signal.signal(signum, on_signal)


def run_playtest(
    task: str,
    out_dir: Path,
    *,
    model: str,
    seed: int,
    camera: bool,
    timeout: float,
    setup: str | None = None,
    listen: str | None = None,
    until: str | None = None,
    save: Path | None = None,
    stop: threading.Event | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # The agent works in an empty directory outside any project, so neither
    # it nor the tools it runs pick up repository files or configuration.
    workspace = Path(tempfile.mkdtemp(prefix="factobot-playtest-"))
    try:
        (workspace / "bin").mkdir()
        wrapper = workspace / "bin" / "fac"
        wrapper.write_text(WRAPPER.format(fac=shlex.quote(os.fspath(find_fac().absolute()))))
        wrapper.chmod(0o755)

        transcript = out_dir / "transcript.jsonl"
        # A reused --out may hold an earlier run's transcript. Remove it now, so a
        # stop during boot, which never opens a new one, can't report that run's
        # turns, cost and answer as this one's.
        transcript.unlink(missing_ok=True)
        started = time.monotonic()
        # Unset until the world first answers; a stop during boot can leave them so.
        start: dict[str, Any] | None = None
        milestones: dict[str, Any] | None = None
        reached: int | None = None
        exit_code: int | None = None
        stopped = False
        agent_calls: list[dict[str, Any]] = []
        try:
            with start_world(
                seed=None if save else seed,
                save=save,
                camera=camera,
                setup=setup,
                run_dir=out_dir / "world",
                listen=listen,
            ) as world:
                if listen is not None:
                    print(
                        f"watch with: fac watch {listen}:{world.game_port}",
                        file=sys.stderr,
                        flush=True,
                    )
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
                # A save carries its tick and pack counts into the run, so the summary
                # records where the agent started.
                start = world.milestones()
                if until is not None:
                    # Fails now on an unknown pack. A save keeps its milestone ticks, so one
                    # that already reached the milestone would stop the agent on the first
                    # poll and report a success this run never earned.
                    already = _milestone_tick(start, until)
                    if already is not None:
                        raise ValueError(
                            f"the world already reached {until} at tick {already}; "
                            "--until needs a milestone the run has yet to reach"
                        )
                # The latest milestones seen, which the summary falls back on when the
                # daemon is already saving for a stop signal of its own.
                milestones = start
                # A stop signal during world boot leaves nothing for the agent to do.
                stopped = _stop_within(stop, 0.0)
                with transcript.open("w") as out:
                    if not stopped:
                        agent = subprocess.Popen(
                            command, cwd=workspace, env=env, stdout=out, stderr=subprocess.STDOUT
                        )
                        # --timeout limits the agent's own run, so world boot and setup
                        # don't count.
                        deadline = time.monotonic() + timeout
                        # Stop the agent however the loop ends, including when a harness
                        # call raises, so a dead daemon never leaves Claude running
                        # unattended.
                        try:
                            while True:
                                try:
                                    exit_code = agent.wait(
                                        timeout=max(0.0, min(5.0, deadline - time.monotonic()))
                                    )
                                    # An agent killed by a signal the runner never sent: the
                                    # signal that stops the unit may be on its way here too.
                                    stopped = _stop_within(
                                        stop, STOP_SIGNAL_GRACE if exit_code < 0 else 0.0
                                    )
                                    break
                                except subprocess.TimeoutExpired:
                                    pass
                                stopped = _stop_within(stop, 0.0)
                                if stopped:
                                    break
                                try:
                                    milestones = world.milestones()
                                except (OSError, FactobotError):
                                    # The daemon got the stop signal first and is saving.
                                    stopped = _stop_within(stop, STOP_SIGNAL_GRACE)
                                    if not stopped:
                                        raise
                                    break
                                if until is not None:
                                    reached = _milestone_tick(milestones, until)
                                if reached is not None or time.monotonic() >= deadline:
                                    break
                        finally:
                            if agent.poll() is None:
                                agent.terminate()
                                try:
                                    agent.wait(timeout=AGENT_STOP_GRACE)
                                except subprocess.TimeoutExpired:
                                    agent.kill()
                                    agent.wait()
                try:
                    milestones = world.milestones()
                except (OSError, FactobotError):
                    # Stopped by a signal the daemon got too, so it is saving or gone:
                    # the last poll stands.
                    if not stopped:
                        raise
                agent_calls = [call for call in world.calls() if call["surface"] == "agent"]
        except (OSError, FactobotError, RuntimeError):
            # systemctl stop signals the daemon too, so a stop during world boot can
            # make start_world (RuntimeError: the daemon exited before it was ready)
            # or the first poll fail before the world ever answered. Later failures
            # are handled above.
            if start is not None or not _stop_within(stop, STOP_SIGNAL_GRACE):
                raise
            stopped = True
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    # A stop during world boot leaves no transcript: the agent never started.
    lines = transcript.read_text().splitlines() if transcript.exists() else []
    result = next(
        (
            event
            for event in map(_json_or_none, reversed(lines))
            if event and event.get("type") == "result"
        ),
        {},
    )
    summary = {
        "task": task.strip().splitlines()[0] if task.strip() else "",
        "model": model,
        # A save brings its own map; --seed generated nothing in that run.
        "seed": None if save else seed,
        "save": os.fspath(save.absolute()) if save else None,
        "exit_code": exit_code,
        "stopped": stopped,
        "timed_out": exit_code is None and reached is None and not stopped,
        "wall_seconds": round(time.monotonic() - started, 1),
        "turns": result.get("num_turns"),
        "cost_usd": result.get("total_cost_usd"),
        "fac_calls": len(agent_calls),
        "fac_errors": sum(1 for call in agent_calls if not call["response"]["ok"]),
        "methods": sorted({call["method"] for call in agent_calls if call["method"]}),
        "final_answer": result.get("result"),
        "until": until,
        "milestone_tick": (
            _milestone_tick(milestones, until) if until is not None and milestones else None
        ),
        # Null when a stop during world boot left the world unread.
        "start_tick": start["tick"] if start else None,
        "end_tick": milestones["tick"] if milestones else None,
        "packs_at_start": _pack_counts(start) if start else None,
        "packs": _pack_counts(milestones) if milestones else None,
        "out_dir": os.fspath(out_dir),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def _milestone_tick(milestones: dict[str, Any], pack: str) -> int | None:
    """The tick labs first researched with a machine-made `pack` (decision 43)."""
    for entry in milestones["packs"]:
        if entry["name"] == pack:
            return entry.get("first_automated_research")
    raise ValueError(f"no science pack named {pack!r}")


def _pack_counts(milestones: dict[str, Any]) -> list[dict[str, Any]]:
    """The science packs made by hand, made by machine or used by labs so far."""
    return [
        {key: pack.get(key) for key in ("name", "made_by_hand", "made_by_machine", "used_by_labs")}
        for pack in milestones["packs"]
        if pack["made_by_hand"] or pack["made_by_machine"] or pack["used_by_labs"]
    ]


def _json_or_none(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m factobot.playtest",
        description="Run Claude Code against a fresh world, or a copy of a save, with only "
        "the fac CLI.",
        epilog="Examples:\n"
        "  python -m factobot.playtest playtests/smoke.md --model sonnet\n"
        "  python -m factobot.playtest playtests/red-science.md --model opus \\\n"
        "      --until automation-science-pack --timeout 36000 --listen $(tailscale ip -4)\n"
        "  python -m factobot.playtest playtests/keep-going.md --model opus \\\n"
        "      --save target/playtests/red-science-20261102-230056/world/save.zip --timeout 36000",
        formatter_class=argparse.RawDescriptionHelpFormatter,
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
        "--timeout",
        type=float,
        default=1800,
        help="seconds the agent may run before it is stopped, not counting world boot",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="output directory [default: target/playtests/<task>-<timestamp>]",
    )
    parser.add_argument(
        "--listen",
        metavar="ADDRESS",
        help="game port address, so `fac watch ADDRESS:PORT` can join from another machine; "
        "the port is printed on stderr",
    )
    parser.add_argument(
        "--until",
        metavar="PACK",
        help="stop the agent once labs research with a machine-made PACK, "
        "e.g. automation-science-pack; success then means the harness saw it. Refused when "
        "the world (say a --save) has already reached it",
    )
    parser.add_argument(
        "--save",
        type=Path,
        help="start from a copy of this save instead of a new map from --seed, e.g. the "
        "world/save.zip a finished run leaves behind",
    )
    args = parser.parse_args(argv)

    # SIGTERM (systemctl stop, kill) and SIGHUP (a closed terminal) end the run
    # the way --timeout does: stop the agent, stop the world, which saves, and
    # write the summary. Dying on the signal would leave the agent running, and
    # systemd sends a second SIGTERM that must not cut that cleanup short.
    stop = threading.Event()
    _set_on_signals(stop, (signal.SIGTERM, signal.SIGHUP))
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
        listen=args.listen,
        until=args.until,
        save=args.save,
        stop=stop,
    )
    print(json.dumps(summary, indent=2))
    if args.until is not None:
        return 0 if summary["milestone_tick"] is not None else 1
    return 0 if summary["exit_code"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
