"""The leaderboard reads playtest summaries and Inspect logs, without a world."""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

import pytest
from inspect_ai import eval as inspect_eval
from inspect_ai import task_with
from inspect_ai.solver import Generate, Solver, TaskState, solver

from factobot.report import (
    TIERS,
    UNREACHED_SCORE,
    build,
    collect,
    main,
    render_html,
    render_markdown,
)
from factobot.tasks import RED_SCIENCE, TICKS_PER_HOUR, stage_task


def ticks(hours: float) -> int:
    return round(hours * TICKS_PER_HOUR)


def summary(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "task": "Reach red science",
        "agent": "claude",
        "model": "opus",
        "seed": 1,
        "save": None,
        "skills": [],
        "until": "automation-science-pack",
        "start_tick": 0,
        "milestone_tick": ticks(5),
        "end_tick": ticks(5),
        "timed_out": False,
        "stopped": False,
        "wall_seconds": 90.0,
        "turns": 4,
        "cost_usd": 1.5,
        "exit_code": 0,
    }
    base.update(overrides)
    return base


def write_run(root: Path, name: str, **overrides: Any) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    path = directory / "summary.json"
    path.write_text(json.dumps(summary(**overrides)) + "\n")
    return directory


def test_the_report_uses_the_ladder_reference_and_unreached_floor() -> None:
    red = next(tier for tier in TIERS if tier.stage == RED_SCIENCE.name)
    assert red.cumulative_hours == RED_SCIENCE.reference_hours
    assert red.gap_hours == RED_SCIENCE.reference_hours
    assert sum(tier.gap_hours for tier in TIERS) == pytest.approx(TIERS[-1].cumulative_hours)
    assert TIERS[-1].cumulative_hours == pytest.approx(50)
    floor = 0.5 * RED_SCIENCE.reference_ticks / RED_SCIENCE.cap_ticks
    assert pytest.approx(floor) == UNREACHED_SCORE


def test_a_fresh_run_at_the_reference_scores_one(tmp_path: Path) -> None:
    write_run(tmp_path, "red-1")
    runs, warnings = collect([tmp_path])
    assert warnings == []
    report = build(runs)
    row = report.benchmark[0][1][0]
    assert report.benchmark[0][0].label == "Red science"
    assert row.median_score() == pytest.approx(1)
    assert row.stderr() is None
    md = render_markdown(report)
    html = render_html(report)
    assert "5:00:00" in md
    assert "0:01:30" in md
    assert "#" * 24 in md
    assert "average player" in html
    assert 'class="bar"' in html
    assert "<svg" in html


def test_a_fresh_rocket_at_half_the_reference_scores_two(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        "rocket",
        until="rocket",
        milestone_tick=ticks(25),
        end_tick=ticks(25),
        model="rocket-model",
    )
    report = build(*collect([tmp_path]))
    row = report.benchmark[0][1][0]
    assert row.tier.goal == "rocket"
    assert row.median_score() == pytest.approx(2)
    assert "2.00" in render_markdown(report)
    assert "Rocket game time" in render_html(report)


def test_a_save_uses_the_stage_gap(tmp_path: Path) -> None:
    green = ticks(7)
    write_run(
        tmp_path,
        "saved",
        model="from-save",
        until="logistic-science-pack",
        save="/tmp/old/save.zip",
        milestone_tick=green,
        end_tick=green,
    )
    write_run(
        tmp_path,
        "fresh",
        model="fresh-map",
        until="logistic-science-pack",
        milestone_tick=green,
        end_tick=green,
    )
    report = build(*collect([tmp_path]))
    rows = {row.model: row for row in report.benchmark[0][1]}
    assert rows["from-save"].median_score() == pytest.approx(1)
    assert rows["fresh-map"].median_score() == pytest.approx(12 / 7)
    md = render_markdown(report)
    assert "save, 7 h" in md
    assert "fresh, 12 h" in md


def test_a_yellow_save_names_the_two_hour_gap(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        "yellow",
        until="utility-science-pack",
        save="/tmp/save.zip",
        milestone_tick=ticks(2),
        end_tick=ticks(2),
    )
    report = build(*collect([tmp_path]))
    assert report.benchmark[0][1][0].median_score() == pytest.approx(1)
    md = render_markdown(report)
    assert "2 h gap" in md
    assert "17 h" in md


def test_a_timeout_scores_the_unreached_floor_and_stays_in_the_median(tmp_path: Path) -> None:
    write_run(tmp_path, "done", seed=1)
    write_run(tmp_path, "late", seed=2, milestone_tick=None, end_tick=ticks(10), timed_out=True)
    report = build(*collect([tmp_path]))
    row = report.benchmark[0][1][0]
    assert len(row.runs) == 2
    assert row.median_score() == pytest.approx(statistics.median([1.0, UNREACHED_SCORE]))
    assert {run.status for run in row.runs} == {"reached", "not reached"}


def test_a_milestone_past_the_cap_scores_the_unreached_floor(tmp_path: Path) -> None:
    write_run(tmp_path, "slow", milestone_tick=ticks(11), end_tick=ticks(11))
    report = build(*collect([tmp_path]))
    (run,) = report.benchmark[0][1][0].runs
    assert run.score == UNREACHED_SCORE
    assert run.status == "not reached"


def test_a_stopped_run_stays_out_of_the_median(tmp_path: Path) -> None:
    write_run(tmp_path, "done", seed=1)
    write_run(tmp_path, "halted", seed=2, milestone_tick=None, stopped=True, end_tick=ticks(1))
    report = build(*collect([tmp_path]))
    row = report.benchmark[0][1][0]
    assert len(row.runs) == 1
    assert row.median_score() == pytest.approx(1)
    assert "Left out: 1 stopped." in render_markdown(report)


def test_medians_sort_models_and_report_the_standard_error(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        "fast",
        model="fast-model",
        milestone_tick=ticks(2.5),
        end_tick=ticks(2.5),
    )
    for seed, hours in ((1, 5.0), (2, 5.0), (3, 10.0)):
        write_run(
            tmp_path,
            f"slow-{seed}",
            model="slow-model",
            seed=seed,
            milestone_tick=ticks(hours),
            end_tick=ticks(hours),
        )
    report = build(*collect([tmp_path]))
    rows = report.benchmark[0][1]
    assert [row.model for row in rows] == ["fast-model", "slow-model"]
    assert rows[0].median_score() == pytest.approx(2)
    assert rows[0].stderr() is None
    assert rows[1].median_score() == pytest.approx(1)
    expected = statistics.stdev([1.0, 1.0, 0.5]) / math.sqrt(3)
    assert rows[1].stderr() == pytest.approx(expected)
    benchmark = render_markdown(report).split("## Assisted")[0]
    assert benchmark.index("fast-model") < benchmark.index("slow-model")


def test_an_assisted_run_is_not_a_benchmark_score(tmp_path: Path) -> None:
    write_run(tmp_path, "bench", model="bench-model")
    write_run(
        tmp_path,
        "skill",
        model="skill-model",
        agent="omp",
        until="rocket",
        skills=["factorio-rocket"],
        milestone_tick=ticks(25),
        end_tick=ticks(25),
    )
    write_run(
        tmp_path,
        "skill-late",
        model="skill-stop",
        until="automation-science-pack",
        skills=["factorio-rocket"],
        milestone_tick=None,
        timed_out=True,
        end_tick=ticks(10),
    )
    report = build(*collect([tmp_path]))
    models = [row.model for _, group in report.benchmark for row in group]
    assert models == ["bench-model"]
    reached = next(run for run in report.runs if run.model == "skill-model")
    assert reached.score is None
    assert reached.ratio == pytest.approx(2)
    late = next(run for run in report.runs if run.model == "skill-stop")
    assert late.score is None
    markdown = render_markdown(report)
    benchmark, rest = markdown.split("## Assisted", maxsplit=1)
    assisted, _all = rest.split("## All runs", maxsplit=1)
    assert "bench-model" in benchmark
    assert "skill-model" not in benchmark
    assert "skill-stop" not in benchmark
    assert "skill-model" in assisted
    assert "factorio-rocket" in assisted
    assert "2.00" in assisted
    assert "not a benchmark score" in assisted
    assert "skill-stop" in assisted
    assert "assisted game time" in render_html(report)


def test_the_headline_is_the_geometric_mean_of_every_tier(tmp_path: Path) -> None:
    def write_pair(model: str, red_hours: float) -> None:
        for tier in TIERS:
            hours = red_hours if tier.goal == "automation-science-pack" else tier.cumulative_hours
            write_run(
                tmp_path,
                f"{model}-{tier.goal}",
                model=model,
                until=tier.goal,
                milestone_tick=ticks(hours),
                end_tick=ticks(hours),
            )

    write_pair("even-model", 5)
    write_pair("fast-model", 5 / 64)
    for tier in TIERS:
        if tier.goal == "rocket":
            continue
        write_run(
            tmp_path,
            f"partial-{tier.goal}",
            model="partial-model",
            until=tier.goal,
            milestone_tick=ticks(tier.cumulative_hours),
            end_tick=ticks(tier.cumulative_hours),
        )
    report = build(*collect([tmp_path]))
    assert [item.model for item in report.headlines] == ["fast-model", "even-model"]
    assert report.headlines[0].score == pytest.approx(2)
    assert report.headlines[1].score == pytest.approx(1)
    headline = render_markdown(report).split("## Headline", maxsplit=1)[1]
    headline = headline.split("## Benchmark", maxsplit=1)[0]
    assert headline.index("fast-model") < headline.index("even-model")
    assert "partial-model" not in headline
    assert "Headline" in render_html(report)


def test_html_charts_escape_names(tmp_path: Path) -> None:
    write_run(tmp_path, "odd", model="a<b|c", agent="h<i")
    report = build(*collect([tmp_path]))
    html = render_html(report)
    markdown = render_markdown(report)
    assert "a<b" not in html
    assert "h<i" not in html
    assert "a&lt;b|c" in html
    assert "a<b\\|c" in markdown
    assert 'class="bar"' in html
    assert "average player" in html


def test_bad_files_are_warnings_and_the_rest_still_report(tmp_path: Path) -> None:
    write_run(tmp_path, "good", model="kept")
    (tmp_path / "run-bad").mkdir()
    (tmp_path / "run-bad" / "summary.json").write_text("{")
    (tmp_path / "run-empty").mkdir()
    (tmp_path / "run-empty" / "summary.json").write_text("{}\n")
    (tmp_path / "good" / "notes.json").write_text('{"hello": 1}\n')
    other = tmp_path / "notes.json"
    other.write_text('{"hello": 1}\n')
    runs, warnings = collect([tmp_path, other, tmp_path / "good" / "summary.json"])
    assert [run.model for run in runs] == ["kept"]
    assert any("run-bad" in note for note in warnings)
    assert any("not a run summary" in note for note in warnings)
    assert "kept" in render_markdown(build(runs, warnings))


def test_a_json_list_of_summaries_loads(tmp_path: Path) -> None:
    path = tmp_path / "batch.json"
    path.write_text(json.dumps([summary(model="one", seed=1), summary(model="two", seed=2)]))
    runs, warnings = collect([path])
    assert warnings == []
    assert {run.model for run in runs} == {"one", "two"}


def test_an_unknown_goal_is_a_warning(tmp_path: Path) -> None:
    write_run(tmp_path, "odd", until="military-science-pack", model="grey")
    runs, warnings = collect([tmp_path])
    assert runs[0].score is None
    assert runs[0].tier is None
    assert any("military-science-pack" in note for note in warnings)


def test_a_run_with_no_milestone_goal_is_listed_and_not_scored(tmp_path: Path) -> None:
    write_run(tmp_path, "smoke", until=None, model="smoke-model")
    report = build(*collect([tmp_path]))
    assert report.benchmark == ()
    assert report.runs[0].status == "no goal"
    assert report.runs[0].score is None
    markdown = render_markdown(report)
    assert "No benchmark runs." in markdown
    assert "smoke-model" in markdown


def test_duplicate_seeds_are_kept_and_noted(tmp_path: Path) -> None:
    write_run(tmp_path, "a", seed=1)
    write_run(tmp_path, "b", seed=1, milestone_tick=ticks(10), end_tick=ticks(10))
    report = build(*collect([tmp_path]))
    assert len(report.benchmark[0][1][0].runs) == 2
    assert any("seed 1" in note for note in report.warnings)


def test_the_command_writes_markdown_and_html(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_run(tmp_path / "in", "red", model="opus")
    out = tmp_path / "out"
    assert main([str(tmp_path / "in"), "-o", str(out)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["runs"] == 1
    assert payload["scored"] == 1
    assert "opus" in (out / "leaderboard.md").read_text()
    html = (out / "leaderboard.html").read_text()
    assert "average player" in html
    assert "<svg" in html


def test_a_missing_directory_writes_an_empty_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert main([str(tmp_path / "missing"), "-o", str(out)]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["runs"] == 0
    assert "not found" in (out / "leaderboard.md").read_text()


def test_help_lists_the_output_files(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--help"])
    assert caught.value.code == 0
    assert "leaderboard.html" in capsys.readouterr().out


@solver
def scripted(seconds: dict[int, float]) -> Solver:
    """Stand in for `play`: a finished red-science report, paused per seed."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        paused = seconds[int(state.metadata["seed"])]
        state.store.set(
            "factobot",
            {
                "start_tick": 0,
                "tick": RED_SCIENCE.reference_ticks,
                "milestone_tick": RED_SCIENCE.reference_ticks,
                "machine_made_by_minute": [],
                "paused_seconds": paused,
                "outages": 1 if paused else 0,
            },
        )
        return state

    return solve


def test_an_inspect_log_uses_the_recorded_score_and_drops_a_void_seed(tmp_path: Path) -> None:
    task = stage_task(
        RED_SCIENCE, seeds=[1, 2], pause_cap=60, cap_ticks=RED_SCIENCE.reference_ticks
    )
    task = task_with(task, solver=scripted({1: 61.0, 2: 0.0}))
    logs = inspect_eval(task, model="mockllm/model", log_dir=str(tmp_path), display="none")
    assert logs[0].status == "success", logs[0].error
    runs, warnings = collect([tmp_path])
    assert warnings == []
    report = build(runs)
    assert len(report.runs) == 2
    assert sum(run.status == "void" for run in report.runs) == 1
    rows = report.benchmark[0][1]
    assert len(rows) == 1
    assert rows[0].agent == "inspect"
    assert rows[0].model == "mockllm/model"
    assert len(rows[0].runs) == 1
    assert rows[0].median_score() == pytest.approx(1)
    assert rows[0].runs[0].seed == 2
