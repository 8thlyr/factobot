"""The agent's body: walking, mining, crafting and what it can see, in game time."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from factobot import FactobotError
from factobot.harness import World, start_world

pytestmark = pytest.mark.live

RUNNING_SPEED = 0.15  # tiles per tick
TICKS_PER_ORE = 120  # iron ore mining time 1 s at the character's mining speed 0.5
TICKS_PER_GEAR = 30  # iron-gear-wheel takes 0.5 s
MOD_DIR = Path(__file__).resolve().parents[2] / "mod" / "factobot"

# A flat, empty lab around the origin, so every test builds exactly what it needs.
LAB = """
local s = game.surfaces[1]
local area = {{-96, -96}, {96, 96}}
for _, e in pairs(s.find_entities_filtered{area = area}) do
  -- Destroying a rocket silo destroys its rocket with it.
  if e.valid and e.type ~= "character" then e.destroy() end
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
    """The lab with the agent idle at the origin, an empty inventory, nothing
    researched, and the area cleared again of whatever the last test built."""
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
storage.agent.crafts.queue = {}
c.walking_state = {walking = false, direction = defines.direction.north}
c.mining_state = {mining = false}
c.teleport{0, 0}
c.clear_items_inside()
local f = game.forces.player
f.research_queue = {}
for _, tech in pairs(f.technologies) do
  tech.researched = false
  tech.enabled = tech.prototype.enabled
end
f.reset_technology_effects()
f.get_item_production_statistics(game.surfaces[1]).clear()
storage.milestones = nil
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
    # The walls close in the target, not the agent.
    assert "target is enclosed" in failed["error"]
    assert "stone-wall" in failed["error"]


def test_a_walk_to_an_enclosed_target_names_nothing_on_unexplored_map(world: World) -> None:
    # The ring straddles chunk rows 1 and 2; its north wall is in chunk 0,1.
    for x in range(10, 15):
        for y in (62, 66):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    for y in range(63, 66):
        for x in (10, 14):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    assert world.lua("storage.agent.explored['0,2'] ~= nil") is True
    world.lua("storage.agent.explored['0,1'] = nil")

    try:
        walk = world.agent.call("walk", {"x": 12.5, "y": 65.5, "within": 0})
        failed = run_until_done(world, walk["id"], 600)

        assert failed["state"] == "failed"
        assert failed["error"] == "no path: nothing walkable reaches that point"
    finally:
        # Explored again as the start area left it, for the tests after this one.
        world.lua("storage.agent.explored['0,1'] = {x = 0, y = 1}")


def test_a_walk_from_inside_walls_says_the_agent_is_enclosed(world: World) -> None:
    for d in range(-3, 4):
        for x, y in ((d, -3), (d, 3), (-3, d), (3, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)

    walk = world.agent.call("walk", {"x": 20.5, "y": 0.5})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "you are enclosed" in failed["error"]
    # It names a wall to mine on the way out, the one nearest the target.
    assert "stone-wall at 3.5, 0.5" in failed["error"]


def test_a_walk_from_inside_walls_and_water_names_a_wall_to_mine(world: World) -> None:
    # Walls on three sides, a pond two tiles wide on the side facing the target.
    for d in range(-3, 4):
        for x, y in ((d - 1, -3), (d - 1, 3), (-3, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    world.lua(
        "local t = {} for x = 3, 4 do for y = -3, 3 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end game.surfaces[1].set_tiles(t)"
    )

    walk = world.agent.call("walk", {"x": 20.5, "y": 2.5})
    failed = run_until_done(world, walk["id"], 600)

    # The water is nearer the target, but only the wall can be mined.
    assert failed["state"] == "failed"
    assert "you are enclosed" in failed["error"]
    assert failed["error"].endswith("Mine a way out, such as the stone-wall at 2.5, 3.5")

    # Closed in by water alone, there is nothing to mine. The ring is two
    # tiles wide: the character crosses a strip of water one tile wide.
    world.lua(
        "for _, e in pairs(game.surfaces[1].find_entities_filtered{name = 'stone-wall'}) do "
        "e.destroy() end "
        "local t = {} for x = -4, 4 do for y = -4, 4 do "
        "if math.max(math.abs(x), math.abs(y)) >= 3 then "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end end "
        "game.surfaces[1].set_tiles(t)"
    )
    walk = world.agent.call("walk", {"x": 20.5, "y": 2.5})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "Mine a way out" not in failed["error"]
    assert failed["error"].endswith(
        "closed in by things you can't mine, such as the water at 3.5, 2.5"
    )


def test_a_walk_from_inside_walls_to_a_building_outside_says_the_agent_is_enclosed(
    world: World,
) -> None:
    for d in range(-3, 4):
        for x, y in ((d, -3), (d, 3), (-3, d), (3, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    put(world, "stone-furnace", 20, 0)

    walk = world.agent.call("walk", {"x": 20, "y": 0, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    # The walls hold the agent in; the furnace is not what stops it.
    assert "you are enclosed" in failed["error"]
    assert "stone-furnace" not in failed["error"]


def test_a_walk_into_a_building_in_the_agents_own_room_names_the_building(
    world: World,
) -> None:
    for d in range(-4, 5):
        for x, y in ((d, -4), (d, 4), (-4, d), (4, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    put(world, "stone-furnace", 2, 2)

    walk = world.agent.call("walk", {"x": 2, "y": 2, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "target is in stone-furnace at 2, 2" in failed["error"]
    assert "enclosed" not in failed["error"]


def test_a_walk_into_water_in_the_agents_own_room_names_the_water(world: World) -> None:
    for d in range(-3, 4):
        for x, y in ((d, -3), (d, 3), (-3, d), (3, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    world.lua(
        "local t = {} for x = 1, 2 do for y = 1, 2 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end "
        "for x = 10, 11 do for y = 0, 1 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end "
        "game.surfaces[1].set_tiles(t)"
    )

    # Tile 2, 2 touches no free tile of the room, only the pond's other tiles.
    walk = world.agent.call("walk", {"x": 2.5, "y": 2.5, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert failed["error"] == (
        "no path: the target is in water at 2.5, 2.5; walk to a point beside it, "
        "or walk with a larger within"
    )

    # Water outside the walls is still beyond the room.
    walk = world.agent.call("walk", {"x": 10.5, "y": 0.5, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "you are enclosed" in failed["error"]


def test_a_walk_into_a_building_says_so(world: World) -> None:
    put(world, "assembling-machine-1", 10.5, 0.5)

    walk = world.agent.call("walk", {"x": 10.5, "y": 0.5, "within": 0})
    failed = run_until_done(world, walk["id"], 600)

    assert failed["state"] == "failed"
    assert "assembling-machine-1 at 10.5, 0.5" in failed["error"]


def test_a_walk_off_the_explored_map_says_nothing_of_what_blocks_it(world: World) -> None:
    # Chunk 0,-13 lies past the explored start area: a building and a ring
    # of walls there are as unseen to the agent as to a player.
    world.lua(
        """
local s = game.surfaces[1]
s.request_to_generate_chunks({16, -400}, 1)
s.force_generate_chunk_requests()
local area = {{0, -416}, {32, -384}}
for _, e in pairs(s.find_entities_filtered{area = area}) do e.destroy() end
local tiles = {}
for x = 0, 31 do
  for y = -416, -385 do tiles[#tiles + 1] = {name = "grass-1", position = {x, y}} end
end
s.set_tiles(tiles)
"""
    )
    assert world.lua("storage.agent.explored['0,-13'] == nil")
    put(world, "assembling-machine-1", 8.5, -400.5)
    for d in range(-2, 3):
        for x, y in ((20 + d, -402), (20 + d, -398), (18, -400 + d), (22, -400 + d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)

    try:
        for target in ({"x": 8.5, "y": -400.5}, {"x": 20.5, "y": -399.5}):
            walk = world.agent.call("walk", {**target, "within": 0})
            failed = run_until_done(world, walk["id"], 6000)

            assert failed["state"] == "failed"
            assert failed["error"] == "no path: nothing walkable reaches that point"
    finally:
        # The lab's reset clears only around the origin; later tests count
        # buildings across the whole surface.
        world.lua(
            "for _, e in pairs(game.surfaces[1].find_entities_filtered"
            "{area = {{0, -416}, {32, -384}}}) do e.destroy() end"
        )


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


def test_a_walk_ends_beside_a_route_end_it_cannot_stand_on(world: World) -> None:
    # Seed 1's rocks there: the pathfinder ends this route on a tile centre
    # the character can't quite stand on, beside the huge rock it was told to
    # come within 2 tiles of. In the 1-hour speedrun test of 2026-11-03 the
    # walk circled that point for 60 s and was still running.
    for name, x, y in (("huge-rock", 40, -33.625), ("big-rock", 50.0625, -31.0625)):
        world.lua(f'game.surfaces[1].create_entity{{name="{name}", position={{{x}, {y}}}}}')
    world.lua("storage.agent.character.teleport{49.62, -2.42}")

    walk = world.agent.call("walk", {"x": 40, "y": -33.63, "within": 2})
    done = run_until_done(world, walk["id"], 600)

    assert done["state"] == "done"
    assert done["distance_walked"] < 40
    # The route's end is more than `within` from the target (probed: 2.1
    # tiles), so only settling on it ends the walk.
    end = done["position"]
    assert ((end["x"] - 40) ** 2 + (end["y"] + 33.63) ** 2) ** 0.5 > 2
    # It ends beside the rock, close enough to mine it.
    assert world.agent.call("mine", {"x": 40, "y": -33.63})["state"] == "running"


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


def test_a_job_that_takes_the_body_names_the_one_it_stopped(world: World) -> None:
    ore_with_agent_at(world, 1)
    first = world.agent.call("mine", {"x": 20.5, "y": 0.5, "count": 50})
    assert "cut_short" not in first

    second = world.agent.call("mine", {"x": 20.5, "y": 0.5, "count": 50})
    assert second["cut_short"] == {"id": first["id"], "kind": "mine"}
    assert job(world, first["id"])["state"] == "cancelled"

    walk = world.agent.call("walk", {"x": 25, "y": 0.5})
    assert walk["cut_short"] == {"id": second["id"], "kind": "mine"}
    # It keeps saying so when the job is read again, and a job that stopped
    # nothing says nothing.
    world.run_ticks(5)
    assert job(world, walk["id"])["cut_short"] == {"id": second["id"], "kind": "mine"}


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
    assert "place a pumpjack" in str(rejected.value)
    assert "pipe" in str(rejected.value)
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
    # Each job estimates its end from the crafts queued up to its own.
    assert gears["eta_tick"] == gears_done
    estimates = [belts["eta_tick"]]
    world.run_to_tick(started + 40)
    estimates.append(job(world, belts["id"])["eta_tick"])
    assert job(world, gears["id"])["eta_tick"] == gears_done
    world.run_to_tick(gears_done - 1)
    assert job(world, gears["id"])["state"] == "running"
    world.run_to_tick(gears_done)
    assert job(world, gears["id"])["state"] == "done"
    assert "eta_tick" not in job(world, gears["id"])
    assert job(world, belts["id"])["state"] == "running"
    world.run_to_tick(started + 4 * (TICKS_PER_GEAR + 1) + 2)
    belts_done = job(world, belts["id"])
    assert belts_done["state"] == "done"
    assert all(abs(estimate - belts_done["ended_tick"]) <= 1 for estimate in estimates)
    assert world.lua("storage.agent.character.get_item_count('transport-belt')") == 2


def test_a_craft_says_what_it_took_from_the_inventory(world: World) -> None:
    # Two belt crafts need two gears: the carried one goes first, and one
    # more is crafted from two plates, as a player's craft takes them.
    give(world, "iron-gear-wheel", 1)
    give(world, "iron-plate", 5)

    belts = world.agent.call("craft", {"recipe": "transport-belt", "count": 2})

    assert belts["used"] == [
        {"name": "iron-gear-wheel", "count": 1},
        {"name": "iron-plate", "count": 4},
    ]
    assert job(world, belts["id"])["used"] == belts["used"]
    assert world.agent.call("inventory")["inventory"] == [{"name": "iron-plate", "count": 1}]


def test_a_craft_finished_just_before_a_0_2_0_save_still_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The current mod labelled 0.2.0, with storage put in 0.2.0's shape, so
    # loading the save with the real mod runs the migration.
    old_mod = tmp_path / "factobot"
    shutil.copytree(MOD_DIR, old_mod)
    info = json.loads((old_mod / "info.json").read_text())
    (old_mod / "info.json").write_text(json.dumps({**info, "version": "0.2.0"}))
    run_dir = tmp_path / "run"

    monkeypatch.setenv("FACTOBOT_MOD_DIR", os.fspath(old_mod))
    with start_world(seed=1, run_dir=run_dir) as world:
        world.pause()
        give(world, "iron-plate", 6)
        craft = world.agent.call("craft", {"recipe": "iron-gear-wheel", "count": 3})
        # on_tick counts before the tick's crafting, so on the tick the first
        # gear finishes the count taken at the last look is one ahead of the
        # queue. Save then, as 0.2.0 would have: a count, no queue.
        actual = "storage.agent.character.crafting_queue[1].count"
        # The first gear finishes within its craft time; give it twice that.
        for _ in range(2 * TICKS_PER_GEAR):
            if world.lua(actual) != 3:
                break
            world.run_ticks(1)
        assert world.lua(actual) == 2
        assert world.lua("storage.agent.crafts.queue[1].count") == 3
        assert world.lua("storage.agent.crafts.completed") == 0
        world.lua("local crafts = storage.agent.crafts crafts.queued = 3 crafts.queue = nil")
    monkeypatch.setenv("FACTOBOT_MOD_DIR", os.fspath(MOD_DIR))

    with start_world(run_dir=run_dir) as world:
        world.pause()
        assert world.lua("storage.agent.crafts.completed") == 1
        world.run_ticks(3 * (TICKS_PER_GEAR + 1))
        assert job(world, craft["id"])["state"] == "done"
        assert world.lua("storage.agent.character.get_item_count('iron-gear-wheel')") == 3


def test_crafts_lost_with_the_body_end_and_later_crafts_still_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_mod = tmp_path / "factobot"
    shutil.copytree(MOD_DIR, old_mod)
    info = json.loads((old_mod / "info.json").read_text())
    (old_mod / "info.json").write_text(json.dumps({**info, "version": "0.2.0"}))
    run_dir = tmp_path / "run"

    monkeypatch.setenv("FACTOBOT_MOD_DIR", os.fspath(old_mod))
    with start_world(seed=1, run_dir=run_dir) as world:
        world.pause()
        give(world, "iron-plate", 6)
        lost = world.agent.call("craft", {"recipe": "iron-gear-wheel", "count": 3})
        world.lua(
            "local crafts = storage.agent.crafts crafts.queued = 3 crafts.queue = nil "
            "storage.agent.character.destroy()"
        )
    monkeypatch.setenv("FACTOBOT_MOD_DIR", os.fspath(MOD_DIR))

    with start_world(run_dir=run_dir) as world:
        world.pause()
        # None of the lost body's crafts were made.
        assert world.lua("storage.agent.crafts.completed") == 0
        assert job(world, lost["id"])["state"] == "failed"
        give(world, "iron-plate", 2)
        gear = world.agent.call("craft", {"recipe": "iron-gear-wheel"})
        world.run_ticks(TICKS_PER_GEAR + 2)
        assert job(world, gear["id"])["state"] == "done"


@pytest.mark.parametrize(
    ("recipe", "reason"),
    [
        (
            "inserter",
            "electronics unlocks it when you make 10 copper-plate in a machine (smelting)",
        ),
        ("iron-plate", "needs a machine"),
        ("iron-gear-wheel", "can hand-craft 0"),
        ("pumpjack", "research oil-gathering"),
        ("oil-refinery", "oil-processing unlocks it when you extract crude-oil with a pumpjack"),
        ("chemical-plant", "oil-processing unlocks it when you extract crude-oil with a pumpjack"),
        ("plastic-bar", "research plastics"),
        ("sulfur", "research sulfur-processing"),
        ("advanced-circuit", "research advanced-circuit"),
        ("engine-unit", "research engine"),
        ("chemical-science-pack", "research chemical-science-pack"),
        (
            "basic-oil-processing",
            "oil-processing unlocks it when you extract crude-oil with a pumpjack",
        ),
    ],
)
def test_crafts_the_rules_forbid_are_rejected(world: World, recipe: str, reason: str) -> None:
    with pytest.raises(FactobotError) as rejected:
        world.agent.call("craft", {"recipe": recipe})

    assert rejected.value.code == "rejected"
    assert reason in str(rejected.value)
    assert world.agent.call("jobs")["running"] == []


def test_a_locked_recipe_does_not_name_a_technology_turned_off_at_runtime(world: World) -> None:
    assert "research plastics" in rejected(world, "craft", {"recipe": "plastic-bar"})
    world.lua('game.forces.player.technologies["plastics"].enabled = false')

    assert rejected(world, "craft", {"recipe": "plastic-bar"}) == (
        "rejected: plastic-bar is not unlocked yet"
    )


def test_a_locked_recipe_no_technology_unlocks_names_none(world: World) -> None:
    # No technology unlocks the hidden loader recipe.
    assert rejected(world, "craft", {"recipe": "loader"}) == "rejected: loader is not unlocked yet"


def test_water_shows_on_the_map_and_up_close(world: World) -> None:
    world.lua(
        "local t = {} for x = 6, 9 do for y = 0, 3 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end game.surfaces[1].set_tiles(t)"
    )

    water = [p for p in world.agent.call("map")["patches"] if p["name"] == "water"]
    near = [r for r in world.agent.call("observe")["resources"] if r["name"] == "water"]

    # Natural lakes lie outside the lab; the nearest water is the pond.
    assert water[0]["tiles"] == 16
    assert water[0]["nearest"] == {"x": 6.5, "y": 0.5}
    assert "amount" not in water[0]
    assert near == [
        {"name": "water", "tiles": 16, "nearest": {"x": 6.5, "y": 0.5}, "distance": 6.52}
    ]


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


def test_the_map_draws_a_named_patch_row_by_row(world: World) -> None:
    # An L of stone with a one-tile gap in its bottom row, and a far patch.
    # The map's own stone lies outside the lab, farther still.
    for x, y in ((10, 5), (11, 5), (10, 6), (10, 7), (11, 7), (13, 7), (-50, 40)):
        put(world, "stone", x + 0.5, y + 0.5, ", amount=100")

    near, far, *rest = world.agent.call("map", {"resource": "stone"})["patches"]

    assert near["tiles"] == 6
    assert near["rows"] == [
        {"y": 5.5, "x": [[10.5, 11.5]]},
        {"y": 6.5, "x": [[10.5, 10.5]]},
        {"y": 7.5, "x": [[10.5, 11.5], [13.5, 13.5]]},
    ]
    assert far["nearest"] == {"x": -49.5, "y": 40.5}
    assert all(patch["name"] == "stone" and "rows" not in patch for patch in [far, *rest])
    # Seed 1 has no oil on the map it starts with.
    assert "no crude-oil on the explored map" in rejected(world, "map", {"resource": "crude-oil"})


TICKS_PER_DRILLED_ORE = 240  # burner drill mining speed 0.25, iron ore mining time 1 s
TICKS_PER_PLATE = 192  # iron plate 3.2 s in a stone furnace (crafting speed 1)


def count(world: World, item: str) -> int:
    return world.lua(f"storage.agent.character.get_item_count('{item}')")


def rejected(world: World, method: str, params: dict[str, Any]) -> str:
    with pytest.raises(FactobotError) as error:
        world.agent.call(method, params)
    assert error.value.code == "rejected"
    return str(error.value)


def ore_under(world: World, x: float, y: float) -> None:
    """Iron ore on the four tiles under a 2x2 building centred at x, y."""
    for dx in (-0.5, 0.5):
        for dy in (-0.5, 0.5):
            put(world, "iron-ore", x + dx, y + dy, ", amount=500")


def inventory(view: dict[str, Any], name: str) -> list[dict[str, Any]]:
    return next(inv["items"] for inv in view["inventories"] if inv["name"] == name)


def standing_spot(message: str) -> dict[str, float]:
    """The point a reach rejection says the agent could reach the target from."""
    found = re.search(r"you are at (\S+), (\S+); from (\S+), (\S+) you could reach it", message)
    assert found, message
    return {"x": float(found[3]), "y": float(found[4])}


@pytest.mark.parametrize(
    ("method", "params", "setup"),
    [
        ("insert", {"x": 14, "y": 6, "item": "coal", "count": 1}, "stone-furnace"),
        ("insert", {"x": 40, "y": 0, "item": "coal", "count": 1}, None),
        ("place", {"item": "stone-furnace", "x": 14, "y": 6}, None),
        ("mine", {"x": 6.5, "y": -4.5}, "iron-ore"),
    ],
)
def test_a_reach_rejection_says_where_to_stand(
    world: World, method: str, params: dict[str, Any], setup: str | None
) -> None:
    give(world, "coal", 5)
    give(world, "stone-furnace", 1)
    if setup == "stone-furnace":
        put(world, "stone-furnace", 14, 6)
    elif setup == "iron-ore":
        put(world, "iron-ore", 6.5, -4.5, ", amount=100")

    message = rejected(world, method, params)

    assert "you are at 0.0, 0.0" in message
    spot = standing_spot(message)
    # Walking there the usual way, ending within a tile of it, is enough.
    run_until_done(world, world.agent.call("walk", spot)["id"], 1200)
    if setup is None and method == "insert":
        # Nothing stood at the far point; a building there is now in reach.
        put(world, "stone-furnace", 40, 0)
    world.agent.call(method, params)


def test_build_reach_is_measured_to_the_building(world: World) -> None:
    give(world, "assembling-machine-1", 2)

    # A 3x3 machine centred 10.5 tiles away has its near edge 9.3 tiles away.
    placed = world.agent.call("place", {"item": "assembling-machine-1", "x": 10.2, "y": 0.9})
    assert placed["position"] == {"x": 10.5, "y": 0.5}  # snapped to the tile grid
    assert "you can build 10.0" in rejected(
        world, "place", {"item": "assembling-machine-1", "x": -11.5, "y": 0.5}
    )
    assert count(world, "assembling-machine-1") == 1


def test_any_point_on_a_building_in_reach_reaches_it(world: World) -> None:
    give(world, "rocket-silo", 1)
    world.agent.call("place", {"item": "rocket-silo", "x": 13.5, "y": 0.5})

    # The silo's near edge is in reach, so clicking its far side still works.
    for x in (9.5, 17.5):
        assert "rocket-silo has nothing in its output" in rejected(
            world, "take", {"x": x, "y": 0.5}
        )


def test_placement_follows_the_game_rules(world: World) -> None:
    give(world, "burner-mining-drill", 1)
    give(world, "wooden-chest", 2)

    assert "needs something it can mine" in rejected(
        world, "place", {"item": "burner-mining-drill", "x": 5, "y": 0}
    )
    ore_under(world, 5, 0)
    world.agent.call("place", {"item": "burner-mining-drill", "x": 5, "y": 0})
    assert "blocked by burner-mining-drill" in rejected(
        world, "place", {"item": "wooden-chest", "x": 5.5, "y": 0.5}
    )
    assert "standing there" in rejected(world, "place", {"item": "wooden-chest", "x": 0, "y": 0})
    assert count(world, "wooden-chest") == 2


def test_placing_what_already_stands_there_uses_nothing(world: World) -> None:
    give(world, "transport-belt", 3)
    give(world, "underground-belt", 2)
    belt = {"item": "transport-belt", "x": 3.5, "y": 0.5, "direction": "east"}
    tunnel = {"item": "underground-belt", "x": 5.5, "y": 0.5, "direction": "east"}
    first = world.agent.call("place", belt)
    world.agent.call("place", {**tunnel, "belt_type": "output"})
    assert "already_there" not in first

    again = world.agent.call("place", belt)
    tunnel_again = world.agent.call("place", {**tunnel, "belt_type": "output"})

    assert again["already_there"] is True
    assert again["position"] == first["position"]
    assert tunnel_again["already_there"] is True
    assert count(world, "transport-belt") == 2
    assert count(world, "underground-belt") == 1
    assert "rotate" in rejected(world, "place", {**belt, "direction": "north"})
    assert "already stands" in rejected(world, "place", {**tunnel, "belt_type": "input"})
    assert count(world, "transport-belt") == 2
    assert count(world, "underground-belt") == 1
    assert world.lua("game.surfaces[1].count_entities_filtered{name='transport-belt'}") == 1


def directions(world: World, name: str) -> dict[str, int]:
    """How many of a building stand on the map, by direction."""
    found = world.lua(
        f"""(function()
  local by = {{}}
  for _, e in pairs(game.surfaces[1].find_entities_filtered{{name = '{name}'}}) do
    local d = tostring(e.direction)
    by[d] = (by[d] or 0) + 1
  end
  return by
end)()"""
    )
    return found or {}


def test_a_dragged_belt_line_goes_down_as_the_agent_runs_beside_it(world: World) -> None:
    give(world, "transport-belt", 40)
    started = world.tick()

    line = world.agent.call(
        "place_line", {"item": "transport-belt", "x": 0.5, "y": 0.5, "to_x": 30.5, "to_y": 0.5}
    )
    # Only the belts in build reach go down at once; the rest wait for the walk.
    assert line["kind"] == "place_line"
    assert line["state"] == "running"
    assert line["tiles"] == 31
    assert line["direction"] == "east"
    assert line["placed"] == 10
    assert line["next"] == {"x": 10.5, "y": 0.5}

    done = run_until_done(world, line["id"], 600)

    assert done["state"] == "done", done
    assert (done["placed"], done["already_there"]) == (31, 0)
    assert "next" not in done
    assert directions(world, "transport-belt") == {"4": 31}  # defines.direction.east
    assert count(world, "transport-belt") == 9
    # It walked on beside the line to its far end, at running speed: the
    # lane runs 1.5 tiles beside the belts' edge, on the side the agent
    # started on.
    assert done["distance_walked"] > 25
    assert done["ended_tick"] - started >= done["distance_walked"] / RUNNING_SPEED
    x, y = done["position"]["x"], done["position"]["y"]
    assert ((x - 30.5) ** 2 + (y + 1.4) ** 2) ** 0.5 <= 1
    assert "stopped_short" not in done

    # Dragging over the same line again keeps what is there and uses nothing.
    world.lua("storage.agent.character.teleport{0, 0}")
    belts = {"item": "transport-belt", "x": 0.5, "y": 0.5, "to_x": 30.5, "to_y": 0.5}
    again = run_until_done(world, world.agent.call("place_line", belts)["id"], 600)
    assert again["state"] == "done", again
    assert (again["placed"], again["already_there"]) == (0, 31)
    assert count(world, "transport-belt") == 9


def test_a_line_stops_where_the_items_run_out_or_something_is_in_the_way(world: World) -> None:
    # The agent stands on the first tile; it steps off before the pipe goes there.
    world.lua("storage.agent.character.teleport{0.5, 0.5}")
    pipes = {"item": "pipe", "x": 0.5, "y": 0.5, "to_x": 0.5, "to_y": -29.5}
    assert "you have no pipe" in rejected(world, "place_line", pipes)
    assert "you can build 10.0" in rejected(world, "place_line", {**pipes, "y": -40.5})
    with pytest.raises(FactobotError) as crooked:
        world.agent.call("place_line", {**pipes, "to_x": 5.5})
    assert crooked.value.code == "bad_request"
    give(world, "pipe", 12)

    short = run_until_done(world, world.agent.call("place_line", pipes)["id"], 600)

    assert short["state"] == "failed"
    assert short["error"] == "you ran out of pipe; placed 12 of 31; the next goes at 0.5, -11.5"
    assert (short["placed"], short["next"]) == (12, {"x": 0.5, "y": -11.5})
    assert world.lua("game.surfaces[1].count_entities_filtered{name='pipe'}") == 12
    assert world.lua("game.surfaces[1].find_entity('pipe', {0.5, 0.5}) ~= nil") is True

    give(world, "pipe", 30)
    put(world, "tree-01", 0.5, -20.5)
    blocked = run_until_done(world, world.agent.call("place_line", pipes)["id"], 600)

    assert blocked["state"] == "failed"
    assert "can't place pipe at 0.5, -20.5: blocked by tree-01" in blocked["error"]
    assert "placed 21 of 31" in blocked["error"]
    assert (blocked["already_there"], blocked["placed"]) == (12, 9)
    assert count(world, "pipe") == 21


def test_a_line_whose_far_end_cannot_be_reached_says_how_far_short_the_agent_stopped(
    world: World,
) -> None:
    # Walls close in the lane beside the far end, where the job walks to.
    for x in range(2, 7):
        for y in (-4, -1):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    for y in (-3, -2):
        for x in (2, 6):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    give(world, "transport-belt", 5)

    line = world.agent.call(
        "place_line", {"item": "transport-belt", "x": 0.5, "y": 0.5, "to_x": 4.5, "to_y": 0.5}
    )
    done = run_until_done(world, line["id"], 600)

    assert done["state"] == "done", done
    assert done["placed"] == 5
    assert done["stopped_short"].startswith(
        "no path: the end of the walk beside the line is enclosed; "
        "nothing walkable reaches it, blocked by stone-wall"
    ), done
    assert done["stopped_short"].endswith("; you are 4.5 tiles from the last one")


def test_a_finished_line_whose_walk_has_no_path_gives_no_line_advice(world: World) -> None:
    # Every belt is in build reach from the start, so the line is down
    # before the walk beside the far end, here inside a building, finds no path.
    world.lua("storage.agent.character.teleport{0, -1}")
    give(world, "transport-belt", 5)
    put(world, "assembling-machine-1", 4.5, -1.5)

    line = world.agent.call(
        "place_line", {"item": "transport-belt", "x": 0.5, "y": 0.5, "to_x": 4.5, "to_y": 0.5}
    )
    done = run_until_done(world, line["id"], 600)

    assert done["state"] == "done", done
    assert done["placed"] == 5
    assert done["stopped_short"] == (
        "no path: the walk beside the line ends in assembling-machine-1 at 4.5, -1.5; "
        "you are 4.7 tiles from the last one"
    ), done


def test_a_line_whose_walk_has_no_path_says_how_to_change_the_line(world: World) -> None:
    # Off the line: a belt under the agent carries it along.
    world.lua("storage.agent.character.teleport{0, -1}")
    give(world, "transport-belt", 40)
    belts = {"item": "transport-belt", "x": 0.5, "y": 0.5, "to_x": 30.5, "to_y": 0.5}
    # The walk goes to a lane point 2 tiles beside the last belt, on the
    # agent's side (north), here inside a building.
    put(world, "assembling-machine-1", 30.5, -1.5)

    failed = run_until_done(world, world.agent.call("place_line", belts)["id"], 600)

    assert failed["state"] == "failed"
    assert failed["error"] == (
        "no path: the walk beside the line ends in assembling-machine-1 at 30.5, -1.5; "
        "clear it, or end the line short of it; placed 10 of 31; the next goes at 10.5, 0.5"
    )
    assert (failed["placed"], failed["next"]) == (10, {"x": 10.5, "y": 0.5})

    # Walls all round the lane point.
    world.lua("game.surfaces[1].find_entity('assembling-machine-1', {30.5, -1.5}).destroy()")
    for x in range(29, 32):
        for y in range(-3, 0):
            if (x, y) != (30, -2):
                put(world, "stone-wall", x + 0.5, y + 0.5)

    failed = run_until_done(world, world.agent.call("place_line", belts)["id"], 600)

    assert failed["state"] == "failed"
    assert failed["error"] == (
        "no path: the end of the walk beside the line is enclosed; nothing walkable reaches it, "
        "blocked by stone-wall at 29.5, -1.5; placed 10 of 31; the next goes at 10.5, 0.5"
    )


def test_poles_go_down_with_a_spacing_up_to_the_far_end(world: World) -> None:
    give(world, "small-electric-pole", 10)

    done = cli(
        world,
        "place",
        "small-electric-pole",
        "0.5,2.5",
        "--to",
        "40.5,2.5",
        "--spacing",
        "7",
    )["result"]
    done = run_until_done(world, done["id"], 900)

    assert done["state"] == "done", done
    assert done["tiles"] == 7
    xs = world.lua(
        "(function() local xs = {} for _, e in pairs(game.surfaces[1].find_entities_filtered"
        "{name = 'small-electric-pole'}) do xs[#xs + 1] = e.position.x end "
        "table.sort(xs) return xs end)()"
    )
    assert xs == [0.5, 7.5, 14.5, 21.5, 28.5, 35.5, 40.5]
    assert count(world, "small-electric-pole") == 3


def test_a_line_of_furnaces_that_does_not_fit_its_length_stops_short(world: World) -> None:
    give(world, "stone-furnace", 10)

    job = world.agent.call(
        "place_line", {"item": "stone-furnace", "x": 0, "y": 3, "to_x": 5, "to_y": 3}
    )
    done = run_until_done(world, job["id"], 900)

    assert done["state"] == "done", done
    assert (done["tiles"], done["placed"]) == (3, 3)
    xs = world.lua(
        "(function() local xs = {} for _, e in pairs(game.surfaces[1].find_entities_filtered"
        "{name = 'stone-furnace'}) do xs[#xs + 1] = e.position.x end "
        "table.sort(xs) return xs end)()"
    )
    assert xs == [0, 2, 4]


def test_placing_a_building_overlapping_its_twin_is_blocked(world: World) -> None:
    give(world, "assembling-machine-1", 2)
    world.agent.call("place", {"item": "assembling-machine-1", "x": 4.5, "y": 0.5})

    error = rejected(world, "place", {"item": "assembling-machine-1", "x": 5.5, "y": 0.5})

    assert "blocked by assembling-machine-1" in error
    assert count(world, "assembling-machine-1") == 1
    assert world.lua("game.surfaces[1].count_entities_filtered{name='assembling-machine-1'}") == 1


def test_placing_a_building_that_shuts_the_agent_in_says_so(world: World) -> None:
    # A one-tile corridor along y 0, between two rows of walls from x -5 to
    # 4, closed by a wall at its west end and open at its east end.
    for x in range(-5, 5):
        for y in (-1, 1):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    put(world, "stone-wall", -4.5, 0.5)
    world.lua("storage.agent.character.teleport{0.5, 0.5}")
    give(world, "small-electric-pole", 2)

    # A pole just past the corridor's end leaves a diagonal step between it
    # and each row's last wall, which the pathfinder takes.
    past_the_end = world.agent.call("place", {"item": "small-electric-pole", "x": 5.5, "y": 0.5})
    assert "enclosed" not in past_the_end
    out = run_until_done(world, world.agent.call("walk", {"x": 10.5, "y": 0.5})["id"], 600)
    assert out["state"] == "done"

    # A pole across the corridor, as in the speedrun test of 2026-11-03.
    world.lua("storage.agent.character.teleport{0.5, 0.5}")
    across = world.agent.call("place", {"item": "small-electric-pole", "x": 3.5, "y": 0.5})

    assert across["enclosed"] == (
        "you are enclosed: no walkable route leaves your position now (about 7 tiles of room); "
        "mine this small-electric-pole, or another building around you, to get out"
    )
    shut_in = run_until_done(world, world.agent.call("walk", {"x": 10.5, "y": 0.5})["id"], 600)
    assert "you are enclosed" in shut_in["error"]


def test_a_furnace_smelts_what_the_agent_puts_in(world: World) -> None:
    give(world, "stone-furnace", 1)
    give(world, "coal", 2)
    give(world, "iron-ore", 5)
    give(world, "iron-plate", 1)
    world.agent.call("place", {"item": "stone-furnace", "x": 3, "y": 0})

    world.agent.call("insert", {"x": 3, "y": 0, "item": "coal"})
    world.agent.call("insert", {"x": 3, "y": 0, "item": "iron-ore"})
    assert "doesn't take iron-plate" in rejected(
        world, "insert", {"x": 3, "y": 0, "item": "iron-plate"}
    )
    assert count(world, "coal") == count(world, "iron-ore") == 0
    world.run_ticks(2 * TICKS_PER_PLATE + 20)

    took = world.agent.call("take", {"x": 3, "y": 0})

    # Without an item named, take empties the output and leaves the fuel.
    assert took["taken"] == [{"name": "iron-plate", "count": 2}]
    assert inventory(took["entity"], "fuel") == [{"name": "coal", "count": 1}]
    assert count(world, "iron-plate") == 3
    # With nothing in the output, the rejection says when the next plate is done.
    message = rejected(world, "take", {"x": 3, "y": 0})
    assert "iron-plate" in message
    [ticks] = [int(word) for word in message.split() if word.isdigit()]
    assert 0 < ticks <= TICKS_PER_PLATE
    world.run_ticks(ticks + 1)
    assert world.agent.call("take", {"x": 3, "y": 0})["taken"] == [
        {"name": "iron-plate", "count": 1}
    ]


def test_observe_shows_belt_runs_machine_status_and_no_scenery(world: World) -> None:
    # Six runs of ten belts carrying items east, and one belt on its own.
    for y in range(-7, -1):
        for x in range(-5, 5):
            put(world, "transport-belt", x + 0.5, y + 0.5, ", direction=defines.direction.east")
    put(world, "transport-belt", 0.5, 5.5, ", direction=defines.direction.north")
    put(world, "stone-furnace", 4, 3)
    put(world, "stone-furnace", -4, 3)
    world.lua("game.surfaces[1].find_entity('stone-furnace', {-4, 3}).insert{name='coal', count=1}")
    put(world, "burner-inserter", 6.5, 5.5, ", direction=defines.direction.west")
    put(world, "tree-08-stump", -2.5, 6.5)

    entities = world.agent.call("observe")["entities"]

    runs = [e for e in entities if e["type"] == "transport-belt" and "from" in e]
    assert len(runs) == 6
    assert {
        "name": "transport-belt",
        "type": "transport-belt",
        "direction": "east",
        "from": {"x": -4.5, "y": -1.5},
        "to": {"x": 4.5, "y": -1.5},
        "tiles": 10,
        "fill": 0,
    } in runs
    assert {
        "name": "transport-belt",
        "type": "transport-belt",
        "direction": "north",
        "position": {"x": 0.5, "y": 5.5},
        "fill": 0,
    } in entities
    status = {(e["position"]["x"], e["name"]): e.get("status") for e in entities if "position" in e}
    assert status[(4, "stone-furnace")] == "no_fuel"
    assert status[(-4, "stone-furnace")] == "no_ingredients"
    assert next(e for e in entities if e["name"] == "burner-inserter")["direction"] == "west"
    assert all(e["type"] != "corpse" for e in entities)
    assert all("distance" not in e for e in entities)
    # 60 belt tiles count as 6 entries against the cap of 50.
    assert len(entities) == 10
    assert world.agent.call("observe")["entities_not_shown"] == 0


def on_lane(world: World, name: str, x: float, y: float, line: int, item: str, count: int) -> None:
    """Put items spaced evenly along one transport line of a belt, underground or splitter."""
    assert world.lua(
        f"local line = game.surfaces[1].find_entity('{name}', {{{x}, {y}}})"
        f".get_transport_line({line}) "
        f"for i = 1, {count} do "
        f"if not line.insert_at(line.line_length * (i - 0.5) / {count}, {{name = '{item}'}}) "
        "then return false end end return true"
    )


def east(world: World, name: str, x: float, y: float, extra: str = "") -> None:
    put(world, name, x, y, ", direction=defines.direction.east" + extra)


def test_inspect_and_observe_show_what_lies_on_belts(world: World) -> None:
    # A run of three belts moving east, a lone empty one, an underground
    # entrance and a splitter, with plates on some of their lanes.
    for x in (2.5, 3.5, 4.5):
        east(world, "transport-belt", x, 0.5)
    east(world, "transport-belt", 2.5, 4.5)
    east(world, "underground-belt", 6.5, 0.5, ", type='input'")
    east(world, "splitter", 3.5, -3)
    on_lane(world, "transport-belt", 2.5, 0.5, 1, "iron-plate", 2)
    on_lane(world, "transport-belt", 2.5, 0.5, 2, "copper-plate", 1)
    on_lane(world, "transport-belt", 4.5, 0.5, 1, "iron-plate", 1)
    on_lane(world, "underground-belt", 6.5, 0.5, 2, "coal", 1)
    on_lane(world, "splitter", 3.5, -3, 1, "iron-plate", 1)
    on_lane(world, "splitter", 3.5, -3, 4, "copper-plate", 1)
    # Line 1 is the lane on the left of the way items travel: north of an
    # eastward belt.
    assert world.lua(
        "game.surfaces[1].find_entity('transport-belt', {2.5, 0.5})"
        ".get_transport_line(1).get_line_item_position(0.5).y < 0.5"
    )

    def lanes(x: float, y: float) -> dict[str, Any]:
        return world.agent.call("inspect", {"x": x, "y": y})["lanes"]

    assert lanes(2.5, 0.5) == {
        "left": [{"name": "iron-plate", "count": 2}],
        "right": [{"name": "copper-plate", "count": 1}],
    }
    assert lanes(2.5, 4.5) == {"left": [], "right": []}
    assert lanes(6.5, 0.5) == {"left": [], "right": [{"name": "coal", "count": 1}]}
    # A splitter's two belts add up per side.
    assert lanes(3.5, -3) == {
        "left": [{"name": "iron-plate", "count": 1}],
        "right": [{"name": "copper-plate", "count": 1}],
    }

    entities = world.agent.call("observe")["entities"]

    def entry(key: str, x: float, y: float) -> dict[str, Any]:
        return next(e for e in entities if e.get(key) == {"x": x, "y": y})

    # A run sums its tiles per lane; an empty belt says nothing.
    run = entry("from", 2.5, 0.5)
    assert run["tiles"] == 3
    # 4 items where 3 tiles hold 24.
    assert run["fill"] == pytest.approx(4 / 24, abs=0.005)
    assert run["lanes"] == {
        "left": [{"name": "iron-plate", "count": 3}],
        "right": [{"name": "copper-plate", "count": 1}],
    }
    assert "lanes" not in entry("position", 2.5, 4.5)
    assert entry("position", 6.5, 0.5)["lanes"] == {
        "left": [],
        "right": [{"name": "coal", "count": 1}],
    }
    assert entry("position", 3.5, -3)["lanes"] == {
        "left": [{"name": "iron-plate", "count": 1}],
        "right": [{"name": "copper-plate", "count": 1}],
    }


def facing(world: World, name: str, x: float, y: float, direction: str, extra: str = "") -> None:
    put(world, name, x, y, f", direction=defines.direction.{direction}" + extra)


def lanes_at(world: World, x: float, y: float) -> dict[str, Any]:
    return world.agent.call("inspect", {"x": x, "y": y})["lanes"]


def fuel(world: World, name: str, x: float, y: float) -> None:
    world.lua(
        f"game.surfaces[1].find_entity('{name}', {{{x}, {y}}}).insert{{name='coal', count=5}}"
    )


def test_an_inserter_drops_onto_the_far_lane_and_takes_from_the_near_one(world: World) -> None:
    # Four inserters facing north, each taking plates from a chest and
    # dropping onto a belt south of it that runs east, west, south (away)
    # and north (toward it).
    world.lua("storage.agent.character.teleport{2, -3}")
    give(world, "burner-inserter", 6)
    cases = [(-6.5, "east", "right"), (-3.5, "west", "left"), (-0.5, "south", "right")]
    cases.append((2.5, "north", "right"))
    for x, direction, _ in cases:
        put(world, "wooden-chest", x, -0.5)
        world.lua(
            f"game.surfaces[1].find_entity('wooden-chest', {{{x}, -0.5}})"
            ".insert{name='iron-plate', count=2}"
        )
        facing(world, "transport-belt", x, 1.5, direction)
    for x, _, lane in cases:
        placed = world.agent.call("place", {"item": "burner-inserter", "x": x, "y": 0.5})
        assert placed["drops_into"] == {
            "name": "transport-belt",
            "position": {"x": x, "y": 1.5},
            "lane": lane,
        }
        fuel(world, "burner-inserter", x, 0.5)
    world.run_ticks(300)
    for x, _, lane in cases:
        other = "left" if lane == "right" else "right"
        assert lanes_at(world, x, 1.5) == {lane: [{"name": "iron-plate", "count": 2}], other: []}

    # Taking from a belt that crosses in front of it, it takes the near lane
    # first (copper here); from one running away from it, the left lane (iron).
    east(world, "transport-belt", 6.5, 0.5)
    facing(world, "transport-belt", 9.5, 0.5, "north")
    picks = [(6.5, "right", "copper-plate"), (9.5, "left", "iron-plate")]
    for x, lane, _ in picks:
        on_lane(world, "transport-belt", x, 0.5, 1, "iron-plate", 2)
        on_lane(world, "transport-belt", x, 0.5, 2, "copper-plate", 2)
        put(world, "wooden-chest", x, 2.5)
        picking = world.agent.call("place", {"item": "burner-inserter", "x": x, "y": 1.5})
        assert picking["picks_from"]["lane"] == lane
        fuel(world, "burner-inserter", x, 1.5)
    for _ in range(40):
        world.run_ticks(5)
        if all(items_in(world, "wooden-chest", x, 2.5, "chest") for x, _, _ in picks):
            break
    # Each chest holds only what its inserter took first: one a swing ahead
    # of the other may have taken a second from the same lane.
    for x, _, first in picks:
        chest = world.agent.call("inspect", {"x": x, "y": 2.5})
        assert {item["name"] for item in inventory(chest, "chest")} == {first}


def test_a_drill_drops_onto_the_near_lane(world: World) -> None:
    for x in range(-8, 8):
        for y in range(-5, -1):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    put(world, "electric-energy-interface", 8, -1)
    put(world, "medium-electric-pole", 6.5, -1.5)
    give(world, "burner-mining-drill", 2)
    give(world, "electric-mining-drill", 1)
    # Facing north onto a belt crossing in front (near lane: south), a belt
    # running toward a burner drill, and one running away from an electric
    # drill.
    east(world, "transport-belt", -5.5, -5.5)
    facing(world, "transport-belt", -1.5, -5.5, "south")
    facing(world, "transport-belt", 4.5, -5.5, "north")
    cases = [
        ("burner-mining-drill", -5, -4, -5.5, "right"),
        ("burner-mining-drill", -1, -4, -1.5, "left"),
        ("electric-mining-drill", 4.5, -3.5, 4.5, "right"),
    ]
    for item, x, y, belt_x, lane in cases:
        placed = world.agent.call("place", {"item": item, "x": x, "y": y})
        assert placed["drops_into"] == {
            "name": "transport-belt",
            "position": {"x": belt_x, "y": -5.5},
            "lane": lane,
        }
        if item == "burner-mining-drill":
            fuel(world, item, x, y)
    world.run_ticks(600)
    for _, _, _, belt_x, lane in cases:
        on_belt = lanes_at(world, belt_x, -5.5)
        assert on_belt[lane] and on_belt[lane][0]["name"] == "iron-ore"
        assert on_belt["left" if lane == "right" else "right"] == []


def curve(world: World, x: float, y: float, turns: str = "left") -> None:
    """A belt at x, y running east with nothing behind it, fed from the north
    so it turns left (inner lane left, outer sides west and south) or from the
    south so it turns right (inner lane right, outer sides west and north).
    Either way it leads out east."""
    east(world, "transport-belt", x, y)
    if turns == "left":
        facing(world, "transport-belt", x, y - 1, "south")
    else:
        facing(world, "transport-belt", x, y + 1, "north")
    assert world.agent.call("inspect", {"x": x, "y": y})["turns"] == turns


def test_an_inserter_on_a_curve_drops_onto_the_far_lane_and_takes_from_the_near_one(
    world: World,
) -> None:
    world.lua("storage.agent.character.teleport{0, -3}")
    give(world, "burner-inserter", 4)
    # Dropping from the outer side south of a curve fills its inner lane;
    # dropping from the end it leads to fills the outer lane.
    drops = [(-6.5, 1.5, "south", -6.5, 2.5, "left"), (-1.5, 0.5, "east", -0.5, 0.5, "right")]
    for x, y, direction, chest_x, chest_y, lane in drops:
        belt_x = x if direction == "south" else x - 1
        curve(world, belt_x, 0.5)
        put(world, "wooden-chest", chest_x, chest_y)
        world.lua(
            f"game.surfaces[1].find_entity('wooden-chest', {{{chest_x}, {chest_y}}})"
            ".insert{name='iron-plate', count=2}"
        )
        placed = world.agent.call(
            "place", {"item": "burner-inserter", "x": x, "y": y, "direction": direction}
        )
        assert placed["drops_into"] == {
            "name": "transport-belt",
            "position": {"x": belt_x, "y": 0.5},
            "lane": lane,
        }
        fuel(world, "burner-inserter", x, y)
    world.run_ticks(300)
    assert lanes_at(world, -6.5, 0.5) == {"left": [{"name": "iron-plate", "count": 2}], "right": []}
    assert lanes_at(world, -2.5, 0.5) == {"left": [], "right": [{"name": "iron-plate", "count": 2}]}

    # Taking from the outer side it takes the outer lane first (copper);
    # from the end the curve leads to, the inner lane (iron).
    picks = [(2.5, 1.5, "north", 2.5, 2.5, "right", "copper-plate")]
    picks.append((7.5, 0.5, "west", 8.5, 0.5, "left", "iron-plate"))
    for x, y, direction, chest_x, chest_y, lane, _ in picks:
        belt_x = x if direction == "north" else x - 1
        curve(world, belt_x, 0.5)
        on_lane(world, "transport-belt", belt_x, 0.5, 1, "iron-plate", 2)
        on_lane(world, "transport-belt", belt_x, 0.5, 2, "copper-plate", 2)
        put(world, "wooden-chest", chest_x, chest_y)
        picking = world.agent.call(
            "place", {"item": "burner-inserter", "x": x, "y": y, "direction": direction}
        )
        assert picking["picks_from"]["lane"] == lane
        fuel(world, "burner-inserter", x, y)
    for _ in range(40):
        world.run_ticks(5)
        if all(items_in(world, "wooden-chest", cx, cy, "chest") for _, _, _, cx, cy, _, _ in picks):
            break
    # Each chest holds only what its inserter took first: one a swing ahead
    # of the other may have taken a second from the same lane.
    for _, _, _, chest_x, chest_y, _, first in picks:
        chest = world.agent.call("inspect", {"x": chest_x, "y": chest_y})
        assert {item["name"] for item in inventory(chest, "chest")} == {first}


@pytest.mark.parametrize("turns", ["left", "right"])
def test_a_long_handed_inserter_over_a_curves_feeder_works_it_as_an_end(
    world: World, turns: str
) -> None:
    # Reaching over the belt that feeds a turn, from the north for a left
    # turn and from the south for a right one, a long-handed inserter stands
    # at the end the curve comes in from: it drops onto the outer lane and
    # takes the inner lane first, as from the end the curve leads to. The
    # right turn's layout is the left one's mirrored across y 0.5.
    def y(north: float) -> float:
        return north if turns == "left" else 1 - north

    drop_facing, pick_facing = ("north", "south") if turns == "left" else ("south", "north")
    inner, outer = turns, "right" if turns == "left" else "left"
    put(world, "electric-energy-interface", 5, y(-4))
    put(world, "medium-electric-pole", 5.5, y(-1.5))
    world.lua(f"storage.agent.character.teleport{{5.5, {y(-7)}}}")
    give(world, "long-handed-inserter", 2)
    curve(world, 3.5, 0.5, turns)
    put(world, "wooden-chest", 3.5, y(-3.5))
    world.lua(
        f"game.surfaces[1].find_entity('wooden-chest', {{3.5, {y(-3.5)}}})"
        ".insert{name='iron-plate', count=2}"
    )
    placed = world.agent.call(
        "place",
        {"item": "long-handed-inserter", "x": 3.5, "y": y(-1.5), "direction": drop_facing},
    )
    assert placed["drops_into"] == {
        "name": "transport-belt",
        "position": {"x": 3.5, "y": 0.5},
        "lane": outer,
    }

    # Iron on the left lane, copper on the right.
    curve(world, 7.5, 0.5, turns)
    on_lane(world, "transport-belt", 7.5, 0.5, 1, "iron-plate", 2)
    on_lane(world, "transport-belt", 7.5, 0.5, 2, "copper-plate", 2)
    put(world, "wooden-chest", 7.5, y(-3.5))
    picking = world.agent.call(
        "place",
        {"item": "long-handed-inserter", "x": 7.5, "y": y(-1.5), "direction": pick_facing},
    )
    assert picking["picks_from"]["lane"] == inner

    for _ in range(60):
        world.run_ticks(5)
        if items_in(world, "wooden-chest", 7.5, y(-3.5), "chest"):
            break
    chest = world.agent.call("inspect", {"x": 7.5, "y": y(-3.5)})
    first = "iron-plate" if inner == "left" else "copper-plate"
    assert inventory(chest, "chest") == [{"name": first, "count": 1}]
    world.run_ticks(300)
    assert lanes_at(world, 3.5, 0.5) == {outer: [{"name": "iron-plate", "count": 2}], inner: []}


def test_an_inserter_takes_the_near_lane_of_an_underground_belt_or_splitter(
    world: World,
) -> None:
    world.lua("storage.agent.character.teleport{0, -4}")
    give(world, "burner-inserter", 4)
    # An underground entrance and exit and a splitter running east, with
    # iron on their left lanes and copper on their right.
    east(world, "underground-belt", -4.5, 0.5, ", type='input'")
    east(world, "underground-belt", -1.5, 0.5, ", type='output'")
    east(world, "splitter", 3.5, 0)
    for name, x, y, lines in (
        ("underground-belt", -4.5, 0.5, (1, 2)),
        ("underground-belt", -1.5, 0.5, (1, 2)),
        ("splitter", 3.5, 0, (1, 2, 3, 4)),
    ):
        for line in lines:
            item = "iron-plate" if line % 2 else "copper-plate"
            on_lane(world, name, x, y, line, item, 2)
    # Inserters north of the entrance and of the splitter's north half, and
    # south of the exit and of the splitter's south half, each dropping into
    # a chest beyond it.
    picks = [
        (-4.5, -0.5, "south", -1.5, "underground-belt", -4.5, 0.5, "left", "iron-plate"),
        (-1.5, 1.5, "north", 2.5, "underground-belt", -1.5, 0.5, "right", "copper-plate"),
        (3.5, -1.5, "south", -2.5, "splitter", 3.5, 0, "left", "iron-plate"),
        (3.5, 1.5, "north", 2.5, "splitter", 3.5, 0, "right", "copper-plate"),
    ]
    for x, y, direction, chest_y, name, from_x, from_y, lane, _ in picks:
        put(world, "wooden-chest", x, chest_y)
        picking = world.agent.call(
            "place", {"item": "burner-inserter", "x": x, "y": y, "direction": direction}
        )
        assert picking["picks_from"] == {
            "name": name,
            "position": {"x": from_x, "y": from_y},
            "lane": lane,
        }
        fuel(world, "burner-inserter", x, y)
    for _ in range(40):
        world.run_ticks(5)
        if all(items_in(world, "wooden-chest", p[0], p[3], "chest") for p in picks):
            break
    # Each chest holds only what its inserter took first: one a swing ahead
    # of the others may have taken a second from the same lane.
    for x, _, _, chest_y, *_, first in picks:
        chest = world.agent.call("inspect", {"x": x, "y": chest_y})
        assert {item["name"] for item in inventory(chest, "chest")} == {first}


def test_a_drill_on_a_curve_fills_the_outer_lane_from_its_side(world: World) -> None:
    for x in range(-8, 10):
        for y in range(-8, -1):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    put(world, "electric-energy-interface", -1, 0)
    put(world, "medium-electric-pole", -1.5, -2.5)
    world.lua("storage.agent.character.teleport{1, -1}")
    give(world, "electric-mining-drill", 2)
    give(world, "burner-mining-drill", 1)
    # An electric drill beside a curve's outer side fills the outer lane. At
    # the end the curve leads to, an electric drill's drop point is on the
    # centre line, so it fills the inner lane, while a burner drill facing
    # west drops just north of the line, onto the left lane: the outer lane
    # of a right turn.
    cases = [
        ("electric-mining-drill", -5.5, -3.5, "north", -5.5, "left", "right"),
        ("electric-mining-drill", 2.5, -5.5, "west", 0.5, "left", "left"),
        ("burner-mining-drill", 8, -6, "west", 6.5, "right", "left"),
    ]
    for item, x, y, direction, belt_x, turns, lane in cases:
        curve(world, belt_x, -5.5, turns)
        placed = world.agent.call("place", {"item": item, "x": x, "y": y, "direction": direction})
        assert placed["drops_into"] == {
            "name": "transport-belt",
            "position": {"x": belt_x, "y": -5.5},
            "lane": lane,
        }
        if item == "burner-mining-drill":
            fuel(world, item, x, y)
    world.run_ticks(600)
    for *_, belt_x, _, lane in cases:
        on_belt = lanes_at(world, belt_x, -5.5)
        assert on_belt[lane] and on_belt[lane][0]["name"] == "iron-ore"
        assert on_belt["left" if lane == "right" else "right"] == []


def test_a_placed_belt_says_whether_it_sideloads_curves_or_continues(world: World) -> None:
    world.lua("storage.agent.character.teleport{2, -3}")
    give(world, "transport-belt", 12)
    for x in (0.5, 1.5, 2.5, 3.5):
        east(world, "transport-belt", x, 0.5)

    def place(x: float, y: float, direction: str) -> dict[str, Any]:
        return world.agent.call(
            "place", {"item": "transport-belt", "x": x, "y": y, "direction": direction}
        )

    # Into the side of a belt with a belt behind it: both lanes go onto the
    # near lane of that belt.
    north_side = place(1.5, -0.5, "south")
    where = {"name": "transport-belt", "position": {"x": 1.5, "y": 0.5}}
    assert north_side["sideloads"] == {**where, "lane": "left"}
    assert place(2.5, 1.5, "north")["sideloads"]["lane"] == "right"
    on_lane(world, "transport-belt", 1.5, -0.5, 1, "iron-plate", 1)
    on_lane(world, "transport-belt", 1.5, -0.5, 2, "copper-plate", 1)
    world.run_ticks(120)
    assert lanes_at(world, 3.5, 0.5) == {
        "left": [{"name": "copper-plate", "count": 1}, {"name": "iron-plate", "count": 1}],
        "right": [],
    }

    # Into the side of a belt's first tile, with nothing behind it: that tile
    # turns into a curve and carries both lanes on round it.
    for x in (0.5, 1.5, 2.5):
        east(world, "transport-belt", x, 4.5)
    curved = place(0.5, 3.5, "south")
    assert curved["curves"] == {"name": "transport-belt", "position": {"x": 0.5, "y": 4.5}}
    assert world.agent.call("inspect", {"x": 0.5, "y": 4.5})["turns"] == "left"
    on_lane(world, "transport-belt", 0.5, 3.5, 1, "iron-plate", 1)
    on_lane(world, "transport-belt", 0.5, 3.5, 2, "copper-plate", 1)
    world.run_ticks(120)
    assert lanes_at(world, 2.5, 4.5) == {
        "left": [{"name": "iron-plate", "count": 1}],
        "right": [{"name": "copper-plate", "count": 1}],
    }
    # A belt behind it straightens the tile, continuing it end on.
    behind = place(-0.5, 4.5, "east")
    assert behind["continues"] == {"name": "transport-belt", "position": {"x": 0.5, "y": 4.5}}
    assert "turns" not in world.agent.call("inspect", {"x": 0.5, "y": 4.5})
    # Two feeders into a first tile from both sides: the first curves it
    # until the second goes down, which straightens it and sideloads.
    for x in (-3.5, -2.5, -1.5):
        east(world, "transport-belt", x, -6.5)
    assert "curves" in place(-3.5, -7.5, "south")
    assert place(-3.5, -5.5, "north")["sideloads"]["lane"] == "right"
    assert "turns" not in world.agent.call("inspect", {"x": -3.5, "y": -6.5})

    # Into the side of an underground entrance only the lane over its belt
    # half gets on; the lane over the tunnel half is blocked.
    east(world, "underground-belt", 6.5, 0.5, ", type='input'")
    into_tunnel = place(6.5, -0.5, "south")
    assert into_tunnel["sideloads"] == {
        "name": "underground-belt",
        "position": {"x": 6.5, "y": 0.5},
        "lane": "left",
        "blocked_lane": "left",
    }
    on_lane(world, "transport-belt", 6.5, -0.5, 1, "iron-plate", 1)
    on_lane(world, "transport-belt", 6.5, -0.5, 2, "copper-plate", 1)
    world.run_ticks(120)
    assert lanes_at(world, 6.5, 0.5) == {
        "left": [{"name": "copper-plate", "count": 1}],
        "right": [],
    }
    assert lanes_at(world, 6.5, -0.5) == {"left": [{"name": "iron-plate", "count": 1}], "right": []}

    # Into the side of an underground exit the tunnel half is the one behind
    # it, so the other lane is the blocked one.
    east(world, "underground-belt", 6.5, 4.5, ", type='output'")
    out_of_tunnel = place(6.5, 3.5, "south")
    assert out_of_tunnel["sideloads"] == {
        "name": "underground-belt",
        "position": {"x": 6.5, "y": 4.5},
        "lane": "left",
        "blocked_lane": "right",
    }
    on_lane(world, "transport-belt", 6.5, 3.5, 1, "iron-plate", 1)
    on_lane(world, "transport-belt", 6.5, 3.5, 2, "copper-plate", 1)
    world.run_ticks(120)
    assert lanes_at(world, 6.5, 4.5) == {"left": [{"name": "iron-plate", "count": 1}], "right": []}
    assert lanes_at(world, 6.5, 3.5) == {
        "left": [],
        "right": [{"name": "copper-plate", "count": 1}],
    }

    # Turning a belt to face another's side says the same.
    for x in (8.5, 9.5, 10.5):
        east(world, "transport-belt", x, 0.5)
    east(world, "transport-belt", 9.5, -0.5)
    turned = world.agent.call("rotate", {"x": 9.5, "y": -0.5})
    assert turned["direction"] == "south"
    assert turned["sideloads"] == {
        "name": "transport-belt",
        "position": {"x": 9.5, "y": 0.5},
        "lane": "left",
    }


def test_a_placed_underground_exit_says_whether_it_sideloads_curves_or_continues(
    world: World,
) -> None:
    world.lua("storage.agent.character.teleport{6, 4}")
    give(world, "underground-belt", 3)
    for y in (0.5, 4.5, 8.5):
        for x in (1.5, 2.5, 3.5):
            east(world, "transport-belt", x, y)

    def exit_at(x: float, y: float, direction: str) -> dict[str, Any]:
        placed = world.agent.call(
            "place",
            {
                "item": "underground-belt",
                "x": x,
                "y": y,
                "direction": direction,
                "belt_type": "output",
            },
        )
        # Iron on the exit's left lane, copper on its right.
        on_lane(world, "underground-belt", x, y, 1, "iron-plate", 1)
        on_lane(world, "underground-belt", x, y, 2, "copper-plate", 1)
        return placed

    iron = [{"name": "iron-plate", "count": 1}]
    copper = [{"name": "copper-plate", "count": 1}]
    # End on, each lane stays on its side.
    continued = exit_at(0.5, 0.5, "east")
    assert continued["continues"] == {"name": "transport-belt", "position": {"x": 1.5, "y": 0.5}}
    # Into the side of a belt with a belt behind it, both lanes go onto the
    # near lane.
    sideloaded = exit_at(2.5, 3.5, "south")
    assert sideloaded["sideloads"] == {
        "name": "transport-belt",
        "position": {"x": 2.5, "y": 4.5},
        "lane": "left",
    }
    # Into the side of a belt's first tile, that tile turns into a curve and
    # carries both lanes on round it.
    curved = exit_at(1.5, 7.5, "south")
    assert curved["curves"] == {"name": "transport-belt", "position": {"x": 1.5, "y": 8.5}}
    assert world.agent.call("inspect", {"x": 1.5, "y": 8.5})["turns"] == "left"

    world.run_ticks(120)
    assert lanes_at(world, 3.5, 0.5) == {"left": iron, "right": copper}
    assert lanes_at(world, 3.5, 4.5) == {"left": copper + iron, "right": []}
    assert lanes_at(world, 3.5, 8.5) == {"left": iron, "right": copper}


def test_mixed_lanes_show_in_observe_and_place_warns_of_them(world: World) -> None:
    world.lua("storage.agent.character.teleport{0, -3}")
    put(world, "electric-energy-interface", -9, 3)
    put(world, "medium-electric-pole", -7.5, 1.5)
    put(world, "medium-electric-pole", 0.5, 4.5)
    put(world, "medium-electric-pole", 7.5, 3.5)
    for x in range(-8, 8):
        east(world, "transport-belt", x + 0.5, 0.5)
    # Iron plates on the right (south) lane of the belt.
    for x in (-7.5, -6.5, 6.5, 7.5):
        on_lane(world, "transport-belt", x, 0.5, 2, "iron-plate", 1)
    for x in range(2, 7):
        for y in range(0, 5):
            put(world, "stone", x + 0.5, y + 0.5, ", amount=1000")
    for x in range(-5, 0):
        for y in range(0, 5):
            put(world, "iron-ore" if x < -2 else "stone", x + 0.5, y + 0.5, ", amount=1000")
    for name, x, y in (("copper-plate", -5.5, -1.5), ("iron-plate", -3.5, -1.5)):
        put(world, "wooden-chest", x, y)
        world.lua(
            f"game.surfaces[1].find_entity('wooden-chest', {{{x}, {y}}})"
            f".insert{{name='{name}', count=10}}"
        )
    put(world, "wooden-chest", 6.5, 2.5)
    world.lua(
        "game.surfaces[1].find_entity('wooden-chest', {6.5, 2.5})"
        ".insert{name='copper-plate', count=10}"
    )
    give(world, "electric-mining-drill", 2)
    give(world, "inserter", 3)

    def place(item: str, x: float, y: float, direction: str) -> dict[str, Any]:
        return world.agent.call("place", {"item": item, "x": x, "y": y, "direction": direction})

    single_file = (
        ": a lane moves in single file, so an item that no machine along it takes"
        " stops at the belt's end and holds up the lane behind it"
    )
    stone = place("electric-mining-drill", 4.5, 2.5, "north")
    assert stone["warnings"] == [
        "it drops stone onto the right lane of the transport-belt at 4.5, 0.5,"
        " which already carries iron-plate" + single_file
    ]
    both = place("electric-mining-drill", -2.5, 2.5, "north")
    assert both["warnings"] == [
        "it mines iron-ore and stone here and drops them all onto the right lane"
        " of the transport-belt at -2.5, 0.5" + single_file
    ]
    copper = place("inserter", -5.5, -0.5, "north")
    assert copper["warnings"][0].startswith(
        "it drops copper-plate onto the right lane of the transport-belt at -5.5, 0.5,"
        " which already carries iron-plate"
    )
    # The same item on its lane, or another item on an empty lane, is fine.
    assert "warnings" not in place("inserter", -3.5, -0.5, "north")
    assert "warnings" not in place("inserter", 6.5, 1.5, "south")

    world.run_ticks(600)
    run = next(
        e
        for e in world.agent.call("observe", {"radius": 12})["entities"]
        if e.get("from") == {"x": -7.5, "y": 0.5}
    )
    names = {side: {entry["name"] for entry in items} for side, items in run["lanes"].items()}
    assert names["left"] == {"copper-plate"}
    assert {"iron-plate", "stone", "copper-plate", "iron-ore"} <= names["right"]


def test_an_inserter_taking_from_an_assembler_warns_of_a_lane_its_product_would_mix_on(
    world: World,
) -> None:
    put(world, "electric-energy-interface", 5, -6)
    put(world, "medium-electric-pole", 2.5, -3.5)
    world.lua("storage.agent.character.teleport{5, -1.5}")
    for x in range(-4, 4):
        east(world, "transport-belt", x + 0.5, -0.5)
    on_lane(world, "transport-belt", -2.5, -0.5, 2, "copper-plate", 1)
    put(world, "assembling-machine-1", 0.5, -3.5)
    world.lua(
        "local m = game.surfaces[1].find_entity('assembling-machine-1', {0.5, -3.5}) "
        "m.set_recipe('iron-gear-wheel') m.insert{name = 'iron-plate', count = 10}"
    )
    give(world, "inserter", 1)

    placed = world.agent.call(
        "place", {"item": "inserter", "x": 0.5, "y": -1.5, "direction": "north"}
    )
    assert placed["picks_from"]["name"] == "assembling-machine-1"
    assert placed["warnings"][0].startswith(
        "it drops iron-gear-wheel onto the right lane of the transport-belt at 0.5, -0.5,"
        " which already carries copper-plate"
    )
    # The machine's gears do land on that lane, behind the copper.
    world.run_ticks(600)
    run = next(
        e
        for e in world.agent.call("observe")["entities"]
        if e.get("from") == {"x": -3.5, "y": -0.5}
    )
    names = {side: {entry["name"] for entry in items} for side, items in run["lanes"].items()}
    assert names == {"left": set(), "right": {"copper-plate", "iron-gear-wheel"}}


def test_the_mixed_lane_warning_sees_only_belts_within_32_tiles(world: World) -> None:
    # From the agent at 0, -3 a belt tile 31.5 tiles east or west along y 0.5
    # is 31.69 tiles away, in sight; one at 32.5 is 32.69 tiles away.
    world.lua("storage.agent.character.teleport{0, -3}")
    for x in range(-40, 40):
        east(world, "transport-belt", x + 0.5, 0.5)
    for x in (32.5, -32.5):
        on_lane(world, "transport-belt", x, 0.5, 2, "iron-plate", 1)
    for x in (-1.5, 0.5, 2.5):
        put(world, "wooden-chest", x, -1.5)
        world.lua(
            f"game.surfaces[1].find_entity('wooden-chest', {{{x}, -1.5}})"
            ".insert{name='copper-plate', count=10}"
        )
    give(world, "inserter", 3)

    def place(x: float) -> dict[str, Any]:
        return world.agent.call(
            "place", {"item": "inserter", "x": x, "y": -0.5, "direction": "north"}
        )

    def clear(x: float) -> None:
        world.lua(
            f"game.surfaces[1].find_entity('transport-belt', {{{x}, 0.5}})"
            ".get_transport_line(2).clear()"
        )

    assert "warnings" not in place(-1.5)
    # A tile nearer, downstream or upstream, the lane is in sight.
    for at, x in ((31.5, 0.5), (-31.5, 2.5)):
        on_lane(world, "transport-belt", at, 0.5, 2, "iron-plate", 1)
        assert place(x)["warnings"][0].startswith(
            f"it drops copper-plate onto the right lane of the transport-belt at {x}, 0.5,"
            " which already carries iron-plate"
        )
        clear(at)


def test_the_mixed_lane_warning_stops_at_a_splitter(world: World) -> None:
    world.lua("storage.agent.character.teleport{0, -3}")
    # A splitter feeding a belt from behind, with copper plate on the left
    # lane of its other (north) output, line 5.
    east(world, "splitter", 3.5, 0)
    for x in (4.5, 5.5, 6.5):
        east(world, "transport-belt", x, 0.5)
        east(world, "transport-belt", x, -0.5)
    on_lane(world, "splitter", 3.5, 0, 5, "copper-plate", 1)
    put(world, "wooden-chest", 5.5, 2.5)
    world.lua(
        "game.surfaces[1].find_entity('wooden-chest', {5.5, 2.5})"
        ".insert{name='iron-plate', count=10}"
    )
    give(world, "inserter", 1)

    # The inserter drops iron onto the left lane of the south belt, where
    # the splitter's north output never goes: no warning.
    placed = world.agent.call(
        "place", {"item": "inserter", "x": 5.5, "y": 1.5, "direction": "south"}
    )
    assert placed["drops_into"]["lane"] == "left"
    assert "warnings" not in placed
    world.run_ticks(120)
    assert lanes_at(world, 6.5, -0.5)["left"] == [{"name": "copper-plate", "count": 1}]
    assert all(lanes_at(world, x, 0.5)["left"] == [] for x in (4.5, 5.5, 6.5))


def test_take_picks_items_off_a_belt_in_reach(world: World) -> None:
    east(world, "transport-belt", 3.5, 0.5)
    east(world, "underground-belt", 4.5, 0.5, ", type='input'")
    east(world, "transport-belt", 11.5, 0.5)
    east(world, "splitter", 3.5, 3)
    on_lane(world, "transport-belt", 3.5, 0.5, 1, "iron-plate", 3)
    on_lane(world, "transport-belt", 3.5, 0.5, 2, "copper-plate", 2)
    on_lane(world, "underground-belt", 4.5, 0.5, 1, "coal", 1)
    on_lane(world, "underground-belt", 4.5, 0.5, 3, "coal", 1)
    # A splitter has eight lines; items on its later ones are taken too.
    on_lane(world, "splitter", 3.5, 3, 4, "copper-plate", 1)
    on_lane(world, "splitter", 3.5, 3, 8, "iron-plate", 1)
    on_lane(world, "transport-belt", 11.5, 0.5, 1, "iron-plate", 2)

    # A full inventory takes nothing and leaves the plates on the belt.
    world.lua(
        "local c = storage.agent.character "
        "while c.insert{name = 'iron-plate', count = 100} > 0 do end"
    )
    assert "your inventory is full" in rejected(world, "take", {"x": 3.5, "y": 0.5})
    world.lua("storage.agent.character.clear_items_inside()")

    # One item, up to a count, from whichever lane has it.
    took = world.agent.call("take", {"x": 3.5, "y": 0.5, "item": "iron-plate", "count": 2})
    assert took["taken"] == [{"name": "iron-plate", "count": 2}]
    assert took["entity"]["lanes"] == {
        "left": [{"name": "iron-plate", "count": 1}],
        "right": [{"name": "copper-plate", "count": 2}],
    }
    assert count(world, "iron-plate") == 2
    # With no item, everything on the tile.
    took = world.agent.call("take", {"x": 3.5, "y": 0.5})
    assert took["taken"] == [
        {"name": "copper-plate", "count": 2},
        {"name": "iron-plate", "count": 1},
    ]
    assert took["entity"]["lanes"] == {"left": [], "right": []}
    assert count(world, "iron-plate") == 3
    assert count(world, "copper-plate") == 2
    assert "transport-belt has nothing on it" in rejected(world, "take", {"x": 3.5, "y": 0.5})
    assert "has no coal on it" in rejected(world, "take", {"x": 3.5, "y": 0.5, "item": "coal"})
    assert world.agent.call("take", {"x": 4.5, "y": 0.5})["taken"] == [{"name": "coal", "count": 2}]
    took = world.agent.call("take", {"x": 3.5, "y": 3})
    assert took["taken"] == [
        {"name": "copper-plate", "count": 1},
        {"name": "iron-plate", "count": 1},
    ]
    assert took["entity"]["lanes"] == {"left": [], "right": []}
    assert count(world, "iron-plate") == 4
    assert count(world, "copper-plate") == 3

    # Out of reach: its box edge is over 10 tiles away. The plates stay.
    assert "you can reach 10.0" in rejected(world, "take", {"x": 11.5, "y": 0.5})
    plates = world.lua(
        "game.surfaces[1].find_entity('transport-belt', {11.5, 0.5})"
        ".get_transport_line(1).get_item_count('iron-plate')"
    )
    assert plates == 2
    assert count(world, "iron-plate") == 4


def test_a_drill_feeds_the_furnace_it_faces(world: World) -> None:
    give(world, "burner-mining-drill", 1)
    give(world, "stone-furnace", 1)
    give(world, "coal", 10)
    ore_under(world, 5, 0)
    world.agent.call("place", {"item": "burner-mining-drill", "x": 5, "y": 0, "direction": "east"})
    world.agent.call("place", {"item": "stone-furnace", "x": 7, "y": 0})
    world.agent.call("insert", {"x": 5, "y": 0, "item": "coal", "count": 5})
    world.agent.call("insert", {"x": 7, "y": 0, "item": "coal", "count": 5})

    # Each ore reaches the furnace as it is mined; the second plate is done
    # one smelt after the second ore.
    world.run_ticks(2 * TICKS_PER_DRILLED_ORE + TICKS_PER_PLATE + 30)

    drill = world.agent.call("inspect", {"x": 5, "y": 0})
    assert drill["drops_into"] == {"name": "stone-furnace", "position": {"x": 7, "y": 0}}
    assert drill["status"] == "working"
    furnace = world.agent.call("inspect", {"x": 7, "y": 0})
    assert inventory(furnace, "crafter_output") == [{"name": "iron-plate", "count": 2}]
    # Turned to face south, it drops onto the ground instead.
    turned = world.agent.call("rotate", {"x": 5, "y": 0})
    assert turned["direction"] == "south"
    assert "drops_into" not in turned


def test_an_idle_drill_or_inserter_still_shows_where_it_drops(world: World) -> None:
    for x in range(-5, 5):
        for y in range(-5, 5):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    # Unpowered and unfuelled: the engine has no drop target for any of them yet.
    put(world, "electric-mining-drill", 0.5, 0.5, ", direction=defines.direction.east")
    put(world, "wooden-chest", 2.5, 0.5)
    put(world, "burner-mining-drill", 0, -3, ", direction=defines.direction.east")
    put(world, "stone-furnace", 2, -3)
    put(world, "inserter", -3.5, 3.5)
    put(world, "transport-belt", -3.5, 4.5)
    put(world, "burner-mining-drill", -3, -3, ", direction=defines.direction.west")
    assert world.lua("game.surfaces[1].find_entity('inserter', {-3.5, 3.5}).drop_target") is None

    def drops(x: float, y: float) -> dict[str, Any]:
        view = world.agent.call("inspect", {"x": x, "y": y})
        return {key: view[key] for key in ("drops_into", "drops_at") if key in view}

    assert drops(0.5, 0.5) == {
        "drops_into": {"name": "wooden-chest", "position": {"x": 2.5, "y": 0.5}}
    }
    assert drops(0, -3) == {"drops_into": {"name": "stone-furnace", "position": {"x": 2, "y": -3}}}
    # A belt running toward the inserter takes its items on the right lane.
    assert drops(-3.5, 3.5) == {
        "drops_into": {"name": "transport-belt", "position": {"x": -3.5, "y": 4.5}, "lane": "right"}
    }
    # Nothing in front of it: the ore lands on the ground there.
    assert list(drops(-3, -3)) == ["drops_at"]


def test_an_inserter_picks_up_from_the_side_it_faces(world: World) -> None:
    give(world, "burner-inserter", 1)
    give(world, "wooden-chest", 2)
    give(world, "coal", 1)
    give(world, "iron-plate", 2)
    world.agent.call("place", {"item": "wooden-chest", "x": 3.5, "y": -0.5})
    placed = world.agent.call("place", {"item": "burner-inserter", "x": 3.5, "y": 0.5})
    world.agent.call("place", {"item": "wooden-chest", "x": 3.5, "y": 1.5})
    world.agent.call("insert", {"x": 3.5, "y": 0.5, "item": "coal"})
    world.agent.call("insert", {"x": 3.5, "y": -0.5, "item": "iron-plate"})

    world.run_ticks(300)

    # Facing north, it takes from the chest north of it and drops south.
    assert placed["direction"] == "north"
    assert inventory(world.agent.call("inspect", {"x": 3.5, "y": -0.5}), "chest") == []
    south = world.agent.call("inspect", {"x": 3.5, "y": 1.5})
    assert inventory(south, "chest") == [{"name": "iron-plate", "count": 2}]


def stacks(world: World, inventory: str) -> list[dict[str, Any]]:
    """Every stack in an inventory, with the health and ammo it carries."""
    found = world.lua(
        f"""(function()
  local inv = {inventory}
  local out = {{}}
  for i = 1, #inv do
    local s = inv[i]
    if s.valid_for_read then
      out[#out + 1] = {{name = s.name, count = s.count, health = s.health,
        ammo = s.type == "ammo" and s.ammo or nil}}
    end
  end
  return out
end)()"""
    )
    return found or []  # an empty Lua table comes back as {}


def rounds(held: list[dict[str, Any]]) -> int:
    """Bullets in the magazines: the top one of a stack may be part used."""
    mags = [s for s in held if s["name"] == "firearm-magazine"]
    return sum((s["count"] - 1) * 10 + s["ammo"] for s in mags)


def test_moved_items_keep_their_health_and_ammo(world: World) -> None:
    give(world, "wooden-chest", 1)
    world.lua('storage.agent.character.insert{name="stone-furnace", count=2, health=0.5}')
    world.lua('storage.agent.character.insert{name="firearm-magazine", count=5, ammo=3}')
    world.agent.call("place", {"item": "wooden-chest", "x": 3.5, "y": 0.5})
    chest = (
        "game.surfaces[1].find_entity('wooden-chest', {3.5, 0.5})"
        ".get_inventory(defines.inventory.chest)"
    )
    agent = "storage.agent.character.get_main_inventory()"

    world.agent.call("insert", {"x": 3.5, "y": 0.5, "item": "stone-furnace", "count": 1})
    world.agent.call("insert", {"x": 3.5, "y": 0.5, "item": "firearm-magazine", "count": 2})

    in_chest = stacks(world, chest)
    assert [s for s in in_chest if s["name"] == "stone-furnace"] == [
        {"name": "stone-furnace", "count": 1, "health": 0.5}
    ]
    assert sum(s["count"] for s in in_chest if s["name"] == "firearm-magazine") == 2
    assert rounds(in_chest) + rounds(stacks(world, agent)) == 43
    assert [s for s in stacks(world, agent) if s["name"] == "stone-furnace"] == [
        {"name": "stone-furnace", "count": 1, "health": 0.5}
    ]

    world.agent.call("take", {"x": 3.5, "y": 0.5, "item": "stone-furnace"})
    world.agent.call("take", {"x": 3.5, "y": 0.5})

    assert stacks(world, chest) == []
    furnaces = [s for s in stacks(world, agent) if s["name"] == "stone-furnace"]
    assert sum(s["count"] for s in furnaces) == 2
    assert {s["health"] for s in furnaces} == {0.5}
    assert rounds(stacks(world, agent)) == 43


def test_equipped_gun_and_armor_stay_on_the_agent(world: World) -> None:
    give(world, "wooden-chest", 1)
    world.lua(
        """local c = storage.agent.character
c.get_inventory(defines.inventory.character_guns).insert{name = "pistol"}
c.get_inventory(defines.inventory.character_ammo).insert{name = "firearm-magazine", count = 2}
c.get_inventory(defines.inventory.character_armor).insert{name = "modular-armor"}
c.grid.put{name = "solar-panel-equipment"}"""
    )
    world.agent.call("place", {"item": "wooden-chest", "x": 3.5, "y": 0.5})
    chest = (
        "game.surfaces[1].find_entity('wooden-chest', {3.5, 0.5})"
        ".get_inventory(defines.inventory.chest)"
    )
    slot = "storage.agent.character.get_inventory(defines.inventory.character_{})"

    for item in ("pistol", "modular-armor"):
        assert f"your {item} is equipped" in rejected(
            world, "insert", {"x": 3.5, "y": 0.5, "item": item}
        )
    # A spare pistol in the main inventory goes in; the equipped one doesn't.
    world.lua('storage.agent.character.get_main_inventory().insert{name = "pistol"}')
    assert world.agent.call("insert", {"x": 3.5, "y": 0.5, "item": "pistol"})["inserted"] == 1
    assert "equipped" in rejected(world, "insert", {"x": 3.5, "y": 0.5, "item": "pistol"})
    # Ammo is carried, not equipped.
    world.agent.call("insert", {"x": 3.5, "y": 0.5, "item": "firearm-magazine"})

    assert stacks(world, slot.format("guns")) == [{"name": "pistol", "count": 1, "health": 1}]
    assert stacks(world, slot.format("ammo")) == []
    assert stacks(world, slot.format("armor")) == [
        {"name": "modular-armor", "count": 1, "health": 1}
    ]
    assert world.lua("#storage.agent.character.grid.equipment") == 1
    assert stacks(world, chest) == [
        {"name": "pistol", "count": 1, "health": 1},
        {"name": "firearm-magazine", "count": 2, "health": 1, "ammo": 10},
    ]


@pytest.mark.parametrize(
    ("method", "extra", "building"),
    [
        ("insert", {"item": "coal"}, "burner-inserter"),
        ("take", {}, "burner-inserter"),
        ("rotate", {}, "burner-inserter"),
        ("mine", {}, "burner-inserter"),
        ("set_recipe", {"recipe": "iron-gear-wheel"}, "assembling-machine-1"),
    ],
)
def test_using_a_building_needs_it_in_reach_and_yours(
    world: World, method: str, extra: dict[str, Any], building: str
) -> None:
    give(world, "coal", 5)
    # Clicked 11.5 tiles away, its box edge over 10.3 tiles away: past the
    # 10-tile reach.
    put(world, building, 11.5, 0.5)
    world.lua(
        f'game.surfaces[1].create_entity{{name="{building}", position={{3.5, 0.5}}, force="enemy"}}'
    )

    def at(x: float, y: float) -> dict[str, Any]:
        return {"x": x, "y": y, **extra}

    assert "you can reach 10.0" in rejected(world, method, at(11.5, 0.5))
    assert "that point is 40.00 tiles away" in rejected(world, method, at(40, 0))
    if method == "mine":
        assert "can't be mined by hand" in rejected(world, method, at(3.5, 0.5))
        assert "nothing to mine" in rejected(world, method, at(5.5, 5.5))
    else:
        assert f"{building} is not yours" in rejected(world, method, at(3.5, 0.5))
        assert "no building at" in rejected(world, method, at(5.5, 5.5))
    assert count(world, "coal") == 5
    assert world.agent.call("jobs")["running"] == []
    assert world.lua(f"game.surfaces[1].count_entities_filtered{{name='{building}'}}") == 2
    if method == "set_recipe":
        # Neither machine was given the recipe.
        assert (
            world.lua(
                "(function() for _, e in pairs(game.surfaces[1].find_entities_filtered"
                "{name = 'assembling-machine-1'}) do if e.get_recipe() then return true end end "
                "return false end)()"
            )
            is False
        )


def test_a_pole_shows_what_its_network_asks_for_and_can_give(world: World) -> None:
    # One 60 kW solar panel in full daylight under an assembler that wants more.
    put(world, "solar-panel", 0.5, -6.5)
    put(world, "small-electric-pole", 2.5, -4.5)
    put(world, "assembling-machine-1", 4.5, -2.5)
    put(world, "small-electric-pole", 20.5, 0.5)
    world.lua(
        "local m = game.surfaces[1].find_entity('assembling-machine-1', {4.5, -2.5}) "
        "m.set_recipe('iron-gear-wheel') m.insert{name = 'iron-plate', count = 100}"
    )
    world.lua("game.surfaces[1].always_day = true")
    try:
        world.run_ticks(120)
        pole = world.agent.call("inspect", {"x": 2.5, "y": -4.5})
        machine = world.agent.call("inspect", {"x": 4.5, "y": -2.5})
        lone = world.agent.call("inspect", {"x": 20.5, "y": 0.5})
    finally:
        world.lua("game.surfaces[1].always_day = false")

    assert machine["status"] == "low_power"
    power = pole["power"]
    assert power["capacity_kw"] == 60
    assert power["demand_kw"] > 75  # the assembler's 75 kW and its drain
    assert power["satisfaction"] == pytest.approx(60 / power["demand_kw"], abs=0.01)
    # A machine on the network shows the same, as the pole above it would.
    assert machine["power"] == power
    # A pole with nothing on it: no demand, so no share of it met.
    assert lone["power"] == {"demand_kw": 0, "capacity_kw": 0}


def hud_after(world: World, method: str = "inventory", params: Any = None) -> dict[str, Any]:
    """The HUD of a fresh call, with the silence since the last one and the
    warnings already given forgotten."""
    world.lua("storage.agent.last_call_tick = game.tick storage.agent.hud_shown = nil")
    world.agent.call(method, params)
    assert world.agent.hud is not None
    return world.agent.hud


def test_every_answer_shows_the_clock_free_slots_and_research(world: World) -> None:
    give(world, "iron-plate", 150)
    hud = hud_after(world)
    seconds = world.tick() // 60
    assert hud == {
        "time": f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}",
        "free_slots": 78,
        "research": "none",
    }
    # A rejected call shows it too.
    world.agent.hud = None
    with pytest.raises(FactobotError):
        world.agent.call("take", {"x": 3.5, "y": 0.5})
    assert world.agent.hud == hud


def test_the_hud_warns_when_the_inventory_is_about_to_fill(world: World) -> None:
    give(world, "wood", 100 * 71)
    assert "warnings" not in hud_after(world)
    give(world, "coal", 1)
    (warning,) = hud_after(world)["warnings"]
    assert warning.startswith("only 8 of 80 inventory slots are free")

    # Said once, it is held back while it stays true, for 20 s of game time.
    world.lua("storage.agent.last_call_tick = game.tick")
    world.agent.call("inventory")
    assert world.agent.hud is not None
    assert "warnings" not in world.agent.hud
    assert world.agent.hud["warnings_still_true"] == 1
    world.run_ticks(20 * 60)
    world.agent.call("inventory")
    assert world.agent.hud["warnings"] == [warning]
    assert "warnings_still_true" not in world.agent.hud


def test_the_hud_says_when_the_agent_stands_on_a_belt(world: World) -> None:
    put(world, "transport-belt", 3.5, 0.5, ", direction=defines.direction.east")
    assert "warnings" not in hud_after(world)
    world.lua("storage.agent.character.teleport{3.5, 0.5}")
    (warning,) = hud_after(world)["warnings"]
    assert warning.startswith("you are standing on a transport-belt: it carries you along")


def test_place_says_when_no_pole_reaches_a_steam_engine(world: World) -> None:
    give(world, "steam-engine", 2)
    put(world, "small-electric-pole", 8.5, 0.5)

    far = world.agent.call("place", {"item": "steam-engine", "x": 3.5, "y": -6.5})
    near = world.agent.call("place", {"item": "steam-engine", "x": 8.5, "y": 4.5})

    assert far["warnings"] == [
        "no electric pole reaches it yet: until one does, the power it makes goes nowhere"
    ]
    assert "warnings" not in near


def test_the_hud_says_how_long_the_agent_was_silent(world: World) -> None:
    # The lab is paused, so the last command's tick is moved back instead.
    world.lua("storage.agent.last_call_tick = game.tick - (3 * 3600 - 1)")
    world.agent.call("inventory")
    assert world.agent.hud is not None and "warnings" not in world.agent.hud
    world.lua("storage.agent.last_call_tick = game.tick - 4.5 * 3600")
    world.agent.call("inventory")
    assert world.agent.hud is not None
    (warning,) = world.agent.hud["warnings"]
    assert warning.startswith("4 minutes of game time passed since your last command")


def test_the_hud_warns_when_research_stands_still(world: World) -> None:
    world.lua(
        "local f = game.forces.player "
        "f.technologies['automation-science-pack'].researched = true "
        "f.add_research('automation')"
    )
    world.run_ticks(60)
    world.lua("storage.agent.research_seen.tick = game.tick - 3 * 3600")
    # No lab yet: nothing a player would call stalled.
    hud = hud_after(world)
    assert hud["research"] == "automation 0%"
    assert "warnings" not in hud

    # A lab anywhere, here out of view so its plug icon stays out of the HUD.
    put(world, "lab", 45.5, 0.5)
    (warning,) = hud_after(world)["warnings"]
    assert warning.startswith("research has not moved for 3 minutes")

    # Progress counts as moving, and an empty queue with a lab is said.
    world.lua("game.forces.player.research_progress = 0.5")
    world.run_ticks(60)
    hud = hud_after(world)
    assert hud["research"] == "automation 50%"
    assert "warnings" not in hud
    world.lua("game.forces.player.research_queue = {}")
    assert hud_after(world)["warnings"] == ["no research is queued: the labs are idle"]


def test_the_hud_warns_of_low_power_on_a_network_in_view(world: World) -> None:
    # The 60 kW panel and the hungry assembler of the test above, 40 tiles off.
    put(world, "solar-panel", 40.5, -6.5)
    put(world, "small-electric-pole", 42.5, -4.5)
    put(world, "assembling-machine-1", 44.5, -2.5)
    world.lua(
        "local m = game.surfaces[1].find_entity('assembling-machine-1', {44.5, -2.5}) "
        "m.set_recipe('iron-gear-wheel') m.insert{name = 'iron-plate', count = 100}"
    )
    world.lua("game.surfaces[1].always_day = true")
    try:
        world.run_ticks(120)
        far = hud_after(world)
        world.lua("storage.agent.character.teleport{20, 0}")
        (warning,) = hud_after(world)["warnings"]
    finally:
        world.lua("game.surfaces[1].always_day = false")

    assert "warnings" not in far
    assert warning.startswith("low power on the network of the pole at 42.5, -4.5")
    assert "generators give 60 kW" in warning

    # At night the panel gives nothing: the network has no running generator.
    world.lua("game.surfaces[1].daytime = 0.5")
    world.run_ticks(120)
    night = hud_after(world)["warnings"]
    assert any(
        w.startswith("no power on the network of the pole at 42.5, -4.5: its machines ask for")
        for w in night
    )
    assert not any(w.startswith("low power") for w in night)


def test_the_hud_counts_the_warning_icons_in_view(world: World) -> None:
    # Two inserters no pole reaches and a burner drill on ore with no fuel.
    put(world, "inserter", 8.5, 0.5)
    put(world, "inserter", 5.5, 0.5)
    for x in (9.5, 10.5):
        for y in (5.5, 6.5):
            put(world, "iron-ore", x, y, ", amount=100")
    put(world, "burner-mining-drill", 10, 6)

    assert hud_after(world)["warnings"] == [
        "machines in view show a warning icon: 2 not_plugged_in_electric_network "
        "(nearest: inserter at 5.5, 0.5); 1 no_fuel (nearest: burner-mining-drill at 10, 6); "
        "`fac observe --problems` lists them"
    ]
    world.lua("storage.agent.character.teleport{60, 0}")
    assert "warnings" not in hud_after(world)


def test_a_machine_shows_which_pipe_is_which(world: World) -> None:
    # A chemical plant making sulfur, facing east: water goes in at its
    # north-east port and petroleum at its south-east one. One pipe is laid.
    world.lua(
        "game.forces.player.technologies['sulfur-processing'].researched = true "
        "local s = game.surfaces[1] "
        "local plant = s.create_entity{name = 'chemical-plant', position = {10.5, 0.5}, "
        "direction = defines.direction.east, force = 'player'} "
        "plant.set_recipe('sulfur') "
        "s.create_entity{name = 'pipe', position = {12.5, -0.5}, force = 'player'}"
    )

    east = world.agent.call("inspect", {"x": 10.5, "y": 0.5})["ports"]
    assert east == [
        {
            "flow": "input",
            "fluid": "water",
            "pipe_at": {"x": 12.5, "y": -0.5},
            "joined_to": {"name": "pipe", "position": {"x": 12.5, "y": -0.5}},
        },
        {"flow": "input", "fluid": "petroleum-gas", "pipe_at": {"x": 12.5, "y": 1.5}},
    ]

    # Petroleum in the pipe on the water port: joined, and wrong.
    world.lua(
        "game.surfaces[1].find_entity('pipe', {12.5, -0.5})"
        ".insert_fluid{name = 'petroleum-gas', amount = 50}"
    )
    wrong = world.agent.call("inspect", {"x": 10.5, "y": 0.5})["ports"][0]
    assert wrong["joined_to"]["fluid"] == "petroleum-gas"
    assert wrong["problem"] == "the pipe there holds petroleum-gas, and this port is for water"

    # Turned a quarter turn, the ports turn with it and the pipe is on none.
    world.lua("storage.agent.character.teleport{6, 0}")
    world.agent.call("rotate", {"x": 10.5, "y": 0.5})
    south = world.agent.call("inspect", {"x": 10.5, "y": 0.5})["ports"]
    assert south == [
        {"flow": "input", "fluid": "water", "pipe_at": {"x": 11.5, "y": 2.5}},
        {"flow": "input", "fluid": "petroleum-gas", "pipe_at": {"x": 9.5, "y": 2.5}},
    ]
    # A pipe has no sides.
    assert "ports" not in world.agent.call("inspect", {"x": 12.5, "y": -0.5})


def test_a_pipe_to_ground_says_whether_it_has_a_partner(world: World) -> None:
    give(world, "pipe-to-ground", 4)
    # Both facing the same way, as a dragged line would lay them: no pair.
    first = world.agent.call(
        "place", {"item": "pipe-to-ground", "x": 3.5, "y": 5.5, "direction": "west"}
    )
    same = world.agent.call(
        "place", {"item": "pipe-to-ground", "x": 8.5, "y": 5.5, "direction": "west"}
    )
    for piece in (first, same):
        assert "paired_with" not in piece
        (warning,) = piece["warnings"]
        assert warning.startswith("its underground end joins nothing yet")
        assert "at most 10 tiles away, facing the opposite way" in warning

    world.agent.call("rotate", {"x": 8.5, "y": 5.5})
    world.agent.call("rotate", {"x": 8.5, "y": 5.5})
    assert world.agent.call("inspect", {"x": 8.5, "y": 5.5})["paired_with"] == {"x": 3.5, "y": 5.5}
    assert world.agent.call("inspect", {"x": 3.5, "y": 5.5})["paired_with"] == {"x": 8.5, "y": 5.5}

    line = {"item": "pipe-to-ground", "x": 3.5, "y": 7.5, "to_x": 8.5, "to_y": 7.5}
    assert "a pipe-to-ground goes one end at a time" in rejected(world, "place_line", line)


def test_placing_a_faster_machine_on_a_slower_one_swaps_them(world: World) -> None:
    world.lua("game.forces.player.technologies['automation-2'].researched = true")
    put(world, "assembling-machine-1", 5.5, 0.5)
    world.lua(
        "local m = game.surfaces[1].find_entity('assembling-machine-1', {5.5, 0.5}) "
        "m.set_recipe('iron-gear-wheel') m.insert{name = 'iron-plate', count = 7}"
    )
    give(world, "assembling-machine-2", 1)

    placed = world.agent.call("place", {"item": "assembling-machine-2", "x": 5.5, "y": 0.5})

    assert placed["replaced"] == "assembling-machine-1"
    assert placed["recipe"] == "iron-gear-wheel"
    standing = world.lua(
        "(function() local found = {} "
        "for _, e in pairs(game.surfaces[1].find_entities_filtered{position = {5.5, 0.5}}) do "
        "found[#found + 1] = e.name end return found end)()"
    )
    assert standing == ["assembling-machine-2"]
    held = world.agent.call(
        "inventory", {"items": ["assembling-machine-1", "assembling-machine-2", "iron-plate"]}
    )
    assert [i["count"] for i in held["inventory"]] == [1, 0, 0]
    kept = world.lua(
        "game.surfaces[1].find_entity('assembling-machine-2', {5.5, 0.5})"
        ".get_item_count('iron-plate')"
    )
    assert kept == 7


def test_a_machine_no_generator_reaches_shows_it_is_unplugged(world: World) -> None:
    # The assembler east of the pole is in its supply area; the one west of
    # it is 0.3 tiles outside, as the speedrun test's inserter was.
    put(world, "small-electric-pole", 2.5, 0.5)
    put(world, "assembling-machine-1", 5.5, 0.5)
    put(world, "assembling-machine-1", -1.5, 0.5)
    world.lua(
        "for _, m in pairs(game.surfaces[1].find_entities_filtered{name = 'assembling-machine-1'}) "
        "do m.set_recipe('iron-gear-wheel') end"
    )

    def statuses() -> dict[float, str]:
        return {
            e["position"]["x"]: e["status"]
            for e in world.agent.call("observe")["entities"]
            if e["name"] == "assembling-machine-1"
        }

    # With no generator on the pole, a player sees the plug icon over both.
    world.run_ticks(60)
    unplugged = "not_plugged_in_electric_network"
    assert statuses() == {5.5: unplugged, -1.5: unplugged}

    # A steam engine with no steam joins the pole's network: the machine on
    # it now shows the lightning icon, the one outside still the plug.
    put(world, "steam-engine", 2.5, -5.5)
    put(world, "small-electric-pole", 2.5, -2.5)
    world.run_ticks(60)

    assert statuses() == {5.5: "no_power", -1.5: unplugged}
    inside = world.agent.call("inspect", {"x": 5.5, "y": 0.5})
    assert inside["status"] == "no_power"
    assert inside["power"]["capacity_kw"] == 0
    outside = world.agent.call("inspect", {"x": -1.5, "y": 0.5})
    assert outside["status"] == unplugged
    assert "power" not in outside
    assert f"its status is {unplugged}" in rejected(world, "take", {"x": -1.5, "y": 0.5})


def test_inspect_sees_32_tiles(world: World) -> None:
    put(world, "wooden-chest", 31.5, 0.5)
    put(world, "wooden-chest", 32.5, 0.5)

    assert world.agent.call("inspect", {"x": 31.5, "y": 0.5})["name"] == "wooden-chest"
    assert "you can see 32 tiles" in rejected(world, "inspect", {"x": 32.5, "y": 0.5})


def test_inspect_names_a_diagonal_direction(world: World) -> None:
    put(world, "straight-rail", 4, 2, ", direction=defines.direction.northeast")

    assert world.lua("game.surfaces[1].find_entity('straight-rail', {4, 2}).direction") == 2
    assert world.agent.call("inspect", {"x": 4, "y": 2})["direction"] == "northeast"


def test_mining_a_building_returns_it_with_what_it_holds(world: World) -> None:
    give(world, "stone-furnace", 2)
    give(world, "iron-ore", 5)
    # Buildings are in reach at 10 tiles to their edge, past the 2.7 for ore.
    world.agent.call("place", {"item": "stone-furnace", "x": 8, "y": 0})
    world.agent.call("insert", {"x": 8, "y": 0, "item": "iron-ore"})

    mine = world.agent.call("mine", {"x": 8, "y": 0})
    done = run_until_done(world, mine["id"], 300)

    assert done["state"] == "done"
    assert count(world, "stone-furnace") == 2
    assert count(world, "iron-ore") == 5


def test_items_on_the_ground_are_picked_up_by_mining(world: World) -> None:
    world.lua(
        "game.surfaces[1].spill_item_stack{position={6.5, 0.5}, "
        "stack={name='iron-gear-wheel', count=1}}"
    )
    assert world.agent.call("inspect", {"x": 6.5, "y": 0.5})["item"] == "iron-gear-wheel"

    mine = world.agent.call("mine", {"x": 6.5, "y": 0.5})
    done = run_until_done(world, mine["id"], 120)

    assert done["mined"] == [{"name": "iron-gear-wheel", "count": 1}]
    assert world.lua("game.surfaces[1].count_entities_filtered{type='item-entity'}") == 0


def test_using_a_machine_does_not_move_the_mining(world: World) -> None:
    give(world, "stone-furnace", 1)
    give(world, "coal", 5)
    world.agent.call("place", {"item": "stone-furnace", "x": 6, "y": 0})
    put(world, "iron-ore", 2.5, 0.5, ", amount=100")
    mine = world.agent.call("mine", {"x": 2.5, "y": 0.5, "count": 2})

    world.agent.call("insert", {"x": 6, "y": 0, "item": "coal"})
    world.agent.call("inspect", {"x": 6, "y": 0})
    done = run_until_done(world, mine["id"], 3 * TICKS_PER_ORE)

    assert done["mined"] == [{"name": "iron-ore", "count": 2}]
    assert world.lua("game.surfaces[1].count_entities_filtered{name='stone-furnace'}") == 1


def research(world: World, *techs: str) -> None:
    names = ", ".join(f"'{tech}'" for tech in techs)
    world.lua(
        f"for _, name in pairs{{{names}}} do "
        "game.forces.player.technologies[name].researched = true end"
    )


def test_a_hand_crafted_lab_unlocks_red_science(world: World) -> None:
    # Electronics and steam power are researched; red science unlocks when
    # a lab is crafted, which for a player includes crafting it by hand.
    research(world, "electronics", "steam-power")
    give(world, "iron-plate", 36)
    give(world, "copper-plate", 15)
    available = world.agent.call("research")["available"]
    assert {"name": "automation-science-pack", "trigger": "craft 1 lab"}.items() <= next(
        tech for tech in available if tech["name"] == "automation-science-pack"
    ).items()

    made = ("lab", "electronic-circuit", "copper-cable", "iron-gear-wheel", "transport-belt")

    def produced() -> dict[str, int]:
        statistics = "game.forces.player.get_item_production_statistics(game.surfaces[1])"
        return {item: world.lua(f"{statistics}.get_input_count('{item}')") for item in made}

    started = world.tick()
    lab = world.agent.call("craft", {"recipe": "lab"})
    # The lab and its intermediates are 40 crafts taking 21.5 s (1290 ticks)
    # in all, one tick between crafts, and the job sees the last craft
    # finish on the next tick.
    lab_done = started + 1290 + 40 + 1
    # The statistics show what was credited on a tick once the tick has run.
    world.run_ticks(1)
    assert produced() == dict.fromkeys(made, 0)
    world.run_to_tick(lab_done - 1)
    assert job(world, lab["id"])["state"] == "running"
    assert produced()["lab"] == 0
    world.run_to_tick(lab_done)
    assert job(world, lab["id"])["state"] == "done"
    assert produced() == {
        "lab": 1,
        "electronic-circuit": 10,
        "copper-cable": 30,
        "iron-gear-wheel": 12,
        "transport-belt": 4,
    }
    # The engine checks research triggers periodically, not on the craft's tick.
    world.run_ticks(60)

    assert (
        "automation-science-pack"
        in world.agent.call("research", {"researched": True})["researched_names"]
    )
    assert world.lua("game.forces.player.recipes['automation-science-pack'].enabled") is True


def test_research_needs_a_powered_lab(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    # A lake east of the agent.
    world.lua(
        "local t = {} for x = 5, 20 do for y = -12, 12 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end game.surfaces[1].set_tiles(t)"
    )
    for item, n in [
        ("offshore-pump", 1),
        ("boiler", 1),
        ("steam-engine", 1),
        ("small-electric-pole", 1),
        ("lab", 1),
        ("coal", 5),
        ("automation-science-pack", 2),
    ]:
        give(world, item, n)
    assert "the nearest place it fits is 4.5, -3.5 facing east" in rejected(
        world, "place", {"item": "offshore-pump", "x": 4.5, "y": -3.5, "direction": "west"}
    )
    for item, x, y, direction in [
        ("offshore-pump", 4.5, -3.5, "east"),
        ("boiler", 2.5, -4, "north"),
        ("steam-engine", 2.5, -7.5, "north"),
        ("small-electric-pole", 0.5, -7.5, "north"),
        ("lab", -2.5, -7.5, "north"),
    ]:
        world.agent.call("place", {"item": item, "x": x, "y": y, "direction": direction})
    world.agent.call("insert", {"x": -2.5, "y": -7.5, "item": "automation-science-pack"})
    queued = world.agent.call("research", {"tech": "automation"})
    assert queued["queue"] == ["automation"]

    world.run_ticks(300)
    assert world.agent.call("inspect", {"x": -2.5, "y": -7.5})["status"] == "no_power"
    assert world.agent.call("research")["current"]["progress"] == 0

    world.agent.call("insert", {"x": 2.5, "y": -4, "item": "coal"})
    boiler = world.agent.call("inspect", {"x": 2.5, "y": -4})
    assert {pipe["name"] for pipe in boiler["pipes_to"]} == {"offshore-pump", "steam-engine"}
    world.run_ticks(600)

    assert world.agent.call("inspect", {"x": -2.5, "y": -7.5})["status"] == "working"
    # Automation is 10 units of 10 seconds; the lab has been working for
    # most of the last 10 seconds.
    assert 0.05 < world.agent.call("research")["current"]["progress"] <= 0.1


def test_research_follows_the_tech_tree(world: World) -> None:
    assert "unlocks when you make 50 iron-plate in a machine (smelting)" in rejected(
        world, "research", {"tech": "steam-power"}
    )
    assert (
        "automation needs electronics, which is not researched in labs;"
        " it unlocks when you make 10 copper-plate in a machine (smelting)"
        in rejected(world, "research", {"tech": "automation"})
    )
    assert world.agent.call("research")["queue"] == []
    research(world, "electronics", "steam-power", "automation-science-pack")
    world.agent.call("research", {"tech": "automation"})
    world.agent.call("research", {"tech": "logistic-science-pack"})
    # Its prerequisite is queued, not researched: it queues behind it.
    assert "circuit-network" in {tech["name"] for tech in world.agent.call("research")["available"]}
    world.agent.call("research", {"tech": "circuit-network"})

    left = world.agent.call("research", {"tech": "logistic-science-pack", "cancel": True})

    # Taking out a prerequisite takes out what was queued behind it.
    assert left["queue"] == ["automation"]
    assert left["current"]["name"] == "automation"


def test_research_shows_where_technologies_lead_without_queueing(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack", "oil-gathering")

    state = world.agent.call("research")
    oil = next(tech for tech in state["available"] if tech["name"] == "oil-processing")
    assert {"plastics", "sulfur-processing"} <= set(oil["leads_to"])
    # The researched technologies are a count unless asked for.
    assert state["researched"] == 4
    assert "researched_names" not in state
    assert set(world.agent.call("research", {"researched": True})["researched_names"]) == {
        "electronics",
        "steam-power",
        "automation-science-pack",
        "oil-gathering",
    }

    chemical = world.agent.call("research", {"tech": "chemical-science-pack", "show": True})

    assert world.agent.call("research")["queue"] == []
    assert chemical["state"] == "locked"
    assert chemical["prerequisites"] == ["advanced-circuit", "sulfur-processing"]
    needs = chemical["needs"]
    assert {"oil-processing", "plastics", "advanced-circuit", "sulfur-processing"} <= set(needs)
    assert "oil-gathering" not in needs
    # Each comes after its own prerequisites: the order to queue them in.
    assert needs.index("oil-processing") < needs.index("plastics") < needs.index("advanced-circuit")
    assert needs[-1] in ("advanced-circuit", "sulfur-processing")
    assert chemical["cost"]["units"] > 0

    def show(tech: str) -> dict[str, Any]:
        return world.agent.call("research", {"tech": tech, "show": True})

    assert show("electronics")["state"] == "researched"
    assert show("oil-processing")["state"] == "available"
    world.agent.call("research", {"tech": "automation"})
    world.agent.call("research", {"tech": "logistics"})
    assert show("automation")["state"] == "current"
    assert show("logistics")["state"] == "queued"
    # A queued prerequisite is not still needed.
    logistics_2 = show("logistics-2")
    assert "logistics" in logistics_2["prerequisites"]
    assert "logistics" not in logistics_2["needs"]
    assert "logistic-science-pack" in logistics_2["needs"]


def test_queueing_research_returns_the_queue_and_names_the_cap(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    techs = [
        "automation",
        "logistics",
        "gun-turret",
        "military",
        "logistic-science-pack",
        "electric-mining-drill",
        "repair-pack",
    ]
    queued = [world.agent.call("research", {"tech": tech}) for tech in techs]
    assert all(set(result) == {"current", "queue"} for result in queued)
    assert queued[-1]["queue"] == techs

    assert "holds at most 7 technologies and has 0 free; nothing was queued" in rejected(
        world, "research", {"tech": "stone-wall"}
    )
    assert "stone-wall" not in world.agent.call("research")["queue"]


def test_research_queues_missing_prerequisites_in_order(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    world.agent.call("research", {"tech": "automation"})

    queued = world.agent.call("research", {"tech": "logistics-2"})

    # Like the tech screen: each prerequisite after its own, then the tech;
    # automation was already queued, so it is not queued twice.
    assert queued["queue"] == ["automation", "logistic-science-pack", "logistics", "logistics-2"]


def test_research_blocks_on_a_prerequisite_unlocked_by_a_trigger(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack", "oil-gathering")

    message = rejected(world, "research", {"tech": "plastics"})

    assert "plastics needs oil-processing, which is not researched in labs" in message
    assert "unlocks when you extract crude-oil with a pumpjack" in message
    assert world.agent.call("research")["queue"] == []


def test_a_trigger_on_ore_the_character_cannot_mine_names_the_drill(world: World) -> None:
    # Uranium ore needs sulfuric acid, so a hand cannot mine it; only a
    # drill with a fluid input can.
    message = rejected(world, "research", {"tech": "uranium-processing"})

    assert message == (
        "rejected: uranium-processing is not researched in labs; "
        "it unlocks when you extract uranium-ore with an electric-mining-drill"
    )
    assert world.agent.call("research")["queue"] == []


def test_research_queues_none_when_the_prerequisites_do_not_fit(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    for tech in ["automation", "logistics", "gun-turret", "military"]:
        world.agent.call("research", {"tech": tech})

    message = rejected(world, "research", {"tech": "fluid-handling"})

    assert "queueing fluid-handling takes 5 slots" in message
    assert "has 3 free; nothing was queued" in message
    assert "steel-processing" in message and "engine" in message
    assert world.agent.call("research")["queue"] == [
        "automation",
        "logistics",
        "gun-turret",
        "military",
    ]


def test_research_queues_none_when_the_engine_refuses_a_prerequisite(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    world.agent.call("research", {"tech": "automation"})
    # A scenario can disable a technology; the engine then refuses to queue
    # it after logistic-science-pack, an earlier prerequisite, went in.
    world.lua('game.forces.player.technologies["logistics"].enabled = false')

    message = rejected(world, "research", {"tech": "logistics-2"})

    assert "would not take logistics; nothing was queued" in message
    assert world.agent.call("research")["queue"] == ["automation"]


def test_oil_machines_take_oil_recipes_and_fluids_are_not_items(world: World) -> None:
    give(world, "oil-refinery", 1)
    give(world, "chemical-plant", 1)
    give(world, "assembling-machine-1", 1)
    give(world, "wooden-chest", 1)
    refinery = world.agent.call("place", {"item": "oil-refinery", "x": 0.5, "y": 6.5})
    plant = world.agent.call("place", {"item": "chemical-plant", "x": 5.5, "y": 0.5})
    assembler = world.agent.call("place", {"item": "assembling-machine-1", "x": -4.5, "y": 0.5})
    chest = world.agent.call("place", {"item": "wooden-chest", "x": 1.5, "y": -1.5})
    assert refinery["type"] == "assembling-machine"
    assert plant["type"] == "assembling-machine"

    def at(entity: dict[str, Any]) -> dict[str, float]:
        return {"x": entity["position"]["x"], "y": entity["position"]["y"]}

    assert "oil-processing unlocks it when you extract crude-oil with a pumpjack" in rejected(
        world, "set_recipe", {**at(refinery), "recipe": "basic-oil-processing"}
    )
    assert "research plastics" in rejected(
        world, "set_recipe", {**at(plant), "recipe": "plastic-bar"}
    )
    assert "including a chemical plant or an oil refinery" in rejected(
        world, "set_recipe", {**at(chest), "recipe": "iron-gear-wheel"}
    )

    world.lua(
        "for _, name in pairs({"
        "'basic-oil-processing', 'advanced-oil-processing', 'plastic-bar', "
        "'sulfur', 'advanced-circuit', 'chemical-science-pack'}) do "
        "game.forces.player.recipes[name].enabled = true end"
    )
    assert "can't be crafted by hand" in rejected(
        world, "craft", {"recipe": "basic-oil-processing"}
    )
    assert "needs a machine for oil-processing" in rejected(
        world, "set_recipe", {**at(assembler), "recipe": "basic-oil-processing"}
    )
    assert "needs a machine for chemistry" in rejected(
        world, "set_recipe", {**at(assembler), "recipe": "plastic-bar"}
    )

    made = world.agent.call("set_recipe", {**at(refinery), "recipe": "basic-oil-processing"})
    assert made["entity"]["recipe"] == "basic-oil-processing"
    assert made["entity"]["name"] == "oil-refinery"
    plastic = world.agent.call("set_recipe", {**at(plant), "recipe": "plastic-bar"})
    assert plastic["entity"]["recipe"] == "plastic-bar"
    science = world.agent.call("set_recipe", {**at(assembler), "recipe": "chemical-science-pack"})
    assert science["entity"]["recipe"] == "chemical-science-pack"
    switched = world.agent.call("set_recipe", {**at(assembler), "recipe": "advanced-circuit"})
    assert switched["entity"]["recipe"] == "advanced-circuit"

    for method, params in [
        ("insert", {**at(chest), "item": "petroleum-gas"}),
        ("take", {**at(chest), "item": "crude-oil"}),
        ("inventory", {"items": ["water"]}),
        ("place", {"item": "sulfuric-acid", "x": 3, "y": 3}),
    ]:
        message = rejected(world, method, params)
        assert "is a fluid" in message
        assert "pipes" in message
    assert "there is no item called not-a-thing" in rejected(
        world, "inventory", {"items": ["not-a-thing"]}
    )


def test_an_assembler_makes_what_it_is_told(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack", "automation")
    give(world, "assembling-machine-1", 1)
    give(world, "iron-plate", 10)
    give(world, "wooden-chest", 1)
    world.agent.call("place", {"item": "assembling-machine-1", "x": 4.5, "y": 0.5})
    world.agent.call("place", {"item": "wooden-chest", "x": -2.5, "y": 0.5})
    # The loader recipe is hidden but in the assembler's crafting category;
    # unlocking it shows the mod refuses it for being hidden alone.
    world.lua('game.forces.player.recipes["loader"].enabled = true')

    assert "has no recipe to choose" in rejected(
        world, "set_recipe", {"x": -2.5, "y": 0.5, "recipe": "iron-gear-wheel"}
    )
    assert "can't make loader" in rejected(
        world, "set_recipe", {"x": 4.5, "y": 0.5, "recipe": "loader"}
    )
    assert "needs a machine for smelting" in rejected(
        world, "set_recipe", {"x": 4.5, "y": 0.5, "recipe": "iron-plate"}
    )
    assert "not unlocked" in rejected(
        world, "set_recipe", {"x": 4.5, "y": 0.5, "recipe": "fast-transport-belt"}
    )
    world.agent.call("set_recipe", {"x": 4.5, "y": 0.5, "recipe": "iron-gear-wheel"})
    world.agent.call("insert", {"x": 4.5, "y": 0.5, "item": "iron-plate"})
    # Pipes use iron plates too, so the plates stay in the machine.
    kept = world.agent.call("set_recipe", {"x": 4.5, "y": 0.5, "recipe": "pipe"})

    assert kept["returned"] == []
    machine = "game.surfaces[1].find_entity('assembling-machine-1', {4.5, 0.5})"
    assert world.lua(f"{machine}.get_recipe().name") == "pipe"
    assert stacks(world, f"{machine}.get_inventory(defines.inventory.crafter_input)") == [
        {"name": "iron-plate", "count": 10, "health": 1}
    ]
    assert count(world, "iron-plate") == 0

    changed = world.agent.call("set_recipe", {"x": 4.5, "y": 0.5, "recipe": "copper-cable"})

    # Copper cable doesn't use them: the plates come back.
    assert changed["returned"] == [{"name": "iron-plate", "count": 10}]
    assert changed["entity"]["recipe"] == "copper-cable"
    assert count(world, "iron-plate") == 10


def test_research_with_a_machine_made_pack_stops_the_clock(world: World) -> None:
    research(world, "electronics", "steam-power", "automation-science-pack")
    put(world, "electric-energy-interface", 0, -7)
    put(world, "small-electric-pole", 0.5, -4.5)
    for item, n in [
        ("lab", 1),
        ("assembling-machine-1", 1),
        ("copper-plate", 5),
        ("iron-gear-wheel", 5),
    ]:
        give(world, item, n)
    world.agent.call("place", {"item": "lab", "x": -2.5, "y": -4.5})
    world.agent.call("place", {"item": "assembling-machine-1", "x": 3.5, "y": -4.5})
    world.agent.call("research", {"tech": "automation"})
    red = "automation-science-pack"

    def pack() -> dict[str, Any]:
        return next(p for p in world.milestones()["packs"] if p["name"] == red)

    by_hand = world.agent.call("craft", {"recipe": red, "count": 2})
    run_until_done(world, by_hand["id"], 700)
    world.agent.call("set_recipe", {"x": 3.5, "y": -4.5, "recipe": red})
    world.agent.call("insert", {"x": 3.5, "y": -4.5, "item": "copper-plate"})
    world.agent.call("insert", {"x": 3.5, "y": -4.5, "item": "iron-gear-wheel"})
    world.agent.call("insert", {"x": -2.5, "y": -4.5, "item": red})
    # Each pack is one 10 s unit of automation; the lab takes the second
    # after 600 ticks, and the assembler has two ready after 1200.
    world.run_ticks(1300)

    # Labs used every hand-crafted pack: the clock still runs.
    before = pack()
    assert (before["made_by_hand"], before["made_by_machine"], before["used_by_labs"]) == (2, 2, 2)
    assert "first_automated_research" not in before

    world.agent.call("take", {"x": 3.5, "y": -4.5, "item": red, "count": 1})
    world.agent.call("insert", {"x": -2.5, "y": -4.5, "item": red})
    lab_input = (
        "game.surfaces[1].find_entity('lab', {-2.5, -4.5})"
        ".get_inventory(defines.inventory.lab_input).get_item_count()"
    )
    for _ in range(10):
        world.run_ticks(1)
        if world.lua(lab_input) == 0:
            break
    # Between ticks game.tick already names the next one, so the lab took
    # the pack on the tick before.
    taken_on = world.tick() - 1
    assert world.lua(lab_input) == 0
    # The statistics show the use, and the mod sees it, on the next tick.
    assert "first_automated_research" not in pack()
    world.run_ticks(1)
    assert pack()["used_by_labs"] == 3
    assert pack()["first_automated_research"] == taken_on

    # The per-minute series counts machine-made packs only.
    world.run_ticks(700)
    assert pack()["made_by_machine"] == 3
    world.run_to_tick((world.tick() // 3600 + 1) * 3600 + 1)
    assert pack()["machine_made_by_minute"][-1] == 3
    assert pack()["made_by_hand"] == 2

    with pytest.raises(FactobotError) as refused:
        world.agent.call("milestones")
    assert refused.value.code == "unknown_method"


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


def test_cli_exits_nonzero_when_a_waited_job_fails(world: World) -> None:
    # Walled in: the walk has no path, so a script's `&&` must stop here.
    for d in range(-3, 4):
        for x, y in ((d, -3), (d, 3), (-3, d), (3, d)):
            put(world, "stone-wall", x + 0.5, y + 0.5)
    env = {**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)}
    world.lua("game.tick_paused = false")
    try:
        ran = subprocess.run(
            [os.environ["FACTOBOT_FAC"], "walk", "20,0", "--wait", "30"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        world.pause()

    answer = json.loads(ran.stdout)
    assert answer["ok"] is True
    assert answer["result"]["state"] == "failed"
    assert ran.returncode != 0


def test_a_waited_job_says_the_warnings_of_the_call_that_started_it(world: World) -> None:
    # 4 free slots, and the last command 5 game minutes back: the start of
    # the walk is the one call that sees the silence, and resets it.
    give(world, "wood", 100 * 76)
    world.lua("storage.agent.last_call_tick = game.tick - 5 * 3600 storage.agent.hud_shown = nil")
    env = {**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)}
    world.lua("game.tick_paused = false")
    try:
        ran = subprocess.run(
            [os.environ["FACTOBOT_FAC"], "walk", "10,0", "--wait", "30"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        world.pause()

    answer = json.loads(ran.stdout)
    assert answer["result"]["state"] == "done"
    silence, slots = answer["hud"]["warnings"]
    assert silence.startswith("5 minutes of game time passed since your last command")
    assert slots.startswith("only 4 of 80 inventory slots are free")
    assert "warnings_still_true" not in answer["hud"]


def test_cli_refuses_a_long_wait_before_crafting(world: World) -> None:
    give(world, "iron-plate", 2)
    env = {**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)}
    ran = subprocess.run(
        [os.environ["FACTOBOT_FAC"], "craft", "iron-gear-wheel", "--wait", "601"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert ran.returncode != 0
    assert json.loads(ran.stdout)["error"] == {
        "code": "bad_request",
        "message": "timeout must be 0 to 600 seconds",
    }
    assert count(world, "iron-plate") == 2
    assert world.agent.call("jobs")["running"] == []


def cli(world: World, *args: str) -> dict[str, Any]:
    """Run `fac` as an agent would and return its JSON output."""
    env = {**os.environ, "FACTOBOT_SOCKET": os.fspath(world.agent_socket)}
    ran = subprocess.run(
        [os.environ["FACTOBOT_FAC"], *args], env=env, capture_output=True, text=True, timeout=60
    )
    return json.loads(ran.stdout)


def test_insert_hands_over_what_the_agent_has_when_short(world: World) -> None:
    put(world, "stone-furnace", 2, 0)
    give(world, "coal", 3)

    short = world.agent.call("insert", {"x": 2, "y": 0, "item": "coal", "count": 5})
    assert (short["inserted"], short["short"]) == (3, 2)
    assert count(world, "coal") == 0
    assert inventory(short["entity"], "fuel") == [{"name": "coal", "count": 3}]

    # With none carried, there is nothing to hand over.
    assert "you have no coal" in rejected(
        world, "insert", {"x": 2, "y": 0, "item": "coal", "count": 5}
    )
    give(world, "coal", 4)
    exact = world.agent.call("insert", {"x": 2, "y": 0, "item": "coal", "count": 4})
    assert exact["inserted"] == 4
    assert "short" not in exact


def test_insert_and_take_take_the_count_after_the_item(world: World) -> None:
    put(world, "wooden-chest", 2.5, 0.5)
    give(world, "coal", 10)

    inserted = cli(world, "insert", "2.5,0.5", "coal", "4")["result"]
    taken = cli(world, "take", "2.5,0.5", "coal", "3")["result"]

    assert inserted["inserted"] == 4
    assert taken["taken"] == [{"name": "coal", "count": 3}]
    assert count(world, "coal") == 9


def test_inventory_lists_what_the_agent_carries(world: World) -> None:
    give(world, "coal", 7)
    give(world, "iron-plate", 30)

    everything = cli(world, "inventory")["result"]["inventory"]
    some = cli(world, "inventory", "iron-plate", "copper-plate")["result"]["inventory"]
    unknown = cli(world, "inventory", "iron-plates")

    assert everything == [{"name": "coal", "count": 7}, {"name": "iron-plate", "count": 30}]
    assert some == [{"name": "iron-plate", "count": 30}, {"name": "copper-plate", "count": 0}]
    assert unknown["error"]["code"] == "rejected"


TICKS_PER_FISH = 48  # fish mining time 0.4 s at the character's mining speed 0.5


def fish_pond(world: World) -> None:
    """Water from x 3 to 24 around y 0, with a fish in it about 6 tiles east.
    A new fish swims for about a second (probed), so it gets time to settle."""
    world.lua(
        "local tiles = {} for x = 3, 24 do for y = -3, 3 do "
        "tiles[#tiles + 1] = {name = 'water', position = {x, y}} end end "
        "game.surfaces[1].set_tiles(tiles) "
        "game.surfaces[1].create_entity{name = 'fish', position = {5.5, 0.5}}"
    )
    world.run_ticks(300)


def test_fish_are_mined_from_interaction_reach(world: World) -> None:
    fish_pond(world)
    seen = world.agent.call("observe", {"radius": 20})
    [fish] = [e["position"] for e in seen["entities"] if e["type"] == "fish"]
    edge = world.lua(
        "game.surfaces[1].find_entities_filtered{name = 'fish', "
        f"position = {{{fish['x']}, {fish['y']}}}, radius = 0.5}}[1].bounding_box.left_top.x"
    )
    reach = seen["reach"]["interact"]

    # Fish are measured like buildings, with interaction reach rather than
    # the shorter mining reach (probed: so does the engine).
    world.lua(f"storage.agent.character.teleport{{{edge - reach - 0.05}, {fish['y']}}}")
    assert "you can reach 10.0" in rejected(world, "mine", fish)
    world.lua(f"storage.agent.character.teleport{{{edge - reach + 0.05}, {fish['y']}}}")
    started = world.tick()
    mine = world.agent.call("mine", fish)
    world.run_to_tick(started + TICKS_PER_FISH - 5)
    assert job(world, mine["id"])["state"] == "running"
    world.run_to_tick(started + TICKS_PER_FISH + 10)

    done = job(world, mine["id"])
    assert done["state"] == "done"
    assert done["mined"] == [{"name": "raw-fish", "count": 5}]
    assert count(world, "raw-fish") == 5


def test_an_underground_belt_pair_carries_items(world: World) -> None:
    give(world, "transport-belt", 3)
    give(world, "underground-belt", 3)
    world.agent.call("place", {"item": "transport-belt", "x": 1.5, "y": 3.5, "direction": "east"})
    entrance = world.agent.call(
        "place", {"item": "underground-belt", "x": 2.5, "y": 3.5, "direction": "east"}
    )
    # Four tiles between the ends, the most an underground-belt spans.
    exit_ = cli(
        world,
        *("place", "underground-belt", "7.5,3.5", "--direction", "east", "--belt-type", "output"),
    )["result"]
    world.agent.call("place", {"item": "transport-belt", "x": 8.5, "y": 3.5, "direction": "east"})
    with pytest.raises(FactobotError) as misused:
        world.agent.call(
            "place", {"item": "transport-belt", "x": 1.5, "y": 5.5, "belt_type": "output"}
        )
    assert misused.value.code == "bad_request"
    assert "only for underground belts" in misused.value.message

    assert (entrance["underground"], "paired_with" in entrance) == ("input", False)
    assert (exit_["underground"], exit_["direction"]) == ("output", "east")
    assert exit_["paired_with"] == {"name": "underground-belt", "position": {"x": 2.5, "y": 3.5}}
    seen = {
        e["position"]["x"]: (e["underground"], e["paired_with"]["position"])
        for e in world.agent.call("observe")["entities"]
        if e["type"] == "underground-belt"
    }
    assert seen == {2.5: ("input", {"x": 7.5, "y": 3.5}), 7.5: ("output", {"x": 2.5, "y": 3.5})}
    world.lua(
        "local belt = game.surfaces[1].find_entity('transport-belt', {1.5, 3.5}) "
        "for lane = 1, 2 do belt.get_transport_line(lane).insert_at_back{name = 'iron-plate'} end"
    )
    world.run_ticks(300)

    on_last_belt = world.lua(
        "game.surfaces[1].find_entity('transport-belt', {8.5, 3.5}).get_item_count('iron-plate')"
    )
    assert on_last_belt == 2

    # Rotating a lone entrance makes an exit facing the other way, which
    # joins nothing; rotating one end of a pair turns the pair around.
    world.agent.call("place", {"item": "underground-belt", "x": 2.5, "y": 6.5, "direction": "east"})
    lone = world.agent.call("rotate", {"x": 2.5, "y": 6.5})
    assert (lone["underground"], lone["direction"], "paired_with" in lone) == (
        "output",
        "west",
        False,
    )
    turned = world.agent.call("rotate", {"x": 7.5, "y": 3.5})
    assert (turned["underground"], turned["direction"]) == ("input", "west")
    other_end = world.agent.call("inspect", {"x": 2.5, "y": 3.5})
    assert (other_end["underground"], other_end["direction"]) == ("output", "west")


def silo_status(world: World) -> dict[str, Any]:
    return world.agent.call("inspect", {"x": 13.5, "y": 0.5})["rocket"]


def test_modules_go_into_module_slots_the_machine_allows(world: World) -> None:
    give(world, "rocket-silo", 1)
    give(world, "productivity-module", 5)
    world.agent.call("place", {"item": "rocket-silo", "x": 13.5, "y": 0.5})
    put(world, "assembling-machine-2", -4.5, 0.5)
    put(world, "assembling-machine-1", 0.5, -4.5)
    world.lua(
        "game.surfaces[1].find_entity('assembling-machine-2', {-4.5, 0.5})"
        ".set_recipe('wooden-chest')"
    )

    inserted = world.agent.call("insert", {"x": 13.5, "y": 0.5, "item": "productivity-module"})

    assert inserted["inserted"] == 4
    assert inventory(inserted["entity"], "crafter_modules") == [
        {"name": "productivity-module", "count": 4}
    ]
    assert inserted["entity"]["recipe"] == "rocket-part"
    assert "all 4 module slots of rocket-silo are full" in rejected(
        world, "insert", {"x": 13.5, "y": 0.5, "item": "productivity-module"}
    )
    assert "making wooden-chest doesn't allow productivity" in rejected(
        world, "insert", {"x": -4.5, "y": 0.5, "item": "productivity-module"}
    )
    assert "assembling-machine-1 has no module slots" in rejected(
        world, "insert", {"x": 0.5, "y": -4.5, "item": "productivity-module"}
    )
    # A chest takes modules like anything else, so a full one just has no room.
    put(world, "wooden-chest", 2.5, 2.5)
    world.lua(
        "game.surfaces[1].find_entity('wooden-chest', {2.5, 2.5})"
        ".insert{name = 'iron-plate', count = 1600}"
    )
    assert "wooden-chest doesn't take productivity-module, or has no room for it" in rejected(
        world, "insert", {"x": 2.5, "y": 2.5, "item": "productivity-module"}
    )
    assert count(world, "productivity-module") == 1


def test_a_rocket_launches_only_when_built_ready_and_loaded(world: World) -> None:
    give(world, "rocket-silo", 1)
    for item in ("low-density-structure", "rocket-fuel", "processing-unit", "satellite"):
        give(world, item, 1)
    give(world, "raw-fish", 2)
    world.agent.call("place", {"item": "rocket-silo", "x": 13.5, "y": 0.5})
    put(world, "electric-energy-interface", 9, -7)
    put(world, "medium-electric-pole", 8.5, -5.5)
    silo = "game.surfaces[1].find_entity('rocket-silo', {13.5, 0.5})"

    # Rocket part ingredients go into the silo's input.
    for item in ("low-density-structure", "rocket-fuel", "processing-unit"):
        world.agent.call("insert", {"x": 13.5, "y": 0.5, "item": item})
    view = world.agent.call("inspect", {"x": 13.5, "y": 0.5})
    assert inventory(view, "crafter_input") == [
        {"name": "low-density-structure", "count": 1},
        {"name": "processing-unit", "count": 1},
        {"name": "rocket-fuel", "count": 1},
    ]
    assert view["rocket"] == {
        "status": "building_rocket",
        "parts": 0,
        "parts_required": 100,
        "payload": [],
    }
    world.lua(f"{silo}.rocket_parts = 37")
    assert "not built yet: 37/100 rocket parts" in rejected(world, "launch", {"x": 13.5, "y": 0.5})

    # The last part makes the rocket, which then rises into position.
    world.lua(f"{silo}.rocket_parts = 100")
    assert "still rising" in rejected(world, "launch", {"x": 13.5, "y": 0.5})
    world.lua("game.speed = 20")
    try:
        for _ in range(60):
            if silo_status(world)["status"] == "rocket_ready":
                break
            world.run_ticks(60)
        assert silo_status(world)["status"] == "rocket_ready"
        assert "no payload" in rejected(world, "launch", {"x": 13.5, "y": 0.5})

        world.agent.call("insert", {"x": 13.5, "y": 0.5, "item": "raw-fish", "count": 1})
        assert silo_status(world)["payload"] == [{"name": "raw-fish", "count": 1}]
        assert "the rocket already carries 1 raw-fish" in rejected(
            world, "insert", {"x": 13.5, "y": 0.5, "item": "satellite"}
        )
        # The clicked point is close enough to pick the silo, the silo too far to use.
        world.lua("storage.agent.character.teleport{-2, 0}")
        assert "rocket-silo is 11.30 tiles away; you can reach 10.0 tiles" in rejected(
            world, "launch", {"x": 13.5, "y": 0.5}
        )
        world.lua("storage.agent.character.teleport{0, 0}")
        put(world, "wooden-chest", -2.5, 2.5)
        assert "wooden-chest is not a rocket silo; rockets launch from a rocket-silo" in rejected(
            world, "launch", {"x": -2.5, "y": 2.5}
        )

        launched_on = world.tick()
        launch = cli(world, "launch", "13.5,0.5")["result"]
        assert launch["launched"] == [{"name": "raw-fish", "count": 1}]
        assert launch["entity"]["rocket"]["status"] == "launch_starting"
        assert "already under way" in rejected(world, "launch", {"x": 13.5, "y": 0.5})
        assert world.milestones()["rocket_launched_tick"] is None

        # The game counts the launch when the rocket reaches space.
        for _ in range(60):
            if world.milestones()["rocket_launched_tick"] is not None:
                break
            world.run_ticks(60)
        first = world.milestones()["rocket_launched_tick"]
        assert launched_on + 600 < first <= world.tick()
        world.run_ticks(60)  # the game keeps running after the win
    finally:
        world.lua("game.speed = 1")


# Factory diagnostics (decisions 68 to 72): what the factory makes, which
# ingredient is short, what a new building will do, rates and belt fill, and
# the machines that aren't working.


def eei_grid(world: World) -> None:
    """An electric energy interface north of the agent and a medium pole
    beside it, whose supply area covers x -3 to 4, y -8 to -1."""
    put(world, "electric-energy-interface", 0, -7)
    put(world, "medium-electric-pole", 0.5, -4.5)


def without(entry: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k != key}


def test_stats_shows_what_is_made_and_used_per_minute(world: World) -> None:
    # The fixture clears item statistics; fluids earlier tests moved would
    # show up here too.
    world.lua("game.forces.player.get_fluid_production_statistics(game.surfaces[1]).clear()")
    eei_grid(world)
    put(world, "assembling-machine-1", 2.5, -3.5)
    machine = "game.surfaces[1].find_entity('assembling-machine-1', {2.5, -3.5})"
    world.lua(
        f"{machine}.set_recipe('iron-gear-wheel') "
        f"{machine}.insert{{name = 'iron-plate', count = 20}}"
    )
    give(world, "iron-plate", 4)
    by_hand = world.agent.call("craft", {"recipe": "iron-gear-wheel", "count": 2})
    # Ten gears at one a second, then the machine runs out of plates.
    world.run_ticks(900)
    assert job(world, by_hand["id"])["state"] == "done"
    output = f"{machine}.get_inventory(defines.inventory.crafter_output)"
    assert world.lua(f"{output}.get_item_count('iron-gear-wheel')") == 10

    gears, plates, packs, water = world.agent.call(
        "stats", {"items": ["iron-gear-wheel", "iron-plate", "chemical-science-pack", "water"]}
    )["items"]

    # All 12 gears, 10 by the machine and 2 by hand, came in the last minute:
    # 12 a minute over it, 1.2 a minute over the last 10. Hand-crafting used
    # 4 plates and the machine 20.
    assert gears["name"] == "iron-gear-wheel"
    assert without(gears, "name") == pytest.approx(
        {"made_1m": 12, "used_1m": 0, "made_10m": 1.2, "used_10m": 0, "made": 12, "used": 0}
    )
    assert (plates["made"], plates["used"], plates["used_1m"]) == (0, 24, 24)
    # Never made: zeros, as the production window shows an empty line.
    assert packs == {
        "name": "chemical-science-pack",
        "made_1m": 0,
        "used_1m": 0,
        "made_10m": 0,
        "used_10m": 0,
        "made": 0,
        "used": 0,
    }
    assert water["fluid"] is True
    # Unfiltered, the busiest in the last minute come first.
    names = [entry["name"] for entry in world.agent.call("stats")["items"]]
    assert names.index("iron-plate") < names.index("iron-gear-wheel")
    assert "chemical-science-pack" not in names
    assert "there is no item or fluid called gear" in rejected(world, "stats", {"items": ["gear"]})
    shown = cli(world, "stats", "iron-gear-wheel")
    assert shown["result"]["items"][0]["made"] == 12
    assert world.agent.call("stats")["idle"] == []

    # Over 10 minutes later the gears and plates are idle, and a wooden
    # chest crafted now is not.
    world.lua("game.speed = 1000")
    try:
        world.run_ticks(36600)
    finally:
        world.lua("game.speed = 1")
    give(world, "wood", 2)
    chest = world.agent.call("craft", {"recipe": "wooden-chest", "count": 1})
    world.run_ticks(60)
    assert job(world, chest["id"])["state"] == "done"
    later = world.agent.call("stats")
    assert [entry["name"] for entry in later["items"]] == ["wood", "wooden-chest"]
    assert later["idle"] == ["iron-gear-wheel", "iron-plate"]


def test_a_starved_machine_names_the_ingredient_it_is_short_of(world: World) -> None:
    research(world, "chemical-science-pack", "plastics")
    eei_grid(world)
    # Fed engines and circuits but no sulfur, as the speedrun's blue
    # science block was, and a plastic plant with coal and no gas.
    put(world, "assembling-machine-2", 2.5, -3.5)
    put(world, "chemical-plant", -2.5, -3.5)
    world.lua(
        "local s = game.surfaces[1] "
        "local a = s.find_entity('assembling-machine-2', {2.5, -3.5}) "
        "a.set_recipe('chemical-science-pack') "
        "a.insert{name = 'engine-unit', count = 2} a.insert{name = 'advanced-circuit', count = 3} "
        "local c = s.find_entity('chemical-plant', {-2.5, -3.5}) "
        "c.set_recipe('plastic-bar') c.insert{name = 'coal', count = 5}"
    )
    # A furnace that smelted its one ore, and one that never had any.
    put(world, "stone-furnace", 7, 0)
    put(world, "stone-furnace", 10, 0)
    world.lua(
        "local s = game.surfaces[1] "
        "s.find_entity('stone-furnace', {7, 0}).insert{name = 'coal', count = 2} "
        "s.find_entity('stone-furnace', {7, 0}).insert{name = 'iron-ore', count = 1} "
        "s.find_entity('stone-furnace', {10, 0}).insert{name = 'coal', count = 2}"
    )
    world.run_ticks(300)

    def inspect(x: float, y: float) -> dict[str, Any]:
        return world.agent.call("inspect", {"x": x, "y": y})

    pack = inspect(2.5, -3.5)
    assert pack["status"] == "item_ingredient_shortage"
    assert pack["missing"] == [{"name": "sulfur", "have": 0, "need": 1}]
    plastic = inspect(-2.5, -3.5)
    assert plastic["status"] == "fluid_ingredient_shortage"
    assert plastic["missing"] == [{"name": "petroleum-gas", "have": 0, "need": 20}]
    # The furnace names what it last smelted; one that never smelted can't.
    smelted, empty = inspect(7, 0), inspect(10, 0)
    assert smelted["status"] == empty["status"] == "no_ingredients"
    assert smelted["missing"] == [{"name": "iron-ore", "have": 0, "need": 1}]
    assert "missing" not in empty

    seen = {e["name"]: e.get("missing") for e in world.agent.call("observe")["entities"]}
    assert seen["assembling-machine-2"] == pack["missing"]
    assert seen["chemical-plant"] == plastic["missing"]
    assert (
        "its status is item_ingredient_shortage: it is short of sulfur "
        "(has 0, one craft takes 1)" in rejected(world, "take", {"x": 2.5, "y": -3.5})
    )

    world.lua(
        "game.surfaces[1].find_entity('assembling-machine-2', {2.5, -3.5})"
        ".insert{name = 'sulfur', count = 1}"
    )
    world.run_ticks(60)
    crafting = inspect(2.5, -3.5)
    assert crafting["status"] == "working"
    assert "missing" not in crafting


def steam_block(world: World) -> None:
    """A lake east of the agent with an offshore pump, a boiler with no fuel,
    a steam engine and two small poles, and iron ore under the drills below."""
    world.lua(
        "local t = {} for x = 5, 20 do for y = -12, 12 do "
        "t[#t + 1] = {name = 'water', position = {x, y}} end end game.surfaces[1].set_tiles(t)"
    )
    put(world, "offshore-pump", 4.5, -3.5, ", direction=defines.direction.east")
    put(world, "boiler", 2.5, -4)
    put(world, "steam-engine", 2.5, -7.5)
    put(world, "small-electric-pole", 0.5, -7.5)
    put(world, "small-electric-pole", -5.5, -7.5)
    for x in range(-8, -1):
        for y in range(-12, -4):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")


def test_a_machine_placed_on_a_powered_network_shows_its_status_once_powered(
    world: World,
) -> None:
    steam_block(world)
    give(world, "electric-mining-drill", 2)
    give(world, "assembling-machine-2", 1)
    world.run_ticks(60)
    # The boiler has no fuel: the engine gives nothing, so no_power is real.
    unfuelled = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": -1.5, "y": -9.5, "direction": "north"}
    )
    assert unfuelled["status"] == "no_power"
    assert unfuelled["power"]["capacity_kw"] == 0
    world.run_ticks(60)
    assert world.agent.call("inspect", {"x": -1.5, "y": -9.5})["status"] == "no_power"

    world.lua("game.surfaces[1].find_entity('boiler', {2.5, -4}).insert{name = 'coal', count = 10}")
    world.run_ticks(120)
    assert world.agent.call("inspect", {"x": -1.5, "y": -9.5})["status"] == "working"

    # The engine has steam: a new drill shows what it does from the next
    # tick on, not the moment before power reaches it.
    drill = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": -1.5, "y": -5.5, "direction": "north"}
    )
    assembler = world.agent.call("place", {"item": "assembling-machine-2", "x": -6.5, "y": -9.5})
    assert drill["power"]["capacity_kw"] > 0
    assert world.lua(
        "game.surfaces[1].find_entity('electric-mining-drill', {-1.5, -5.5}).status"
        " == defines.entity_status.no_power"
    )
    assert drill["status"] == "working"
    assert assembler["status"] == "no_recipe"
    world.run_ticks(1)
    assert world.agent.call("inspect", {"x": -1.5, "y": -5.5})["status"] == "working"
    assert world.agent.call("inspect", {"x": -6.5, "y": -9.5})["status"] == "no_recipe"


def test_a_drill_placed_on_ore_that_needs_acid_works_only_with_acid(world: World) -> None:
    research(world, "uranium-mining")
    eei_grid(world)
    for x in range(1, 5):
        for y in range(-9, 0):
            put(world, "uranium-ore", x + 0.5, y + 0.5, ", amount=1000")
    # A drill on iron loads the grid, so its generator offers power.
    for x in range(-3, 0):
        for y in range(-4, -1):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    put(world, "electric-mining-drill", -1.5, -2.5, ", direction=defines.direction.south")
    put(world, "pipe", 4.5, -6.5)
    world.lua(
        "game.surfaces[1].find_entity('pipe', {4.5, -6.5})"
        ".insert_fluid{name = 'sulfuric-acid', amount = 100}"
    )
    give(world, "electric-mining-drill", 2)
    world.run_ticks(60)

    # Uranium ore needs sulfuric acid: a drill without it can't mine, and
    # one joined to the pipe holding acid can.
    dry = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": 2.5, "y": -2.5, "direction": "south"}
    )
    fed = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": 2.5, "y": -6.5, "direction": "north"}
    )
    assert dry["power"]["capacity_kw"] > 0
    assert dry["status"] == "missing_required_fluid"
    assert fed["status"] == "working"
    world.run_ticks(1)
    assert world.agent.call("inspect", {"x": 2.5, "y": -2.5})["status"] == "missing_required_fluid"
    assert world.agent.call("inspect", {"x": 2.5, "y": -6.5})["status"] == "working"


def test_a_drill_with_too_little_acid_or_over_mixed_ore_shows_what_the_game_shows(
    world: World,
) -> None:
    research(world, "uranium-mining")
    eei_grid(world)
    for x in range(1, 5):
        for y in range(-9, 0):
            put(world, "uranium-ore", x + 0.5, y + 0.5, ", amount=1000")
    # One iron tile among the uranium under the south drill only.
    put(world, "iron-ore", 0.5, -0.5, ", amount=1000")
    # A drill on iron loads the grid, so its generator offers power.
    for x in range(-3, 0):
        for y in range(-4, -1):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    put(world, "electric-mining-drill", -1.5, -2.5, ", direction=defines.direction.south")
    put(world, "pipe", 4.5, -6.5)
    world.lua(
        "game.surfaces[1].find_entity('pipe', {4.5, -6.5})"
        ".insert_fluid{name = 'sulfuric-acid', amount = 4}"
    )
    give(world, "electric-mining-drill", 2)
    world.run_ticks(60)

    # The pipe shares its 4 acid with the drill joined to it: some acid,
    # but less than the 10 one mining cycle of uranium takes.
    trickle = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": 2.5, "y": -6.5, "direction": "north"}
    )
    held = world.lua(
        "game.surfaces[1].find_entity('electric-mining-drill', {2.5, -6.5})"
        ".get_fluid_count('sulfuric-acid')"
    )
    assert 0 < held < 10
    assert trickle["status"] == "missing_required_fluid"
    # Over uranium and iron, which ore a dry drill mines first isn't known
    # before it runs, so place keeps the engine's no_power.
    mixed = world.agent.call(
        "place", {"item": "electric-mining-drill", "x": 2.5, "y": -2.5, "direction": "south"}
    )
    assert mixed["power"]["capacity_kw"] > 0
    assert mixed["status"] == "no_power"
    world.run_ticks(1)
    assert world.agent.call("inspect", {"x": 2.5, "y": -6.5})["status"] == "missing_required_fluid"
    # Here it picked the uranium.
    assert world.agent.call("inspect", {"x": 2.5, "y": -2.5})["status"] == "missing_required_fluid"


def test_a_placed_drill_or_inserter_says_where_its_output_goes(world: World) -> None:
    for x in range(-5, 5):
        for y in range(-5, 3):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    for item, n in [
        ("burner-mining-drill", 2),
        ("electric-mining-drill", 3),
        ("stone-furnace", 1),
        ("small-electric-pole", 1),
        ("inserter", 3),
        ("wooden-chest", 1),
        ("transport-belt", 1),
        ("assembling-machine-1", 1),
        ("pumpjack", 1),
    ]:
        give(world, item, n)

    def place(item: str, x: float, y: float, direction: str = "north") -> dict[str, Any]:
        return world.agent.call("place", {"item": item, "x": x, "y": y, "direction": direction})

    ground = place("burner-mining-drill", -3, -3, "west")
    assert ground["warnings"] == [
        f"its output lands on the ground at {ground['drops_at']['x']}, {ground['drops_at']['y']}:"
        " no belt or building is there to take it"
    ]
    place("stone-furnace", 2, -3)
    fed = place("burner-mining-drill", 0, -3, "east")
    assert fed["drops_into"] == {"name": "stone-furnace", "position": {"x": 2, "y": -3}}
    assert "warnings" not in fed
    # A pole at the drop point takes no ore and leaves no room on the
    # ground: the drill stops without dropping any.
    place("small-electric-pole", 2.5, 2.5)
    beside_pole = place("electric-mining-drill", 0.5, 2.5, "east")
    assert "drops_into" not in beside_pole
    assert beside_pole["warnings"] == [
        "its output has nowhere to go at 2.35, 2.5: the small-electric-pole there takes no items"
        " and leaves no room on the ground, so it stops without dropping any"
    ]
    assert beside_pole["rates"] == {"products": [{"name": "iron-ore", "per_s": 0.5}]}
    # A drill's module slots take no ore: a drill facing another one gets the
    # same warning, not a drop target.
    for x in range(5, 10):
        for y in range(-1, 2):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    place("electric-mining-drill", 7.5, 0.5, "east")
    facing_drill = place("electric-mining-drill", 4.5, 0.5, "east")
    assert "drops_into" not in facing_drill
    assert facing_drill["warnings"] == [
        "its output has nowhere to go at 6.35, 0.5: the electric-mining-drill there takes no items"
        " and leaves no room on the ground, so it stops without dropping any"
    ]
    inspected = world.agent.call("inspect", {"x": 4.5, "y": 0.5})
    assert "drops_into" not in inspected
    assert "drops_at" in inspected

    # Running, the drill facing open ground drops its ore there; the ones
    # facing the pole and the drill drop none and stop.
    fuel(world, "burner-mining-drill", -3, -3)
    put(world, "electric-energy-interface", 5, 4)
    put(world, "medium-electric-pole", 2.5, 0.5)
    world.run_ticks(600)

    def ore_on_ground(at: dict[str, float]) -> int:
        return world.lua(
            "return #game.surfaces[1].find_entities_filtered{type = 'item-entity', "
            f"position = {{{at['x']}, {at['y']}}}, radius = 0.5}}"
        )

    assert ore_on_ground(ground["drops_at"]) == 1
    for drill in (beside_pole, facing_drill):
        assert ore_on_ground(drill["drops_at"]) == 0
        assert (
            world.agent.call("inspect", drill["position"])["status"]
            == "waiting_for_space_in_destination"
        )

    lone = place("inserter", -3.5, 5.5)
    assert lone["picks_at"] == {"x": -3.5, "y": 4.5}
    assert "drops_at" in lone
    assert len(lone["warnings"]) == 2
    assert "nothing to take from at -3.5, 4.5" in lone["warnings"][1]
    place("wooden-chest", 3.5, 4.5)
    place("transport-belt", 3.5, 6.5, "east")
    linked = place("inserter", 3.5, 5.5)
    assert linked["picks_from"] == {"name": "wooden-chest", "position": {"x": 3.5, "y": 4.5}}
    # Across an eastward belt, the far lane from the inserter: the south one.
    assert linked["drops_into"] == {
        "name": "transport-belt",
        "position": {"x": 3.5, "y": 6.5},
        "lane": "right",
    }
    assert "warnings" not in linked

    # An assembler without a recipe has no slots yet, but the engine still
    # feeds it once a recipe is set.
    place("assembling-machine-1", -6.5, 9.5)
    feeding = place("inserter", -6.5, 7.5)
    assert feeding["drops_into"] == {
        "name": "assembling-machine-1",
        "position": {"x": -6.5, "y": 9.5},
    }
    # A pumpjack's oil leaves through its pipes, never onto the ground.
    put(world, "crude-oil", 7.5, -6.5, ", amount=300000")
    pumpjack = place("pumpjack", 7.5, -6.5)
    assert "drops_at" not in pumpjack
    assert "warnings" not in pumpjack


def items_in(world: World, entity: str, x: float, y: float, inventory: str) -> int:
    return world.lua(
        f"game.surfaces[1].find_entity('{entity}', {{{x}, {y}}})"
        f".get_inventory(defines.inventory.{inventory}).get_item_count()"
    )


def test_rates_match_what_the_machines_make(world: World) -> None:
    eei_grid(world)
    for x in range(2, 5):
        for y in range(-5, -2):
            put(world, "iron-ore", x + 0.5, y + 0.5, ", amount=1000")
    # A drill into a chest, an assembler making gears and a furnace smelting.
    put(world, "electric-mining-drill", 3.5, -3.5, ", direction=defines.direction.east")
    put(world, "wooden-chest", 5.5, -3.5)
    put(world, "assembling-machine-1", -1.5, -1.5)
    put(world, "stone-furnace", 7, 3)
    world.lua(
        "local s = game.surfaces[1] "
        "local a = s.find_entity('assembling-machine-1', {-1.5, -1.5}) "
        "a.set_recipe('iron-gear-wheel') a.insert{name = 'iron-plate', count = 100} "
        "local f = s.find_entity('stone-furnace', {7, 3}) "
        "f.insert{name = 'coal', count = 10} f.insert{name = 'iron-ore', count = 50}"
    )
    world.run_ticks(120)

    def rates(x: float, y: float) -> dict[str, Any]:
        return world.agent.call("inspect", {"x": x, "y": y})["rates"]

    assert rates(3.5, -3.5) == {"products": [{"name": "iron-ore", "per_s": 0.5}]}
    assert rates(-1.5, -1.5) == {
        "crafts_per_s": 1,
        "ingredients": [{"name": "iron-plate", "per_s": 2}],
        "products": [{"name": "iron-gear-wheel", "per_s": 1}],
    }
    assert rates(7, 3) == {
        "crafts_per_s": 0.3125,
        "ingredients": [{"name": "iron-ore", "per_s": 0.3125}],
        "products": [{"name": "iron-plate", "per_s": 0.3125}],
    }

    ore = items_in(world, "wooden-chest", 5.5, -3.5, "chest")
    gears = items_in(world, "assembling-machine-1", -1.5, -1.5, "crafter_output")
    plates = items_in(world, "stone-furnace", 7, 3, "crafter_output")
    world.run_ticks(1920)  # 32 s
    assert abs(items_in(world, "wooden-chest", 5.5, -3.5, "chest") - ore - 16) <= 1
    assert (
        abs(items_in(world, "assembling-machine-1", -1.5, -1.5, "crafter_output") - gears - 32) <= 1
    )
    assert abs(items_in(world, "stone-furnace", 7, 3, "crafter_output") - plates - 10) <= 1


def test_belt_capacity_and_fill_match_the_game(world: World) -> None:
    for x in range(-4, 0):
        east(world, "transport-belt", x + 0.5, 4.5)  # filled below
        east(world, "transport-belt", x + 0.5, 6.5)  # one item
        east(world, "transport-belt", x + 0.5, 8.5)  # empty
    east(world, "fast-transport-belt", 3.5, 4.5)
    east(world, "underground-belt", 3.5, 6.5, ", type='input'")
    east(world, "splitter", 3.5, 9)
    world.lua(
        "game.surfaces[1].find_entity('transport-belt', {-3.5, 6.5})"
        ".get_transport_line(1).insert_at(0.5, {name = 'iron-plate'})"
    )

    def item_x() -> float:
        return world.lua(
            "local s = game.surfaces[1] for x = -4, -1 do "
            "local line = s.find_entity('transport-belt', {x + 0.5, 6.5}).get_transport_line(1) "
            "for _, item in pairs(line.get_detailed_contents()) do "
            "return line.get_line_item_position(item.position).x end end"
        )

    # One item on an empty belt travels 1.875 tiles a second.
    started = item_x()
    world.run_ticks(60)
    assert item_x() - started == 1.875
    # Fed at the back of both lanes while nothing leaves the front, the run
    # packs: 4 items a lane on each tile, 8 a tile.
    for _ in range(24):
        world.lua(
            "local belt = game.surfaces[1].find_entity('transport-belt', {-3.5, 4.5}) "
            "for i = 1, 2 do local line = belt.get_transport_line(i) "
            "if line.can_insert_at_back() then line.insert_at_back{name = 'iron-plate'} end end"
        )
        world.run_ticks(8)

    def capacity(x: float, y: float) -> float:
        return world.agent.call("inspect", {"x": x, "y": y})["capacity_per_s"]

    runs = {
        e["from"]["y"]: e
        for e in world.agent.call("observe")["entities"]
        if e["type"] == "transport-belt" and "from" in e
    }
    assert runs[4.5]["lanes"] == {
        "left": [{"name": "iron-plate", "count": 16}],
        "right": [{"name": "iron-plate", "count": 16}],
    }
    assert runs[4.5]["fill"] == 1
    assert runs[6.5]["fill"] == pytest.approx(1 / 32, abs=0.01)
    assert runs[8.5]["fill"] == 0
    # 8 items a tile at 1.875 tiles a second.
    assert capacity(-3.5, 4.5) == 15
    assert capacity(3.5, 4.5) == 30
    assert capacity(3.5, 6.5) == 15
    assert capacity(3.5, 9) == 15


def test_observe_problems_finds_stalled_machines_past_the_nearest_50(world: World) -> None:
    # 60 chests nearer the agent than any machine, a furnace at work, and an
    # assembler with a recipe and no pole 20 tiles away.
    for x in range(-5, 5):
        for y in range(2, 8):
            put(world, "wooden-chest", x + 0.5, y + 0.5)
    put(world, "stone-furnace", -3, -3)
    put(world, "assembling-machine-1", 20.5, 0.5)
    world.lua(
        "local s = game.surfaces[1] "
        "local f = s.find_entity('stone-furnace', {-3, -3}) "
        "f.insert{name = 'coal', count = 5} f.insert{name = 'iron-ore', count = 20} "
        "s.find_entity('assembling-machine-1', {20.5, 0.5}).set_recipe('iron-gear-wheel')"
    )
    world.run_ticks(60)
    stalled = {
        "name": "assembling-machine-1",
        "type": "assembling-machine",
        "position": {"x": 20.5, "y": 0.5},
        "status": "not_plugged_in_electric_network",
    }

    # Looking around, the chests fill the 50 and the assembler is cut off.
    seen = world.agent.call("observe", {"radius": 24})
    assert seen["entities_not_shown"] > 0
    assert all(e.get("position") != stalled["position"] for e in seen["entities"])
    problems = world.agent.call("observe", {"problems": True})
    assert problems == {
        "position": {"x": 0, "y": 0},
        "radius": 32,
        "machines": 2,
        "entities": [stalled],
        "entities_not_shown": 0,
    }
    assert world.agent.call("observe", {"problems": True, "radius": 12})["entities"] == []
    assert cli(world, "observe", "--problems")["result"]["entities"] == [stalled]

    # Inserters waiting between swings in a working block are not problems:
    # one with nothing to take, one whose chest is full. The machines at
    # either end show what holds the block up.
    for x, plates in ((-8.5, 0), (-10.5, 1600)):
        put(world, "wooden-chest", x, -9.5)
        put(world, "wooden-chest", x, -7.5)
        put(world, "burner-inserter", x, -8.5)
        fuel(world, "burner-inserter", x, -8.5)
        if plates:
            world.lua(
                "local s = game.surfaces[1] "
                f"for _, y in pairs({{-9.5, -7.5}}) do s.find_entity('wooden-chest', {{{x}, y}})"
                f".insert{{name = 'iron-plate', count = {plates}}} end"
            )
    world.run_ticks(60)
    statuses = {world.agent.call("inspect", {"x": x, "y": -8.5})["status"] for x in (-8.5, -10.5)}
    assert statuses == {"waiting_for_source_items", "waiting_for_space_in_destination"}
    waiting = world.agent.call("observe", {"problems": True})
    assert waiting["machines"] == 4
    assert waiting["entities"] == [stalled]

    # 55 unpowered inserters nearer still: the nearest 50 problems show.
    for x in range(-5, 6):
        for y in range(10, 15):
            put(world, "inserter", x + 0.5, y + 0.5)
    world.run_ticks(1)
    many = world.agent.call("observe", {"problems": True})
    assert len(many["entities"]) == 50
    assert many["entities_not_shown"] == 6
    assert stalled not in many["entities"]
    shown = [(e["position"]["x"], e["position"]["y"]) for e in many["entities"]]
    away = [math.hypot(x, y) for x, y in shown]
    assert away == sorted(away)
    inserters = [(x + 0.5, y + 0.5) for x in range(-5, 6) for y in range(10, 15)]
    assert max(away) <= min(math.hypot(x, y) for x, y in inserters if (x, y) not in shown)
    with pytest.raises(FactobotError) as bad:
        world.agent.call("observe", {"problems": "yes"})
    assert bad.value.code == "bad_request"
