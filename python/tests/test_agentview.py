"""Which run `agentview` attaches to, and what it shows for each harness."""

from __future__ import annotations

import io
import os
import unicodedata
from pathlib import Path
from typing import Any

from factobot.agentview import View, newest_run


def render(events: list[dict[str, Any]], calls: list[dict[str, Any]]) -> list[str]:
    out = io.StringIO()
    view = View(out, color=False, width=200, result_lines=3)
    for event in events:
        view.event(event)
    for call in calls:
        view.call(call)
    return [line.strip() for line in out.getvalue().splitlines()]


CALL = {
    "surface": "agent",
    "tick": 341,
    "method": "craft",
    "params": {"recipe": "no-such-item", "count": 1},
    "response": {"ok": False, "error": {"code": "rejected", "message": "no recipe"}},
}


def test_omp_events_show_messages_commands_and_results() -> None:
    # Shapes from omp 18.15 `--mode json`.
    lines = render(
        [
            {"type": "session", "version": 3, "cwd": "/home/agent/work"},
            {"type": "message_update", "assistantMessageEvent": {"type": "text_delta"}},
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "Check the status."},
                        {"type": "text", "text": "Looking."},
                        {
                            "type": "toolCall",
                            "name": "bash",
                            "arguments": {"command": "fac status"},
                        },
                    ],
                },
            },
            {
                "type": "tool_execution_end",
                "toolName": "bash",
                "result": {"content": [{"type": "text", "text": '{"ok":true,"result":1}'}]},
                "isError": False,
            },
            {
                "type": "tool_execution_end",
                "result": {"content": [{"type": "text", "text": "bash: nope"}]},
                "isError": True,
            },
            {"type": "agent_end", "messages": []},
        ],
        [CALL],
    )
    assert lines == [
        "agent started: omp",
        "Check the status.",
        "Looking.",
        "$ fac status",
        "ok 1",
        "error:",
        "bash: nope",
        "agent finished",
    ]


def test_unknown_harness_shows_the_call_log() -> None:
    assert render([{"type": "something-else"}], [CALL]) == [
        '341 fac craft {"recipe":"no-such-item","count":1}',
        '341   error {"code":"rejected","message":"no recipe"}',
    ]


def test_known_harness_leaves_the_call_log_to_its_transcript() -> None:
    assert render([{"type": "system", "subtype": "init", "model": "m"}], [CALL]) == [
        "agent started: m"
    ]


def test_escape_sequences_reach_the_terminal_as_text() -> None:
    # OSC 52 writes the watcher's clipboard, OSC 0 sets the window title, CSI clears the screen.
    text = "hi \x1b]52;c;ZWNobyBwd25lZA==\x07 \x1b]0;owned\x07 \x9b2J\x1b[2J done"
    out = io.StringIO()
    view = View(out, color=False, width=200, result_lines=3)
    view.event({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
    view.event({"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}})
    shown = out.getvalue()
    controls = [char for char in shown if char != "\n" and unicodedata.category(char) == "Cc"]
    assert controls == []
    assert "\\x1b]52;c;ZWNobyBwd25lZA==\\x07" in shown


def test_newest_run_picks_a_run_still_booting(tmp_path: Path) -> None:
    # A finished run, then a new one whose world is booting: playtest.py makes
    # the run directory and world/ before the agent's transcript exists.
    old = tmp_path / "old-run"
    old.mkdir()
    (old / "transcript.jsonl").write_text("{}\n")
    os.utime(old, (1_000, 1_000))
    new = tmp_path / "new-run"
    (new / "world").mkdir(parents=True)
    os.utime(new, (2_000, 2_000))

    assert newest_run(tmp_path) == new
