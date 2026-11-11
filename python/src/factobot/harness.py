"""Start and drive throwaway game worlds for tests and development.

A `World` is one `fac daemon` with its own headless server, run directory,
ports and sockets. Use `world.agent` for what an agent may call and
`world.dev` (or the helpers below) for harness-only tools.

    with start_world(seed=7, speed=10) as world:
        world.lua('game.surfaces[1].create_entity{name="wooden-chest", position={0, 0}}')
        world.run_ticks(600)
        print(world.world_hash())
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factobot.client import Client

PR_SET_PDEATHSIG = 1  # linux/prctl.h
# Seconds the daemon gets to save and stop its server; longer than its own
# 60 s limit for the server.
DAEMON_STOP_TIMEOUT = 90.0
# After SIGKILL, how long to wait for the daemon to disappear. A process stuck
# in uninterruptible sleep is left unreaped rather than waited on forever.
DAEMON_KILL_TIMEOUT = 5.0
_LOG_LINES = 40
_CALL_ENTRIES = 20
_RESPONSE_CHARS = 300
# Factorio quotes each argument in server.log: `"--rcon-password" "secret"`.
_RCON_PASSWORD = re.compile(
    r"""--rcon-password(?:["'])?(?:=|[ \t]+)(?P<value>"[^"]*"|'[^']*'|\S+)"""
)


def _free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def find_fac() -> Path:
    """`FACTOBOT_FAC`, else `fac` on PATH, else this checkout's `target/debug/fac`."""
    if explicit := os.environ.get("FACTOBOT_FAC"):
        return Path(explicit)
    if found := shutil.which("fac"):
        return Path(found)
    # python/src/factobot/harness.py -> the checkout root, when this is one.
    repo = Path(__file__).resolve().parents[3]
    if not (repo / "Cargo.toml").exists():
        raise FileNotFoundError("no fac binary: set FACTOBOT_FAC or put fac on PATH")
    if (built := repo / "target" / "debug" / "fac").exists():
        return built
    raise FileNotFoundError(
        f"no fac binary: set FACTOBOT_FAC, put fac on PATH, or run cargo build in {repo}"
    )


def find_agent_fac() -> Path:
    """The agent's `fac`: `fac-agent` next to `find_fac()`, built with it.

    It has the agent commands only, no `daemon`, `watch` or `dev` (decision 64).
    """
    agent = find_fac().resolve().with_name("fac-agent")
    if not agent.exists():
        raise FileNotFoundError(f"no {agent}: `cargo build` builds it next to fac")
    return agent


@dataclass
class World:
    run_dir: Path
    agent: Client
    dev: Client
    process: subprocess.Popen[bytes]
    game_port: int

    def lua(self, code: str) -> Any:
        """Run Lua in the game; expressions return their value."""
        return self.dev.call("lua", {"code": code})

    def tick(self) -> int:
        return int(self.lua("game.tick"))

    def world_hash(self) -> dict[str, Any]:
        return self.dev.call("world_hash")

    def milestones(self) -> dict[str, Any]:
        """Science and rocket milestones the harness scores from (protocol `milestones`)."""
        return self.dev.call("milestones")

    def snapshot(self, path: str | os.PathLike[str]) -> Path:
        """Save the world to `path`; the server restarts to do it."""
        return Path(self.dev.call("snapshot", {"path": os.fspath(Path(path).absolute())})["path"])

    def reload(self) -> None:
        """Restart the server from its current state, picking up mod changes."""
        self.dev.call("reload")

    def pause(self) -> None:
        self.lua("game.tick_paused = true")

    def run_ticks(self, ticks: int, timeout: float = 120.0) -> int:
        """Pause, advance exactly `ticks` ticks, and stay paused. Returns the tick."""
        self.pause()
        if ticks > 0:
            self.lua(f"game.ticks_to_run = {ticks}")
            deadline = time.monotonic() + timeout
            while self.lua("game.ticks_to_run") != 0:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{ticks} ticks did not finish in {timeout} s")
                time.sleep(0.02)
        return self.tick()

    def run_to_tick(self, tick: int) -> int:
        """Pause and advance to exactly `tick` (which must not have passed yet)."""
        self.pause()
        now = self.tick()
        if now > tick:
            raise ValueError(f"tick {tick} has already passed (now {now})")
        return self.run_ticks(tick - now)

    def calls(self) -> list[dict[str, Any]]:
        """Entries of the daemon's call log so far.

        A read can land while the daemon is still writing a line. That fragment
        has no newline yet and is not a record (decision 86).
        """
        return read_jsonl(self.run_dir / "calls.jsonl")

    def screenshot(
        self,
        path: str | os.PathLike[str],
        *,
        at: tuple[float, float] = (0.0, 0.0),
        zoom: float = 1.0,
        size: tuple[int, int] = (1280, 720),
    ) -> Path:
        """Render the map around `at` to a PNG (needs `start_world(camera=True)`)."""
        result = self.dev.call(
            "screenshot",
            {
                "x": at[0],
                "y": at[1],
                "zoom": zoom,
                "width": size[0],
                "height": size[1],
                "path": os.fspath(Path(path).absolute()),
            },
        )
        return Path(result["path"])

    @property
    def agent_socket(self) -> Path:
        """The only socket an agent may be given (alone in its directory)."""
        return self.run_dir / "agent" / "fac.sock"


# Worlds whose run directory still exists. A failing test's report is built
# before fixture teardown, and `start_world` deletes the directory when the
# daemon exits 0.
_open_worlds: list[World] = []


def open_worlds() -> tuple[World, ...]:
    """Worlds `start_world` has yielded and not yet closed, oldest first."""
    return tuple(_open_worlds)


def _unregister(world: World) -> None:
    _open_worlds[:] = [open_world for open_world in _open_worlds if open_world is not world]


def _die_with_parent(parent: int) -> Callable[[], None]:
    """Make the daemon get SIGTERM, and stop its server and clients, when the
    process that started it dies. A test run killed outright (a timeout, a
    killed kernel) never reaches its cleanup, and its worlds used to keep
    running for hours."""

    # Looked up here, not in the forked child: dlopen/dlsym take the loader's
    # lock, which another thread may have held at fork time.
    prctl = ctypes.CDLL(None, use_errno=True).prctl

    def setup() -> None:
        prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
        if os.getppid() != parent:  # the parent died before prctl took effect
            os._exit(1)

    return setup


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """JSON objects in `path`, ignoring a trailing line the writer has not finished.

    `calls.jsonl` is appended one record at a time, each ending in a newline.
    A read that lands mid-write sees a fragment with no newline; that fragment
    is not a record yet. A finished line that is not JSON is an error.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    if not data.endswith(b"\n"):
        data = data.rpartition(b"\n")[0]
    records: list[dict[str, Any]] = []
    for line in data.splitlines():
        if not line:
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path} has a JSON value that is not an object")
        records.append(value)
    return records


def stop_daemon(process: subprocess.Popen[bytes], *, timeout: float = DAEMON_STOP_TIMEOUT) -> None:
    """SIGTERM `process` so it can save, then SIGKILL its process group if it stays up.

    The Factorio server is not in this group; it dies with the daemon. A daemon
    that exits as the signal is sent is reaped. One that survives SIGKILL is
    left unreaped rather than waited on forever.
    """
    if process.poll() is not None:
        return
    try:
        process.send_signal(signal.SIGTERM)
    except ProcessLookupError:
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=DAEMON_KILL_TIMEOUT)
        return
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if process.poll() is not None:
            return
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=DAEMON_KILL_TIMEOUT)


@contextmanager
def start_world(
    *,
    seed: int | None = None,
    save: str | os.PathLike[str] | None = None,
    speed: float | None = None,
    setup: str | None = None,
    run_dir: str | os.PathLike[str] | None = None,
    fac: str | os.PathLike[str] | None = None,
    camera: bool = False,
    viewer: bool = False,
    listen: str | None = None,
    startup_timeout: float = 120.0,
) -> Iterator[World]:
    """Boot a world, yield it, and stop it (saving) on exit.

    `seed` generates a new map; `save` starts from a copy of a save instead.
    `speed` sets `game.speed`; `setup` is Lua run once the world is up.
    `camera` adds a spectator client on a private Xvfb for `World.screenshot`;
    `viewer` opens a spectator window on the current display. Both need the
    graphical build and add up to a minute of startup. `listen` sets the
    address the game port listens on (localhost by default), for `fac watch`.
    A temporary run directory is deleted afterwards unless the daemon failed.
    """
    fac_path = Path(fac) if fac else find_fac()
    owned_dir = run_dir is None
    root = Path(run_dir) if run_dir else Path(tempfile.mkdtemp(prefix="factobot-world-"))
    root.mkdir(parents=True, exist_ok=True)
    # Separate directories, so an agent can be given the agent socket's
    # directory without the dev socket in it.
    agent_sock, dev_sock = root / "agent" / "fac.sock", root / "dev" / "dev.sock"
    if camera or viewer:
        startup_timeout = max(startup_timeout, 300.0)

    game_port = _free_port(socket.SOCK_DGRAM)
    args = [
        os.fspath(fac_path),
        "daemon",
        "--run-dir",
        os.fspath(root),
        "--rcon-port",
        str(_free_port(socket.SOCK_STREAM)),
        "--game-port",
        str(game_port),
    ]
    if listen is not None:
        args += ["--listen", listen]
    if seed is not None:
        args += ["--seed", str(seed)]
    if save is not None:
        args += ["--save", os.fspath(Path(save).absolute())]
    if camera:
        args.append("--camera")
    if viewer:
        args.append("--viewer")

    log_path = root / "daemon.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            args,
            env={
                **os.environ,
                "FACTOBOT_SOCKET": os.fspath(agent_sock),
                "FACTOBOT_DEV_SOCKET": os.fspath(dev_sock),
            },
            stdout=log,
            stderr=subprocess.STDOUT,
            # Own session and process group, so a hung daemon can be killed
            # with its clients; its server, in a group of its own, dies with it.
            start_new_session=True,
            preexec_fn=_die_with_parent(os.getpid()),
        )
    clients: list[Client] = []
    try:
        deadline = time.monotonic() + startup_timeout
        while b"daemon ready" not in log_path.read_bytes():
            if process.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("fac daemon did not start:\n" + log_path.read_text())
            time.sleep(0.1)
        agent, dev = Client(agent_sock), Client(dev_sock)
        clients += [agent, dev]
        world = World(run_dir=root, agent=agent, dev=dev, process=process, game_port=game_port)
        if speed is not None:
            world.lua(f"game.speed = {speed}")
        if setup:
            world.lua(setup)
        _open_worlds.append(world)
        try:
            yield world
        finally:
            _unregister(world)
    finally:
        # A client that fails to close must not skip stopping the daemon.
        try:
            for client in clients:
                client.close()
        finally:
            # The daemon saves and stops the server; never signal the server
            # too, since a second signal kills a saving server outright.
            stop_daemon(process)
            if owned_dir and process.returncode == 0:
                shutil.rmtree(root, ignore_errors=True)


def format_world_evidence(run_dir: Path) -> str:
    """Tails of one run directory's logs, with the RCON password removed.

    The last 40 lines of `daemon.log` and `server.log`, and the last 20 entries
    of `calls.jsonl` with each response cut to 300 characters. A missing file
    or a line of `calls.jsonl` that is not JSON shortens the text and does not
    raise.
    """
    logs = {
        "daemon.log": _read_log(run_dir / "daemon.log"),
        "server.log": _read_log(run_dir / "server.log"),
    }
    calls = _read_log(run_dir / "calls.jsonl")
    passwords = _password_values([text for text in (*logs.values(), calls) if text is not None])
    parts = [f"run directory: {run_dir}"]
    for name, text in logs.items():
        parts.append(_format_log(name, None if text is None else _redact(text, passwords)))
    parts.append(_format_calls(None if calls is None else _redact(calls, passwords)))
    return "\n\n".join(parts) + "\n"


def _read_log(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _password_values(texts: list[str]) -> list[str]:
    found: list[str] = []
    for text in texts:
        for match in _RCON_PASSWORD.finditer(text):
            value = _strip_quotes(match.group("value"))
            if value and value not in found:
                found.append(value)
    return found


def _is_quoted(value: str) -> bool:
    return len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"


def _strip_quotes(value: str) -> str:
    return value[1:-1] if _is_quoted(value) else value


def _redact(text: str, passwords: list[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        value = match.group("value")
        hidden = f"{value[0]}<redacted>{value[-1]}" if _is_quoted(value) else "<redacted>"
        start = match.start("value") - match.start()
        end = match.end("value") - match.start()
        whole = match.group(0)
        return whole[:start] + hidden + whole[end:]

    redacted = _RCON_PASSWORD.sub(replace, text)
    for password in sorted(passwords, key=len, reverse=True):
        redacted = redacted.replace(password, "<redacted>")
    return redacted


def _format_log(name: str, text: str | None) -> str:
    if text is None:
        return f"{name}: missing"
    lines = text.splitlines()
    tail = lines[-_LOG_LINES:]
    if len(lines) > _LOG_LINES:
        header = f"{name} (last {_LOG_LINES} of {len(lines)} lines)"
    else:
        header = f"{name} (last {len(tail)} lines)"
    if not tail:
        return f"{header}:"
    return header + ":\n" + "\n".join(tail)


def _format_calls(text: str | None) -> str:
    if text is None:
        return "calls.jsonl: missing"
    entries: list[Any] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    tail = entries[-_CALL_ENTRIES:]
    if len(entries) > _CALL_ENTRIES:
        header = f"calls.jsonl (last {_CALL_ENTRIES} of {len(entries)} entries)"
    else:
        header = f"calls.jsonl (last {len(tail)} entries)"
    rendered = [_format_call(entry) for entry in tail]
    if not rendered:
        return f"{header}:"
    return header + ":\n" + "\n".join(rendered)


def _format_call(entry: Any) -> str:
    if not isinstance(entry, dict) or "response" not in entry:
        return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    response = json.dumps(entry["response"], ensure_ascii=False, separators=(",", ":"))
    if len(response) > _RESPONSE_CHARS:
        response = response[:_RESPONSE_CHARS]
    head = {key: value for key, value in entry.items() if key != "response"}
    return json.dumps(head, ensure_ascii=False, separators=(",", ":")) + " response: " + response
