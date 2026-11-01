"""End-to-end: Python client -> fac daemon -> headless server -> factobot mod."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from factobot import Client, FactobotError

pytestmark = pytest.mark.live

REPO = Path(__file__).resolve().parents[2]
FAC = REPO / "target" / "debug" / "fac"


@pytest.fixture(scope="module")
def daemon(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    if not FAC.exists():
        pytest.fail(f"{FAC} missing; run `cargo build` (mise run test-live does)")
    run_dir = tmp_path_factory.mktemp("run")
    sock = run_dir / "fac.sock"
    log = (run_dir / "daemon.log").open("w")
    proc = subprocess.Popen(
        [FAC, "daemon", "--run-dir", run_dir, "--rcon-port", "27199", "--game-port", "34299"],
        env={**os.environ, "FACTOBOT_SOCKET": str(sock)},
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 120
        while "ready" not in (run_dir / "daemon.log").read_text():
            if proc.poll() is not None or time.monotonic() > deadline:
                pytest.fail("daemon did not start:\n" + (run_dir / "daemon.log").read_text())
            time.sleep(0.5)
        yield sock
    finally:
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=30) == 0, (run_dir / "daemon.log").read_text()
        log.close()


def test_world_runs_in_real_time_without_players(daemon: Path) -> None:
    with Client(daemon) as client:
        first = client.status()
        time.sleep(1.0)
        second = client.status()

    game = second["game"]
    assert game["game_version"] == os.environ.get("FACTORIO_VERSION", game["game_version"])
    assert game["connected_players"] == 0
    assert game["tick_paused"] is False
    # 1 s at 60 UPS; allow scheduling slack but catch an auto-paused server.
    assert second["game"]["tick"] - first["game"]["tick"] >= 30


def test_unknown_method_is_a_typed_error(daemon: Path) -> None:
    with Client(daemon) as client, pytest.raises(FactobotError) as raised:
        client.call("no_such_method")
    assert raised.value.code == "unknown_method"
