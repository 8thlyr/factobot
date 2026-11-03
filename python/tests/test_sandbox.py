"""What an agent can reach from inside the playtest sandbox: `fac` and the agent socket only."""

from __future__ import annotations

import ipaddress
import json
import os
import shlex
import shutil
import socket
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from factobot import sandbox
from factobot.harness import World, find_agent_fac, find_fac, start_world

pytestmark = pytest.mark.live

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    # Under the repo, as a playtest's run directory is, so its absence inside
    # the sandbox shows the repo is not mounted (all of /tmp is hidden anyway).
    run_dir = Path(tempfile.mkdtemp(prefix="sandbox-test-", dir=REPO / "target"))
    try:
        with start_world(seed=1, run_dir=run_dir) as world:
            yield world
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def in_sandbox(
    world: World, tmp_path: Path, script: str, allow: list[tuple[str, int]] | None = None
) -> str:
    home = tmp_path / "home"
    (home / "work").mkdir(parents=True)
    with sandbox.start(
        ["/bin/sh", "-c", script],
        env=sandbox.base_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        home=home,
        socket_dir=world.agent_socket.parent,
        fac=find_agent_fac(),
        binaries={},
        allow=allow or [],
    ) as process:
        stdout, stderr = process.communicate(timeout=60)
    assert process.returncode == 0, stderr.decode()
    return stdout.decode()


def test_agent_reaches_the_game_through_fac(world: World, tmp_path: Path) -> None:
    out = in_sandbox(world, tmp_path, "fac observe")
    assert '"ok":true' in out


def test_no_harness_subcommands_in_the_sandbox(world: World, tmp_path: Path) -> None:
    # The sandbox's only `fac` is the agent build, so no binary in it can run a
    # daemon of its own or call the dev socket. clap exits 2 on an unknown
    # subcommand or option.
    attempts = ["dev lua game.tick", "daemon --help", "watch --help", "--dev-socket x status"]
    script = "; ".join(f"fac {args} >/dev/null 2>&1; echo $?" for args in attempts)
    out = in_sandbox(world, tmp_path, f"{script}; ls -A /opt/factobot /opt/factobot/bin")
    assert out.split() == ["2"] * len(attempts) + [
        "/opt/factobot:",
        "bin",
        "/opt/factobot/bin:",
        "fac",
    ]


def test_harness_files_are_absent(world: World, tmp_path: Path) -> None:
    run_dir = world.run_dir
    hidden = [
        REPO,
        REPO / "AGENTS.md",
        run_dir,
        run_dir / "config.ini",
        run_dir / "calls.jsonl",
        run_dir / "dev" / "dev.sock",
        find_fac().absolute(),
        Path.home(),
        Path(f"/run/user/{os.getuid()}"),
    ]
    script = "; ".join(f"test -e '{path}' && echo 'visible {path}'" for path in hidden)
    out = in_sandbox(world, tmp_path, f"{script}; ls -A /tmp /run/factobot")
    assert "visible" not in out
    # /tmp is empty and the socket directory holds the agent socket alone.
    assert out.split() == ["/run/factobot:", "fac.sock", "/tmp:"]


def test_other_processes_are_invisible(world: World, tmp_path: Path) -> None:
    # The server's command line holds the RCON password.
    server = world.process.pid
    # One line per process; the bracket keeps grep's own argument from matching.
    out = in_sandbox(
        world,
        tmp_path,
        f"test -e /proc/{server} && echo 'daemon visible'; "
        "for f in /proc/[0-9]*/cmdline; do tr '\\0' ' ' < $f 2>/dev/null; echo; done "
        "| grep -c -e '--rcon-[p]assword'; true",
    )
    assert "daemon visible" not in out
    assert out.split() == ["0"]


def test_agent_cannot_read_the_runners_stdin(world: World, tmp_path: Path) -> None:
    # Run from a shell, the runner's stdin is the operator's terminal.
    read, write = os.pipe()
    os.write(write, b"operator input\n")
    os.close(write)
    saved = os.dup(0)
    os.dup2(read, 0)
    os.close(read)
    try:
        out = in_sandbox(world, tmp_path, "cat; echo end")
    finally:
        os.dup2(saved, 0)
        os.close(saved)
    assert out.split() == ["end"]


@pytest.fixture
def host_listeners() -> Iterator[tuple[str, int]]:
    """An abstract Unix socket and a localhost TCP port on the host, each answering 'host'."""
    abstract = f"factobot-probe-{uuid.uuid4().hex}"
    unix = socket.socket(socket.AF_UNIX)
    unix.bind(b"\0" + abstract.encode())
    tcp = socket.socket()
    tcp.bind(("127.0.0.1", 0))
    listeners = [unix, tcp]

    def serve(listener: socket.socket) -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            with conn:
                conn.sendall(b"host")

    for listener in listeners:
        listener.listen()
        threading.Thread(target=serve, args=(listener,), daemon=True).start()
    try:
        yield abstract, tcp.getsockname()[1]
    finally:
        for listener in listeners:
            listener.close()


def test_host_sockets_and_localhost_are_unreachable(
    world: World, tmp_path: Path, host_listeners: tuple[str, int]
) -> None:
    # An X server (the camera's Xvfb) and other local services listen on these.
    abstract, port = host_listeners
    probe = (
        "import socket\n"
        f"for family, address in ((socket.AF_UNIX, b'\\0{abstract}'),"
        f" (socket.AF_INET, ('127.0.0.1', {port})), (socket.AF_INET, ('10.0.2.2', {port}))):\n"
        "    s = socket.socket(family)\n"
        "    s.settimeout(5)\n"
        "    try:\n"
        "        s.connect(address)\n"
        "        print('reached', address, s.recv(16))\n"
        "    except OSError:\n"
        "        print('refused')\n"
    )
    out = in_sandbox(world, tmp_path, f"python3 -c {shlex.quote(probe)}")
    assert out.split() == ["refused"] * 3


def host_addresses() -> list[str]:
    addresses = [
        address["local"]
        for interface in json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show"]))
        for address in interface["addr_info"]
        if not address["local"].startswith("127.")
    ]
    assert addresses, "the host has no non-loopback IPv4 address to probe"
    return addresses


def probe(targets: list[tuple[str, int]]) -> str:
    """A script that tries each target and prints `reached` or `refused` for it."""
    code = (
        "import socket\n"
        f"for target in {targets!r}:\n"
        "    try:\n"
        "        socket.create_connection(target, 5)\n"
        "        print('reached')\n"
        "    except OSError:\n"
        "        print('refused')\n"
    )
    return f"python3 -c {shlex.quote(code)}"


def test_host_lan_and_tailnet_addresses_are_unreachable(world: World, tmp_path: Path) -> None:
    # `--listen` puts the game port on the host's tailnet address, and other
    # hosts on the LAN or tailnet run worlds too.
    addresses = host_addresses()
    listener = socket.socket()
    listener.bind(("0.0.0.0", 0))
    listener.listen()
    port = listener.getsockname()[1]
    try:
        out = in_sandbox(world, tmp_path, probe([(host, port) for host in addresses]))
    finally:
        listener.close()
    assert out.split() == ["refused"] * len(addresses)


# Listed here rather than read from sandbox.BLOCKED_RANGES, so a range dropped
# there still has its case here, and fails.
@pytest.mark.parametrize(
    "cidr",
    ["10.0.0.0/8", "100.64.0.0/10", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"],
)
def test_each_blocked_range_is_unreachable(world: World, tmp_path: Path, cidr: str) -> None:
    # An address in the range that is not the host's, which a route of its own
    # blocks anyway. Without the range's route slirp4netns would forward the
    # connection, which then times out or is refused rather than unreachable.
    own = set(host_addresses())
    network = ipaddress.ip_network(cidr)
    target = next(
        str(address)
        for address in (network.broadcast_address - n for n in range(2, 100))
        if str(address) not in own
    )
    code = (
        "import errno, socket\n"
        "try:\n"
        f"    socket.create_connection(({target!r}, 80), 5)\n"
        "    print('reached')\n"
        "except OSError as err:\n"
        "    print(errno.errorcode.get(err.errno, err))\n"
    )
    out = in_sandbox(world, tmp_path, f"python3 -c {shlex.quote(code)}")
    assert out.split() == ["EHOSTUNREACH"]


def test_an_allowed_host_port_is_reachable_and_nothing_else_there(
    world: World, tmp_path: Path
) -> None:
    # omp's auth broker listens on the host's tailnet address; a game port
    # with --listen may sit on the same address.
    addresses = host_addresses()
    tailnet = [host for host in addresses if host.startswith("100.")]
    allowed = (tailnet or addresses)[0]
    broker, other = socket.socket(), socket.socket()
    for listener in (broker, other):
        listener.bind(("0.0.0.0", 0))
        listener.listen()
    broker_port, other_port = broker.getsockname()[1], other.getsockname()[1]
    targets = [(allowed, broker_port), (allowed, other_port)]
    targets += [(host, broker_port) for host in addresses if host != allowed]
    try:
        out = in_sandbox(world, tmp_path, probe(targets), allow=[(allowed, broker_port)])
    finally:
        broker.close()
        other.close()
    assert out.split() == ["reached"] + ["refused"] * (len(targets) - 1)


def test_agent_reaches_the_internet(world: World, tmp_path: Path) -> None:
    # The harness needs DNS and outbound HTTPS for its model API.
    out = in_sandbox(
        world,
        tmp_path,
        "python3 -c \"import socket; socket.create_connection(('api.anthropic.com', 443), 10); "
        "print('connected')\"",
    )
    assert out.split() == ["connected"]
