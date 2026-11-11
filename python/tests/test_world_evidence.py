"""The text a failing test shows for an open world's run directory."""

from __future__ import annotations

import json
from pathlib import Path

from factobot.harness import format_world_evidence

PASSWORD = "rcon-secret-value-should-not-leak"


def test_tails_drop_the_password_and_a_torn_call(tmp_path: Path) -> None:
    run = tmp_path / "world"
    run.mkdir()
    (run / "daemon.log").write_text(
        "".join(f"daemon-line-{i:02d}\n" for i in range(50)),
        encoding="utf-8",
    )
    server = [f"server-line-{i:02d}" for i in range(49)]
    server.append(
        "server-line-49 Program arguments: "
        f'"./factorio" "--rcon-password" "{PASSWORD}" '
        f"--rcon-password {PASSWORD} --rcon-password={PASSWORD}"
    )
    (run / "server.log").write_text("\n".join(server) + "\n", encoding="utf-8")
    calls = []
    for i in range(25):
        response: dict[str, object] = {"ok": True, "seq": f"{i:03d}"}
        if i == 20:
            response["note"] = PASSWORD
        if i == 24:
            response["blob"] = "Q" * 500
        calls.append(json.dumps({"method": "status", "response": response}))
    calls.append('{"method":"torn-entry-marker"')
    (run / "calls.jsonl").write_text("\n".join(calls) + "\n", encoding="utf-8")

    text = format_world_evidence(run)

    daemon = [line for line in text.splitlines() if line.startswith("daemon-line-")]
    assert daemon == [f"daemon-line-{i:02d}" for i in range(10, 50)]
    logged = [line for line in text.splitlines() if line.startswith("server-line-")]
    assert logged[0] == "server-line-10"
    assert len(logged) == 40
    assert PASSWORD not in text
    assert "<redacted>" in text
    assert "torn-entry-marker" not in text
    call_lines = [line for line in text.splitlines() if " response: " in line]
    assert len(call_lines) == 20
    assert '"seq":"004"' not in text
    assert '"seq":"005"' in text
    assert '"seq":"024"' in text
    long_response = next(line for line in call_lines if '"seq":"024"' in line)
    assert len(long_response.split(" response: ", 1)[1]) == 300
    assert "Q" * 301 not in text


def test_missing_logs_shorten_the_section(tmp_path: Path) -> None:
    run = tmp_path / "world"
    run.mkdir()
    (run / "daemon.log").write_text("boot\nready\n", encoding="utf-8")
    (run / "calls.jsonl").write_text(
        '{"method":"status","response":{"ok":true}}\n{"method":"torn-entry-marker"\n',
        encoding="utf-8",
    )

    text = format_world_evidence(run)

    assert "run directory: " in text
    assert "boot" in text
    assert "ready" in text
    assert "server.log: missing" in text
    assert "status" in text
    assert "torn-entry-marker" not in text
