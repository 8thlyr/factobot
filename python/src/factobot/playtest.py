"""Playtest the `fac` CLI with a real agent harness before it is benchmarked.

    python -m factobot.playtest playtests/smoke.md --model sonnet
    python -m factobot.playtest playtests/smoke.md --agent omp --model sonnet
    python -m factobot.playtest playtests/smoke.md -- my-agent --print {prompt}

Boots a fresh world (or a copy of a save), then runs an agent harness
headless against it: Claude Code, omp, or any command line given after `--`.
Every harness runs in the same bubblewrap sandbox (`factobot.sandbox`), which
shows it the `fac` CLI, the agent socket and a throwaway home with only what
the harness needs to log in. Everything lands in one directory for review:
the harness's stdout, the daemon's call log and a summary.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factobot import sandbox
from factobot.harness import find_fac, start_world

PREAMBLE = """\
You are playing Factorio through the `fac` command-line tool. The game is
running in real time. Run `fac --help` to see the commands; every command
prints one JSON object. The game is reachable only through `fac`.

Your task:

"""

DEFAULT_MODEL = "sonnet"

CLAUDE_FLAGS = [
    "--output-format",
    "stream-json",
    "--verbose",
    "--tools",
    "Bash",
    # The sandbox, not Claude Code's permission rules, limits what the agent
    # reaches, so it gets the same shell as every other harness.
    "--permission-mode",
    "bypassPermissions",
    # No user settings, CLAUDE.md, skills or MCP servers from the host.
    "--setting-sources",
    "local",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
]

OMP_FLAGS = [
    "--mode",
    "json",
    "--tools",
    "bash",
    # No skills, rules, AGENTS.md, extensions or language servers; nothing saved.
    "--no-skills",
    "--no-rules",
    "--no-context-files",
    "--no-extensions",
    "--no-lsp",
    "--no-session",
    "--no-title",
    "--approval-mode",
    "yolo",
]

# Seconds the agent gets to exit after SIGTERM before it is killed.
AGENT_STOP_GRACE = 10.0


@dataclass
class Harness:
    """How to start one agent harness inside the sandbox."""

    name: str
    command: list[str]
    binaries: dict[str, Path]
    env: dict[str, str] = field(default_factory=dict)
    expose: list[Path] = field(default_factory=list)
    # Runs after the agent stops, before its home is deleted.
    finish: Callable[[], None] = lambda: None


def claude_harness(prompt: str, model: str, home: Path) -> Harness:
    """Claude Code, logged in with a copy of the host's Claude.ai OAuth login and nothing else."""
    host_file = Path.home() / ".claude" / ".credentials.json"
    login = json.loads(host_file.read_text()).get("claudeAiOauth") if host_file.exists() else None
    if not login:
        raise SystemExit(f"Claude Code has no login in {host_file}; run `claude` and log in")
    _write_private(home / ".claude" / ".credentials.json", {"claudeAiOauth": login})
    return Harness(
        name="claude",
        command=[f"{sandbox.AGENT_BIN}/claude", "-p", prompt, "--model", model, *CLAUDE_FLAGS],
        binaries={"claude": sandbox.resolve_binary("claude")},
        env={"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
        finish=lambda: _return_refreshed_login(host_file, login, home),
    )


def omp_harness(prompt: str, model: str, home: Path) -> Harness:
    """omp, logged in through the host's auth broker: its URL and bearer token only."""
    url = os.environ.get("OMP_AUTH_BROKER_URL")
    token = Path.home() / ".omp" / "auth-broker.token"
    if not url or not token.exists():
        raise SystemExit(
            "omp runs through an auth broker here: set OMP_AUTH_BROKER_URL and keep its "
            f"token in {token}"
        )
    (home / ".omp").mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(token, home / ".omp" / "auth-broker.token")
    (home / ".omp" / "auth-broker.token").chmod(0o600)
    return Harness(
        name="omp",
        command=[f"{sandbox.AGENT_BIN}/omp", "-p", "--model", model, *OMP_FLAGS, prompt],
        binaries={"omp": sandbox.resolve_binary("omp")},
        env={"OMP_AUTH_BROKER_URL": url},
    )


def custom_harness(
    argv: list[str], prompt: str, *, env_names: list[str], expose: list[Path]
) -> Harness:
    """Any other harness: `{prompt}` in an argument becomes the prompt text."""
    if not any("{prompt}" in arg for arg in argv):
        raise SystemExit("the agent command needs {prompt} in one of its arguments")
    binary = Path(argv[0]).resolve() if "/" in argv[0] else sandbox.resolve_binary(argv[0])
    name = Path(argv[0]).name
    binaries: dict[str, Path] = {}
    if binary.is_relative_to("/usr"):
        executable = os.fspath(binary)
    else:
        binaries[name] = binary
        executable = f"{sandbox.AGENT_BIN}/{name}"
    missing = [env for env in env_names if env not in os.environ]
    if missing:
        raise SystemExit(f"--env names a variable that is not set: {', '.join(missing)}")
    return Harness(
        name=name,
        command=[executable, *(arg.replace("{prompt}", prompt) for arg in argv[1:])],
        binaries=binaries,
        env={env: os.environ[env] for env in env_names},
        expose=expose,
    )


def run_playtest(
    task: str,
    out_dir: Path,
    *,
    agent: str = "claude",
    model: str | None = None,
    command: list[str] | None = None,
    env_names: Sequence[str] = (),
    expose: Sequence[Path] = (),
    seed: int,
    camera: bool,
    timeout: float,
    setup: str | None = None,
    listen: str | None = None,
    until: str | None = None,
    save: Path | None = None,
) -> dict[str, Any]:
    """Run one agent against a world. `command`, if given, replaces the `agent` preset."""
    if not Path(sandbox.BWRAP).exists():
        raise SystemExit(f"playtests run agents in bubblewrap; install it ({sandbox.BWRAP})")
    out_dir.mkdir(parents=True, exist_ok=True)
    # agentview orders runs by this file's mtime: when the run started.
    (out_dir / "started").touch()
    # The agent's home and its `fac` wrapper live outside the run directory,
    # which the agent must not see, and are deleted afterwards because the
    # home holds a copy of the harness's login.
    state = Path(tempfile.mkdtemp(prefix="factobot-agent-"))
    home = state / "home"
    (home / "work").mkdir(parents=True)
    home.chmod(0o700)
    sandbox.write_wrapper(state / "bin")
    prompt = PREAMBLE + task
    try:
        if command:
            harness = custom_harness(
                command, prompt, env_names=list(env_names), expose=list(expose)
            )
        elif agent == "claude":
            harness = claude_harness(prompt, model or DEFAULT_MODEL, home)
        elif agent == "omp":
            harness = omp_harness(prompt, model or DEFAULT_MODEL, home)
        else:
            raise SystemExit(f"no agent preset named {agent!r}; give a command after -- instead")
        summary = _run(
            harness,
            task,
            out_dir,
            state=state,
            model=model if command else model or DEFAULT_MODEL,
            seed=seed,
            camera=camera,
            timeout=timeout,
            setup=setup,
            listen=listen,
            until=until,
            save=save,
        )
    finally:
        shutil.rmtree(state, ignore_errors=True)
    return summary


def _run(
    harness: Harness,
    task: str,
    out_dir: Path,
    *,
    state: Path,
    model: str | None,
    seed: int,
    camera: bool,
    timeout: float,
    setup: str | None,
    listen: str | None,
    until: str | None,
    save: Path | None,
) -> dict[str, Any]:
    transcript = out_dir / "transcript.jsonl"
    started = time.monotonic()
    with start_world(
        seed=None if save else seed,
        save=save,
        camera=camera,
        setup=setup,
        run_dir=out_dir / "world",
        listen=listen,
    ) as world:
        if listen is not None:
            print(f"watch with: fac watch {listen}:{world.game_port}", file=sys.stderr, flush=True)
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
        reached: int | None = None
        with (
            transcript.open("w") as out,
            sandbox.start(
                harness.command,
                env={**sandbox.base_env(), **harness.env},
                stdout=out,
                home=state / "home",
                socket_dir=world.agent_socket.parent,
                fac=find_fac().absolute(),
                wrapper_dir=state / "bin",
                binaries=harness.binaries,
                expose=harness.expose,
            ) as agent,
        ):
            # --timeout limits the agent's own run, so world boot and setup don't count.
            deadline = time.monotonic() + timeout
            # Stop the agent however the loop ends, including when a harness call raises,
            # so a dead daemon never leaves an agent running unattended. bwrap's
            # --die-with-parent and its own PID namespace take the agent's
            # children down with it.
            try:
                exit_code: int | None = None
                while True:
                    try:
                        exit_code = agent.wait(
                            timeout=max(0.0, min(5.0, deadline - time.monotonic()))
                        )
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if until is not None:
                        reached = _milestone_tick(world.milestones(), until)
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
                harness.finish()
        milestones = world.milestones()
        agent_calls = [call for call in world.calls() if call["surface"] == "agent"]

    events = [event for event in map(_json_or_none, transcript.read_text().splitlines()) if event]
    turns, cost, final_answer = _harness_report(harness.name, events)
    summary = {
        "task": task.strip().splitlines()[0] if task.strip() else "",
        "agent": harness.name,
        "model": model,
        # A save brings its own map; --seed generated nothing in that run.
        "seed": None if save else seed,
        "save": os.fspath(save.absolute()) if save else None,
        "exit_code": exit_code,
        "timed_out": exit_code is None and reached is None,
        "wall_seconds": round(time.monotonic() - started, 1),
        "turns": turns,
        "cost_usd": cost,
        "fac_calls": len(agent_calls),
        "fac_errors": sum(1 for call in agent_calls if not call["response"]["ok"]),
        "methods": sorted({call["method"] for call in agent_calls if call["method"]}),
        "final_answer": final_answer,
        "until": until,
        "milestone_tick": _milestone_tick(milestones, until) if until is not None else None,
        "start_tick": start["tick"],
        "end_tick": milestones["tick"],
        "packs_at_start": _pack_counts(start),
        "packs": _pack_counts(milestones),
        "out_dir": os.fspath(out_dir),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def _harness_report(
    name: str, events: list[dict[str, Any]]
) -> tuple[int | None, float | None, str | None]:
    """Turns, dollar cost and final answer, as far as the harness itself reports them.

    Claude Code's `result` event carries all three. omp's last assistant
    message is its answer; its turns and cost stay unknown rather than
    estimated, and so does everything for a harness this does not know.
    """
    if name == "claude":
        result = next((event for event in reversed(events) if event.get("type") == "result"), {})
        return result.get("num_turns"), result.get("total_cost_usd"), result.get("result")
    if name == "omp":
        for event in reversed(events):
            message = event.get("message")
            if (
                event.get("type") == "message_end"
                and isinstance(message, dict)
                and message.get("role") == "assistant"
            ):
                texts = [
                    block.get("text", "")
                    for block in message.get("content", [])
                    if isinstance(block, dict) and block.get("type") == "text"
                ]
                return None, None, "\n".join(texts).strip() or None
    return None, None, None


def _write_private(path: Path, value: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(json.dumps(value))


# What a refresh changes in Claude Code's `claudeAiOauth` login, and the type each must have.
REFRESHED_FIELDS = {
    "accessToken": str,
    "refreshToken": str,
    "expiresAt": int,
    "refreshTokenExpiresAt": int,
}


def _return_refreshed_login(host_file: Path, given: dict[str, Any], home: Path) -> None:
    """Hand a login Claude Code refreshed inside the sandbox back to the host.

    A long run outlives the access token (about 8 hours), and refreshing it
    may retire the refresh token the host still holds. If the host's login is
    still the one the sandbox got, the refreshed one replaces it; if the host
    refreshed meanwhile, the host's stays.

    The agent can write anything in its home, so the file is read without
    following symlinks, and only the token fields a refresh changes come back,
    each with its expected type, and only when the access token expires later
    than the one given. Every other field stays the host's.
    """
    text = _read_without_symlinks(home, ".claude", ".credentials.json")
    try:
        stored = json.loads(text) if text is not None else None
    except json.JSONDecodeError:
        stored = None
    refreshed = stored.get("claudeAiOauth") if isinstance(stored, dict) else None
    if not isinstance(refreshed, dict) or refreshed == given:
        return
    tokens = {
        key: refreshed[key]
        for key, kind in REFRESHED_FIELDS.items()
        if type(refreshed.get(key)) is kind and refreshed[key]
    }
    expires = given.get("expiresAt")
    if (
        not {"accessToken", "refreshToken", "expiresAt"} <= tokens.keys()
        or not isinstance(expires, int)
        or tokens["expiresAt"] <= expires
    ):
        print(
            f"Claude Code's login in the sandbox is not a refresh of the one it got; "
            f"kept {host_file}",
            file=sys.stderr,
        )
        return
    host = json.loads(host_file.read_text())
    if host.get("claudeAiOauth") != given:
        print(
            f"Claude Code refreshed its login in the sandbox, but {host_file} changed too; "
            "kept the host's",
            file=sys.stderr,
        )
        return
    host["claudeAiOauth"] = {**given, **tokens}
    staged = host_file.with_name(host_file.name + ".factobot")
    _write_private(staged, host)
    os.replace(staged, host_file)


def _read_without_symlinks(root: Path, *parts: str, limit: int = 1 << 20) -> str | None:
    """The text of the regular file `root/parts...`, or None if any part is a symlink or missing."""
    # O_NONBLOCK so a FIFO in place of the file cannot hang the harness.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            try:
                child = os.open(part, flags | (0 if last else os.O_DIRECTORY), dir_fd=fd)
            except OSError:
                return None
            os.close(fd)
            fd = child
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        return None
    return data.decode(errors="replace")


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
    argv = sys.argv[1:] if argv is None else argv
    # Everything after `--` is a custom agent command, kept out of argparse.
    command: list[str] = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1 :]
    parser = argparse.ArgumentParser(
        prog="python -m factobot.playtest",
        usage="%(prog)s [options] TASK [-- COMMAND ARG...]",
        description="Run an agent harness against a fresh world, or a copy of a save, in a "
        "bubblewrap sandbox that shows it only the fac CLI. A command after -- runs instead "
        "of a preset; {prompt} in its arguments becomes the prompt.",
        epilog="Examples:\n"
        "  python -m factobot.playtest playtests/smoke.md --model sonnet\n"
        "  python -m factobot.playtest playtests/smoke.md --agent omp --model sonnet\n"
        "  python -m factobot.playtest playtests/smoke.md --env MY_API_KEY \\\n"
        "      -- my-agent --print {prompt}\n"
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
    parser.add_argument(
        "--agent",
        choices=["claude", "omp"],
        default="claude",
        help="harness preset: Claude Code or omp [default: claude]",
    )
    parser.add_argument(
        "--model",
        help=f"model for the preset, as the harness names it [default: {DEFAULT_MODEL}]; "
        "with a custom command, only recorded in the summary",
    )
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="NAME",
        help="pass this environment variable to a custom command, e.g. its API key (repeatable)",
    )
    parser.add_argument(
        "--expose",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help="mount this host path read-only at the same path for a custom command, e.g. "
        "its runtime (repeatable)",
    )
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
    if (args.env or args.expose) and not command:
        parser.error("--env and --expose only apply to a custom command after --")

    out = (
        args.out or Path("target/playtests") / f"{args.task.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    )
    setup_file = args.task.with_suffix(".lua")
    summary = run_playtest(
        args.task.read_text(),
        out.absolute(),
        agent=args.agent,
        model=args.model,
        command=command or None,
        env_names=args.env,
        expose=[path.absolute() for path in args.expose],
        seed=args.seed,
        camera=args.camera,
        timeout=args.timeout,
        setup=setup_file.read_text() if setup_file.exists() else None,
        listen=args.listen,
        until=args.until,
        save=args.save,
    )
    print(json.dumps(summary, indent=2))
    if args.until is not None:
        return 0 if summary["milestone_tick"] is not None else 1
    return 0 if summary["exit_code"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
