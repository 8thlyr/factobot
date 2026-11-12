"""Call-log reads and process cleanup stay reliable when a run is killed or a write is partial."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path

import pytest

from factobot import sandbox
from factobot.harness import read_jsonl, stop_daemon


def test_read_jsonl_ignores_a_partial_trailing_line(tmp_path: Path) -> None:
    path = tmp_path / "calls.jsonl"
    path.write_bytes(b'{"surface":"agent","n":1}\n{"surface":"dev"')
    assert read_jsonl(path) == [{"surface": "agent", "n": 1}]
    with path.open("ab") as file:
        file.write(b',"n":2}\n')
    assert read_jsonl(path) == [{"surface": "agent", "n": 1}, {"surface": "dev", "n": 2}]


def test_read_jsonl_of_a_missing_or_unfinished_file_is_empty(tmp_path: Path) -> None:
    assert read_jsonl(tmp_path / "missing.jsonl") == []
    path = tmp_path / "calls.jsonl"
    path.write_bytes(b"")
    assert read_jsonl(path) == []
    path.write_bytes(b'{"only":')
    assert read_jsonl(path) == []


def test_a_finished_line_that_is_not_json_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "calls.jsonl"
    path.write_bytes(b"{not json}\n")
    with pytest.raises(json.JSONDecodeError):
        read_jsonl(path)


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=2)


def test_stop_daemon_reaps_a_process_that_exits_on_sigterm() -> None:
    process = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        stop_daemon(process, timeout=2)
        assert process.returncode == -signal.SIGTERM
        assert process.poll() is not None
    finally:
        _kill_group(process)


def test_stop_daemon_kills_a_group_that_ignores_sigterm(tmp_path: Path) -> None:
    child_file = tmp_path / "child"
    script = tmp_path / "run"
    script.write_text(f"#!/bin/bash\ntrap '' TERM\nsleep 60 &\necho $! > {child_file}\nwait\n")
    script.chmod(0o755)
    process = subprocess.Popen([os.fspath(script)], start_new_session=True)
    try:
        deadline = time.monotonic() + 2
        while not child_file.exists():
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        child = int(child_file.read_text().strip())
        stop_daemon(process, timeout=0.3)
        assert process.returncode == -signal.SIGKILL
        deadline = time.monotonic() + 2
        while Path(f"/proc/{child}").exists():
            assert time.monotonic() < deadline, f"child {child} is still running"
            time.sleep(0.02)
    finally:
        _kill_group(process)


def test_stop_daemon_of_an_exited_process_does_not_raise() -> None:
    process = subprocess.Popen(["true"], start_new_session=True)
    process.wait(timeout=2)
    stop_daemon(process, timeout=0.2)
    assert process.returncode == 0


def test_reap_kills_a_process_that_outlives_the_timeout() -> None:
    process = subprocess.Popen(["sleep", "60"])
    try:
        sandbox.reap(process, timeout=0.2)
        # reap waits only `timeout` after its SIGKILL; on a loaded machine the
        # exit can land later. The signal that ended it is what matters.
        process.wait(timeout=5)
        assert process.returncode == -signal.SIGKILL
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)


def test_reap_of_an_exited_process_does_not_raise() -> None:
    process = subprocess.Popen(["true"])
    process.wait(timeout=2)
    sandbox.reap(process, timeout=0.2)
    assert process.returncode == 0


def test_read_byte_times_out_when_nothing_is_written() -> None:
    read, write = os.pipe()
    try:
        with pytest.raises(TimeoutError, match=r"no byte within 0\.2 s"):
            sandbox.read_byte(read, 0.2)
    finally:
        os.close(read)
        os.close(write)


def test_read_byte_returns_the_byte_that_was_written() -> None:
    read, write = os.pipe()
    try:
        os.write(write, b"1more")
        assert sandbox.read_byte(read, 1) == b"1"
    finally:
        os.close(read)
        os.close(write)
