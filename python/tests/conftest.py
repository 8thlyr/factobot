from __future__ import annotations

import os
from pathlib import Path

import pytest

from factobot.harness import format_world_evidence, open_worlds

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session", autouse=True)
def fac_binary() -> Path:
    """Live tests drive the repo's debug build unless FACTOBOT_FAC says otherwise."""
    fac = Path(os.environ.setdefault("FACTOBOT_FAC", str(REPO / "target" / "debug" / "fac")))
    if not fac.exists():
        pytest.fail(f"{fac} missing; run `cargo build` (mise run test and mise run test-live do)")
    return fac


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> object:
    """Add each open world's logs to a failure, before teardown deletes them."""
    report: pytest.TestReport = yield
    if report.failed:
        _attach_world_logs(report)
    return report


def _attach_world_logs(report: pytest.TestReport) -> None:
    try:
        worlds = open_worlds()
    except Exception as exc:
        report.sections.append(("world logs", _hook_error(exc)))
        return
    for world in worlds:
        title = f"world {world.run_dir}"
        try:
            report.sections.append((title, format_world_evidence(world.run_dir)))
        except Exception as exc:
            report.sections.append((title, _hook_error(exc)))


def _hook_error(exc: Exception) -> str:
    return f"could not read world logs: {type(exc).__name__}: {exc}\n"
