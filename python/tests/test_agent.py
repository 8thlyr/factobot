"""The agent's body: walking, mining, crafting and what it can see, in game time."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from typing import Any

import pytest

from factobot import FactobotError
from factobot.harness import World, start_world

pytestmark = pytest.mark.live

RUNNING_SPEED = 0.15  # tiles per tick
TICKS_PER_ORE = 120  # iron ore mining time 1 s at the character's mining speed 0.5
TICKS_PER_GEAR = 30  # iron-gear-wheel takes 0.5 s

# A flat, empty lab around the origin, so every test builds exactly what it needs.
LAB = """
local s = game.surfaces[1]
local area = {{-96, -96}, {96, 96}}
for _, e in pairs(s.find_entities_filtered{area = area}) do
  if e.type ~= "character" then e.destroy() end
end
local tiles = {}
for x = -96, 95 do
  for y = -96, 95 do tiles[#tiles + 1] = {name = "grass-1", position = {x, y}} end
end
s.set_tiles(tiles)
"""


@pytest.fixture(scope="module")
def lab() -> Iterator[World]:
    with start_world(seed=1, setup=LAB) as world:
        world.pause()
        yield world


@pytest.fixture
def world(lab: World) -> World:
    """The lab with the agent idle at the origin, an empty inventory, and the
    area cleared again of whatever the last test built."""
    lab.lua(
        LAB
        + """
local c = storage.agent.character
for _, job in pairs(storage.agent.jobs) do
  if job.state == "running" then job.state = "cancelled" end
end
storage.agent.body_job = nil
while c.crafting_queue_size > 0 do
  c.cancel_crafting{index = 1, count = c.crafting_queue[1].count}
end
storage.agent.crafts.queued = 0
c.walking_state = {walking = false, direction = defines.direction.north}
c.mining_state = {mining = false}
c.teleport{0, 0}
c.clear_items_inside()
"""
    )
    return lab


def put(world: World, name: str, x: float, y: float, extra: str = "") -> None:
    world.lua(
        f'game.surfaces[1].create_entity{{name="{name}", position={{{x}, {y}}}, '
        f'force="player"{extra}}}'
    )


def give(world: World, name: str, count: int) -> None:
    world.lua(f'storage.agent.character.insert{{name="{name}", count={count}}}')


def job(world: World, job_id: int) -> dict[str, Any]:
    return world.agent.call("job", {"id": job_id})


def run_until_done(world: World, job_id: int, limit: int) -> dict[str, Any]:
    for _ in range(limit // 10):
        world.run_ticks(10)
        state = job(world, job_id)
        if state["state"] != "running":
            return state
    raise AssertionError(f"job {job_id} still running after {limit} ticks: {job(world, job_id)}")


def wall(world: World, x: int, ys: range) -> None:
    for y in ys:
        put(world, "stone-wall", x + 0.5, y + 0.5)


def test_walk_routes_around_a_wall_at_running_speed(world: World) -> None:
    wall(world, 5, range(-10, 10))
    started = world.tick()
    walk = world.agent.call("walk", {"x": 10, "y": 0, "within": 0.5})

    done = run_until_done(world, walk["id"], 1200)

    assert done["state"] == "done"
    x, y = done["position"]["x"], done["position"]["y"]
    assert ((x - 10) ** 2 + y**2) ** 0.5 <= 0.75
    # Straight through would be 10 tiles; around the wall's end is about 22.
    assert 20 < done["distance_walked"] < 26
    walking_ticks = done["ended_tick"] - started
    assert walking_ticks >= done["distance_walked"] / RUNNING_SPEED


def test_walk_on_open_ground_takes_a_short_route(world: World) -> None:
    walk = world.agent.call("walk", {"x": -38.5, "y": -2.5, "within": 0.5})

    done = run_until_done(world, walk["id"], 1200)

    assert done["state"] == "done"
    assert done["distance_walked"] < 38.6 * 1.1


def test_walk_fails_when_nothing_reaches_the_target(world: World) -> None:
    for x in range(8, 13):
        for y in (-2, 2):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    for y in range(-1, 2):
        for x in (8, 12):
            put(world, "stone-wall", x + 0.5, y + 0.5)

    walk = world.agent.call("walk", {"x": 10.5, "y": 0.5, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "no path" in failed["error"]


def test_a_walk_that_gets_boxed_in_fails_as_stuck(world: World) -> None:
    walk = world.agent.call("walk", {"x": 30, "y": 0, "within": 0})
    world.run_ticks(30)
    assert job(world, walk["id"])["state"] == "running"
    here = world.lua("storage.agent.character.position")
    cx, cy = int(here["x"] // 1), int(here["y"] // 1)
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            if max(abs(dx), abs(dy)) == 2:
                put(world, "stone-wall", cx + dx + 0.5, cy + dy + 0.5)

    stuck = run_until_done(world, walk["id"], 600)

    assert stuck["state"] == "failed"
    assert "stuck" in stuck["error"]


def ore_with_agent_at(world: World, gap: float) -> None:
    """An iron ore tile at (20.5, 0.5), the agent east of it with `gap` tiles
    between them, measured to the tile's collision box as the engine does."""
    put(world, "iron-ore", 20.5, 0.5, ", amount=100")
    edge = world.lua(
        "game.surfaces[1].find_entity('iron-ore', {20.5, 0.5}).bounding_box.right_bottom.x"
    )
    world.lua(f"storage.agent.character.teleport{{{edge + gap}, 0.5}}")


def test_mining_takes_real_time_within_resource_reach(world: World) -> None:
    reach = world.agent.call("observe")["reach"]["mine"]
    ore_with_agent_at(world, reach - 0.05)

    started = world.tick()
    mine = world.agent.call("mine", {"x": 20.5, "y": 0.5, "count": 3})
    world.run_to_tick(started + 3 * TICKS_PER_ORE - 10)
    assert job(world, mine["id"])["state"] == "running"
    world.run_to_tick(started + 3 * TICKS_PER_ORE + 10)

    done = job(world, mine["id"])
    assert done["state"] == "done"
    assert done["mined"] == [{"name": "iron-ore", "count": 3}]
    assert world.lua("game.surfaces[1].find_entity('iron-ore', {20.5, 0.5}).amount") == 97


def test_mining_out_of_reach_is_rejected(world: World) -> None:
    reach = world.agent.call("observe")["reach"]["mine"]
    ore_with_agent_at(world, reach + 0.05)

    with pytest.raises(FactobotError) as rejected:
        world.agent.call("mine", {"x": 20.5, "y": 0.5})

    assert rejected.value.code == "rejected"
    assert "tiles away" in str(rejected.value)


def test_crude_oil_cannot_be_mined_by_hand(world: World) -> None:
    world.lua(
        "game.surfaces[1].create_entity{name='crude-oil', position={2.5, 0.5}, amount=300000}"
    )

    with pytest.raises(FactobotError) as rejected:
        world.agent.call("mine", {"x": 2.5, "y": 0.5})

    assert rejected.value.code == "rejected"
    assert world.agent.call("jobs")["running"] == []


def test_a_tree_comes_down_whole(world: World) -> None:
    put(world, "tree-01", 2.5, 0.5)

    mine = world.agent.call("mine", {"x": 2.5, "y": 0.5})
    done = run_until_done(world, mine["id"], 1200)

    assert done["state"] == "done"
    assert [item["name"] for item in done["mined"]] == ["wood"]
    assert world.lua("game.surfaces[1].find_entity('tree-01', {2.5, 0.5}) == nil") is True


def test_walking_cancels_mining_while_crafting_carries_on(world: World) -> None:
    put(world, "iron-ore", 1.5, 0.5, ", amount=100")
    give(world, "iron-plate", 4)
    mine = world.agent.call("mine", {"x": 1.5, "y": 0.5, "count": 50})
    craft = world.agent.call("craft", {"recipe": "iron-gear-wheel", "count": 2})
    world.run_ticks(TICKS_PER_ORE + 5)

    walk = world.agent.call("walk", {"x": -10, "y": 0})
    cancelled = job(world, mine["id"])
    assert cancelled["state"] == "cancelled"
    assert cancelled["mined"] == [{"name": "iron-ore", "count": 1}]

    run_until_done(world, walk["id"], 600)
    assert job(world, craft["id"])["state"] == "done"
    assert world.lua("storage.agent.character.get_item_count('iron-gear-wheel')") == 2


def test_crafts_finish_in_queue_order_at_their_craft_time(world: World) -> None:
    give(world, "iron-plate", 7)
    started = world.tick()
    gears = world.agent.call("craft", {"recipe": "iron-gear-wheel", "count": 2})
    # A belt needs a gear, so a third gear is queued ahead of it.
    belts = world.agent.call("craft", {"recipe": "transport-belt"})

    # Each 0.5 s craft takes 30 ticks plus one between crafts, and a job
    # sees its last craft finish on the next tick.
    gears_done = started + 2 * (TICKS_PER_GEAR + 1) + 1
    world.run_to_tick(gears_done - 1)
    assert job(world, gears["id"])["state"] == "running"
    world.run_to_tick(gears_done)
    assert job(world, gears["id"])["state"] == "done"
    assert job(world, belts["id"])["state"] == "running"
    world.run_to_tick(started + 4 * (TICKS_PER_GEAR + 1) + 2)
    assert job(world, belts["id"])["state"] == "done"
    assert world.lua("storage.agent.character.get_item_count('transport-belt')") == 2


@pytest.mark.parametrize(
    ("recipe", "reason"),
    [
        ("inserter", "not unlocked"),
        ("iron-plate", "needs a machine"),
        ("iron-gear-wheel", "can hand-craft 0"),
    ],
)
def test_crafts_the_rules_forbid_are_rejected(world: World, recipe: str, reason: str) -> None:
    with pytest.raises(FactobotError) as rejected:
        world.agent.call("craft", {"recipe": recipe})

    assert rejected.value.code == "rejected"
    assert reason in str(rejected.value)
    assert world.agent.call("jobs")["running"] == []


def test_the_map_shows_only_explored_chunks(world: World) -> None:
    world.lua(
        "local s = game.surfaces[1] "
        "s.request_to_generate_chunks({2000, 0}, 0) s.force_generate_chunk_requests() "
        "s.create_entity{name='copper-ore', position={2000.5, 0.5}, amount=500}"
    )

    def covers_the_far_ore() -> bool:
        return any(
            p["area"]["left_top"]["x"] <= 2000.5 <= p["area"]["right_bottom"]["x"]
            and p["area"]["left_top"]["y"] <= 0.5 <= p["area"]["right_bottom"]["y"]
            for p in world.agent.call("map")["patches"]
            if p["name"] == "copper-ore"
        )

    assert not covers_the_far_ore()
    # Within two chunks of the agent counts as explored, as for a player.
    world.lua("storage.agent.character.teleport{1960, 0}")
    world.run_ticks(1)
    assert covers_the_far_ore()


def test_cli_wait_returns_the_finished_job(world: World) -> None:
    give(world, "iron-plate", 2)
    env = {**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)}
    fac = os.environ["FACTOBOT_FAC"]
    world.lua("game.tick_paused = false")
    try:
        ran = subprocess.run(
            [fac, "craft", "iron-gear-wheel", "--wait", "30"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        refused = subprocess.run(
            [fac, "craft", "iron-gear-wheel"], env=env, capture_output=True, text=True, timeout=60
        )
    finally:
        world.pause()

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert json.loads(ran.stdout)["result"]["state"] == "done"
    assert refused.returncode != 0
    assert json.loads(refused.stdout)["error"]["code"] == "rejected"
