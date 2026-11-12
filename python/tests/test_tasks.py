"""The Inspect AI ladder task, run end to end against real worlds with a
scripted model in place of a real one."""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from inspect_ai import eval as inspect_eval
from inspect_ai.hooks import Hooks, ModelUsageData, hooks
from inspect_ai.log import EvalSample
from inspect_ai.model import (
    ChatMessage,
    GenerateConfig,
    Model,
    ModelAPI,
    ModelOutput,
    ModelUsage,
    get_model,
    modelapi,
)
from inspect_ai.tool import ToolChoice, ToolInfo

from factobot.harness import start_world
from factobot.tasks import RED_SCIENCE, Outage, stage_task

pytestmark = pytest.mark.live

# A powered lab researching automation beside an assembler making red
# science, with the agent between them.
WORKSHOP = """
local s = game.surfaces[1]
for _, e in pairs(s.find_entities_filtered{area = {{-20, -20}, {20, 20}}}) do
  if e.type ~= "character" then e.destroy() end
end
local tiles = {}
for x = -20, 19 do
  for y = -20, 19 do tiles[#tiles + 1] = {name = "grass-1", position = {x, y}} end
end
s.set_tiles(tiles)
storage.agent.character.teleport{0, 0}
local f = game.forces.player
for _, name in pairs{"electronics", "steam-power", "automation-science-pack"} do
  f.technologies[name].researched = true
end
s.create_entity{name = "electric-energy-interface", position = {0, -7}, force = "player"}
s.create_entity{name = "small-electric-pole", position = {0.5, -4.5}, force = "player"}
s.create_entity{name = "lab", position = {-2.5, -4.5}, force = "player"}
local a = s.create_entity{
  name = "assembling-machine-2", position = {3.5, -4.5}, force = "player",
  recipe = "automation-science-pack",
}
a.insert{name = "copper-plate", count = 5}
a.insert{name = "iron-gear-wheel", count = 5}
f.add_research("automation")
storage.agent.character.insert{name = "iron-plate", count = 40}
"""


def fac(command: str) -> ModelOutput:
    return ModelOutput.for_tool_call("mockllm/model", "fac", {"command": command})


def idle(text: str) -> Iterator[ModelOutput]:
    return itertools.repeat(ModelOutput.from_content("mockllm/model", text))


# Hand-crafting 20 gears takes 600 ticks, by which time the assembler (400
# ticks a pack) has made one; then the pack goes to the lab.
FETCH_A_PACK = [
    fac("fac craft iron-gear-wheel --count 20 --wait"),
    fac("fac take 3.5,-4.5 automation-science-pack --count 1"),
    fac("fac insert -2.5,-4.5 automation-science-pack"),
]


# A cap check comes after each model turn, so a run ends a few game ticks past
# its cap. At speed 20 the world makes at most 1200 ticks a real second; a
# slower server overruns less.
OVERRUN_TICKS = 1200


def run(tmp_path: Path, outputs: Iterable[ModelOutput] | Model, **options: Any) -> EvalSample:
    task = stage_task(RED_SCIENCE, seeds=[1], setup=WORKSHOP, **{"speed": 20, **options})
    model = (
        outputs
        if isinstance(outputs, Model)
        else get_model("mockllm/model", custom_outputs=outputs)
    )
    logs = inspect_eval(
        task,
        model=model,
        log_dir=str(tmp_path),
        display="none",
        # Every run here ends by its own cap in well under a minute; a
        # broken cap check would otherwise run the idle model forever.
        time_limit=120,
    )
    assert logs[0].status == "success", logs[0].error
    samples = logs[0].samples
    assert samples is not None
    assert samples[0].limit is None, samples[0].limit
    assert samples[0].error is None, samples[0].error
    assert samples[0].scores is not None
    return samples[0]


def stage_score(sample: EvalSample):
    """The stage scorer's result. `run` already requires a scored sample."""
    assert sample.scores is not None
    return sample.scores["stage_score"]


class ModelOutage(Exception):
    """A transient API failure, which Inspect retries."""


class Flaky(ModelAPI):
    """Asks for `fac status`, fails twice, asks again, then only talks."""

    def __init__(self, model_name: str, **_: Any) -> None:
        super().__init__(model_name)
        self.calls = 0

    async def generate(
        self,
        input: list[ChatMessage],
        tools: list[ToolInfo],
        tool_choice: ToolChoice,
        config: GenerateConfig,
    ) -> ModelOutput:
        self.calls += 1
        if self.calls in (2, 3):
            raise ModelOutage("503 overloaded")
        if self.calls in (1, 4):
            output = ModelOutput.for_tool_call("flaky", "fac", {"command": "fac status"})
        else:
            output = ModelOutput.from_content("flaky", "Waiting.")
        # Real providers report usage, which tells hooks the call succeeded.
        output.usage = ModelUsage(input_tokens=1, output_tokens=1, total_tokens=2)
        return output

    def should_retry(self, ex: BaseException) -> bool:
        return isinstance(ex, ModelOutage)


@modelapi(name="flaky")
def flaky() -> type[ModelAPI]:
    return Flaky


# Inspect runs hooks in the order they were registered, so this one runs
# after factobot's, which this module imported first.
@hooks(name="slow_after_flaky_calls", description="Work after each flaky call, in game time.")
class SlowAfterFlakyCalls(Hooks):
    """Takes AFTER_CALL_SECONDS after each successful flaky call, before the
    harness next runs: once a retried call succeeds, that time is the agent's."""

    async def on_model_usage(self, data: ModelUsageData) -> None:
        if data.model_name == "flaky/outage":
            await anyio.sleep(AFTER_CALL_SECONDS)


AFTER_CALL_SECONDS = 2


def test_the_stage_ends_and_scores_when_a_lab_uses_a_machine_made_pack(tmp_path: Path) -> None:
    refused = [fac("fac dev lua game.tick"), fac("fac --socket /tmp/other.sock status")]
    sample = run(tmp_path, itertools.chain(refused, FETCH_A_PACK, idle("Waiting.")), cap_ticks=6000)

    tool_replies = [m.text for m in sample.messages if m.role == "tool"]
    assert tool_replies[0] == "`fac dev` is not available to agents"
    assert tool_replies[1] == "`fac --socket` is not available to agents"
    assert '"inserted":1' in tool_replies[4]

    # The harness saw the milestone and ended the run long before the cap.
    score = stage_score(sample)
    meta = score.metadata or {}
    assert meta["reached"] is True
    ticks = meta["stage_ticks"]
    assert 600 < ticks < 6000
    assert meta["end_tick"] - meta["start_tick"] < 6000
    assert score.value == pytest.approx(RED_SCIENCE.reference_ticks / ticks)
    assert meta["gate"] == {
        "throughput": None,
        "note": "not applied: N for decision 18 is not set yet",
    }


def test_a_stage_not_reached_by_the_cap_scores_half_of_finishing_at_it(tmp_path: Path) -> None:
    # The model only talks; the run ends once the cap has passed.
    sample = run(tmp_path, idle("Thinking it over."), cap_ticks=600)

    score = stage_score(sample)
    meta = score.metadata or {}
    assert meta["reached"] is False
    assert 600 <= meta["end_tick"] - meta["start_tick"] < 600 + OVERRUN_TICKS
    assert score.value == pytest.approx(0.5 * RED_SCIENCE.reference_ticks / 600)


def test_with_a_throughput_gate_the_milestone_alone_does_not_count(tmp_path: Path) -> None:
    # One machine-made pack reaches the lab, far short of 100 a minute for
    # ten minutes: the run goes on past the milestone to the cap, unscored.
    sample = run(
        tmp_path,
        itertools.chain(FETCH_A_PACK, idle("Waiting.")),
        throughput=100,
        cap_ticks=6000,
    )

    score = stage_score(sample)
    meta = score.metadata or {}
    assert meta["stage_ticks"] is not None
    assert 6000 <= meta["end_tick"] - meta["start_tick"] < 6000 + OVERRUN_TICKS
    assert meta["reached"] is False
    assert meta["gate"] == {"throughput": 100, "sustained_at_tick": None}
    assert score.value == pytest.approx(0.5 * RED_SCIENCE.reference_ticks / 6000)


def test_the_game_pauses_while_a_model_call_is_retried_and_resumes_when_it_succeeds(
    tmp_path: Path,
) -> None:
    # At speed 1, so the seconds Inspect waits before each retry (at least
    # 3) would be hundreds of ticks if the game kept running.
    sample = run(tmp_path, get_model("flaky/outage"), speed=1, cap_ticks=300)

    statuses = [json.loads(m.text) for m in sample.messages if m.role == "tool"][:2]
    before, after = (status["result"]["game"]["tick"] for status in statuses)
    score = stage_score(sample)
    meta = score.metadata or {}
    assert meta["outages"] == 1
    assert meta["paused_seconds"] >= 3
    # Between the two statuses the game ran only for the work after the
    # retried call succeeded: not paused then, and not during the retries.
    after_call_ticks = AFTER_CALL_SECONDS * 60
    assert after_call_ticks - 20 <= after - before < after_call_ticks + 60


def test_a_resume_that_fails_is_tried_again_and_counts_as_paused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with start_world(seed=1) as world:
        lua = world.lua
        failures = ["game.tick_paused = false"]

        def hiccup(code: str) -> Any:
            if code in failures:
                failures.remove(code)
                raise OSError("rcon hiccup")
            return lua(code)

        monkeypatch.setattr(world, "lua", hiccup)
        outage = Outage(world)

        async def outage_with_a_failed_resume() -> tuple[int, int, int]:
            await outage.begin()
            with pytest.raises(OSError):
                await outage.end()
            start = world.tick()
            await anyio.sleep(1)
            still_paused = world.tick()
            await outage.end()
            await anyio.sleep(1)
            return start, still_paused, world.tick()

        start, still_paused, resumed = anyio.run(outage_with_a_failed_resume)

    assert still_paused == start
    assert resumed - still_paused >= 30
    assert outage.count == 1
    assert outage.seconds >= 1
