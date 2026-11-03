# Daemon protocol, version 2

Every factobot client (the `fac` CLI, the Python package, the MCP server) talks to the daemon with this protocol. The Rust types in `crates/factobot/src/protocol.rs` are the reference implementation; change both together and bump the version on any breaking change.

## Transport

Newline-delimited JSON over Unix stream sockets. A connection carries any number of requests; the daemon answers each one, in order, with one line.

The daemon listens on two sockets that speak the same protocol:

| Socket | Who gets it | Methods |
|---|---|---|
| Agent socket | Agents (through `fac`) and the harness | [Agent methods](#agent-methods) |
| Dev socket | The harness and developers only; never mounted into an agent sandbox | Agent methods plus [dev methods](#dev-methods) |

Agent socket path, first match wins:

1. `--socket` flag (CLI) or the `socket_path` argument (Python).
2. `FACTOBOT_SOCKET`.
3. `$XDG_RUNTIME_DIR/factobot/fac.sock`.
4. `$TMPDIR/factobot-$USER/factobot/fac.sock`.

Dev socket path: `--dev-socket`, then `FACTOBOT_DEV_SOCKET`, then `dev.sock` in the agent socket's directory. Because the default puts both sockets in one directory, an agent sandbox must mount the agent socket file alone (or the harness must pass a separate `--dev-socket`); the separation rests on that.

The daemon creates a missing socket directory with mode 0700. It appends every call on either socket to `<run dir>/calls.jsonl`: `unix_ms`, `duration_ms`, `surface` (`agent` or `dev`), the game `tick` the mod answered at (for rejected and failed calls too; null when the call never reached the mod, its reply was unreadable, or the call was a dev `screenshot`, whose result carries the tick), `method`, `params` and the full `response`.

## Request

```json
{"v": 2, "id": 7, "method": "status", "params": null}
```

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | Protocol version. The daemon rejects any other value with `bad_request`. |
| `id` | integer | Chosen by the client; echoed in the response. |
| `method` | string | See [Methods](#methods). |
| `params` | any | Method arguments; `null` or omitted when there are none. |

## Response

```json
{"v": 2, "id": 7, "ok": true, "result": {}}
{"v": 2, "id": 7, "ok": false, "error": {"code": "unknown_method", "message": "unknown method \"jump\""}}
```

| Error code | Meaning |
|---|---|
| `bad_request` | The line was not a valid request, used another protocol version, or had missing or out-of-range params. `id` is 0 when it could not be parsed. |
| `unknown_method` | No such method. |
| `rejected` | The game's rules forbid the action: out of reach, recipe locked, missing ingredients, nothing to mine. The message says which rule and by how much. An out-of-reach message ends `; you are at X, Y; from X2, Y2 you could reach it`: the point on the straight line from the target to the agent 1.5 tiles inside that reach, so a walk there ending within its default 1 tile reaches (decision 56). It is geometry only and may fall in a building or water. |
| `game_error` | The game or the factobot mod failed to run the call (a bug, not a rule). |
| `unavailable` | The daemon could not reach the game, or the agent has no body. The `fac` CLI also uses this code when it cannot reach the daemon. |

## Agent methods

### `status`

No params. Returns:

```json
{
  "daemon": {"version": "0.1.0", "protocol": 2},
  "game": {
    "tick": 227,
    "tick_paused": false,
    "speed": 1,
    "game_version": "2.1.24",
    "mod_version": "0.5.0",
    "connected_players": 0
  }
}
```

The other agent methods act through the agent's body, a playerless `character` (decisions 30 to 37, 39 to 42 and 49 to 61). Positions are map tiles `{"x", "y"}`, x east and y south. Every collection in a result is a JSON list, empty or not.

### Jobs

`walk`, `mine`, `craft` and `place_line` start a job and return it at once; the job then runs in game time. Walking, mining and placing a line use the body, so starting any of them cancels the running one (`state: "cancelled"`, `error` says why). Crafts run in the character's hand-craft queue alongside them, first in first out.

A job is `{"id", "kind", "state", "started_tick", "ended_tick", "error"}` plus fields by kind. `state` is `running`, `done`, `failed` or `cancelled`; `ended_tick` and `error` appear once it has ended.

| Kind | Extra fields |
|---|---|
| `walk` | `target`, `position` (latest), `distance_walked` |
| `mine` | `target {"name", "position"}`, `count` (resources only), `mined` `[{"name", "count"}]`: what the inventory has gained of the target's products since the job started, so crafts that use those items meanwhile lower it |
| `craft` | `recipe`, `count`, `used` `[{"name", "count"}]` (what the craft took from the inventory when it was queued: ingredients, including intermediates the agent carried, which the game uses before it crafts more), `crafts_ahead` (crafts left in the queue until this job is done, its own included), and while it runs `eta_tick`: the tick it should be done on, from the craft time of each craft ahead at the character's crafting speed |
| `place_line` | `item`, `from`, `to` (the snapped first end and the last building, which is the snapped far end unless the line stops one step short of it), `direction`, `tiles` (buildings the line has), `placed` (put down by this job), `already_there` (the same building facing the same way was there, nothing used), `next` (where the next one goes; left out once all are down), `position` (latest), `distance_walked`, and `stopped_short` once every building is down but the walk beside the line couldn't reach the far end: why, and how many tiles the body stands from the last building |

| Method | Params | Result |
|---|---|---|
| `observe` | `{"radius"}` 1 to 32, default 10 | `{"position", "reach": {"build", "interact", "mine"}, "inventory": [{"name", "count"}], "crafting": [{"recipe", "count", "prerequisite"}], "jobs": [running jobs], "radius", "entities": [{"name", "type", "position", "direction", "status", "item", "underground", "paired_with", "items"}], "entities_not_shown", "resources": [{"name", "tiles", "amount", "nearest", "distance"}]}`. Entities are the nearest 50 within the radius, nearest first, other than resources, the agent and scenery (corpses such as tree stumps and remnants); fish in the water (type `fish`) are included. Fields that don't apply are left out: `direction` is shown for buildings that face a way; `status` is the game's entity status, as in `inspect`, for machines whose status a player sees as an icon (assemblers, furnaces, drills, inserters, labs, boilers, steam engines, pumps and the like); `item` names the item of an `item-on-ground`; an underground belt shows `underground` and `paired_with` as `inspect` does. A straight run of two or more transport belts of one name facing one way, each feeding the next, is one entry with `from` and `to` (its first and last tile in the direction items travel) and `tiles` in place of `position`, and counts as one of the 50. A belt run, underground belt or splitter with items on it shows `items` `[{"name", "count"}]`: the total of each item lying on its tiles, both lanes together (decision 62); `inspect` gives one building's lanes. Resources are summed per kind; water tiles are listed among them as `water`, with no `amount`. |
| `inventory` | `{"items"}` optional, a list of item names | `{"inventory": [{"name", "count"}]}`: the agent's main inventory, as in `observe`, or only the named items in the order given, with count 0 for one it has none of. `rejected` for a name that is no item. |
| `map` | none | `{"position", "patches": [{"name", "tiles", "amount", "nearest", "distance", "center", "area": {"left_top", "right_bottom"}}]}`: resource patches and water (`name` `water`, no `amount`) in explored chunks, nearest first. Tiles in touching chunks count as one patch. Explored chunks are freeplay's starting area (200 tiles around spawn) and the 5x5 chunks around every chunk the agent has entered. |
| `walk` | `{"x", "y", "within"}`; `within` 0 to 10, default 1; the target at most 500 tiles away | The job. The route comes from the game's pathfinder; the job is `done` once the body is within `within` tiles of the target or at the end of the route, which counts as reached when the body is within half a tile of it and gets no nearer for half a second (the pathfinder can end a route on a point the body can't quite stand on, beside a rock). It fails with `no path` when nothing walkable reaches the target or the pathfinder gives no route in 10 seconds, and with `stuck` and the distance left to the target after 2 seconds without getting nearer the next point of its route, walking in circles included (decision 57). The `no path` error says why as near as the mod can tell, from the tiles the pathfinder routes through (those where the character fits standing at the centre, joined side to side, or corner to corner past two obstacles where it fits at the corner point): the agent is enclosed (with the tiles of room it has and the obstacle nearest the target that it can mine, or the nearest one when it can mine none), or, for a target on the explored map, the target is in a building or water or the target is enclosed (with the obstacle nearest the agent). |
| `mine` | `{"x", "y", "count"}`; `count` 1 to 1000, default 1 | The job. Mines what the agent would select at that point. Resources, trees and rocks must be within `reach.mine` of their collision box; fish, the agent's own buildings and items on the ground within `reach.interact` of their bounding box, else `rejected` (a point too far away for either is rejected without saying what is there). A fish gives 5 `raw-fish` after 0.8 s. A mined building comes back to the inventory with everything it held. Fluids such as crude oil can't be mined by hand. Resources stop after `count` units, everything else when it is gone; a full inventory fails the job. |
| `craft` | `{"recipe", "count"}`; `count` 1 to 1000, default 1 | The job. The ingredients leave the inventory at once, and `used` lists them (decision 60). `rejected` when the recipe is unknown, locked, needs a machine, or there are not enough ingredients for `count` crafts (intermediates included). |
| `job` | `{"id"}` | The job. |
| `jobs` | none | `{"running": [jobs]}` |
| `cancel` | `{"id"}` | The cancelled walk, mine or place_line job. Crafts can't be cancelled. |
| `place` | `{"item", "x", "y", "direction", "belt_type"}`; `direction` `north` (default), `east`, `south` or `west`; `belt_type` `input` (default) or `output`, for underground belts only | The placed building, as `inspect` shows it but without `distance`, plus `enclosed` when it closed the room the agent stands in. Instant. The position snaps to the tile grid as the cursor does. An underground belt is the entrance (`input`) or the exit (`output`) of a pair; both ends take the direction items travel, and the exit goes further along that way (at most 4 tiles between the ends for `underground-belt`). `rejected` when the agent has none of the item, it isn't a building, its nearest edge would be more than `reach.build` away, or the game's manual build check fails (overlap, including with the agent; water; a mining drill with nothing to mine under it; an offshore pump not on the shore facing the water), with the reason. `belt_type` on anything but an underground belt is `bad_request`. When the same building of the agent's already stands at that position facing that way (for an underground belt, as the same end), the result is that building with `already_there: true` and nothing is used up; facing another way, it is `rejected` with a hint to rotate it (or, for an underground belt, to mine and place it again). `enclosed` (decision 61) says, as `you are enclosed: no walkable route leaves your position now (about 7 tiles of room); mine this small-electric-pole, or another building around you, to get out`, that the room `walk` would explain a missing route with (the tiles the pathfinder routes through) has no way out now, and the new building is one of its walls. A room that reaches 1600 tiles or unexplored map counts as open. |
| `place_line` | `{"item", "x", "y", "to_x", "to_y", "direction", "spacing"}`; `direction` as for `place`, default the way the line runs from `x, y` to `to_x, to_y` (north for a single tile); `spacing` 1 to 64 tiles from one building to the next, default the building's length along the line | The job. Places a straight line of a building from the first end to the second, as a player drags it while running (decision 52). Both ends snap as `place` snaps them and must then share x or y; the line is at most 500 tiles long. With a spacing that doesn't divide the length, the last gap is shorter, so the line ends at the snapped `to_x, to_y` end, unless that gap is shorter than the building, which would overlap the one before: then the line ends one step short of it. Buildings go down in order, each as soon as it is in `reach.build`, one item each; the same building already there facing the same way counts as `already_there`. The body walks a lane 1.5 tiles beside the line, on the side it starts on, along a route from the pathfinder, to beside the last building, and keeps walking after the last one is down: the job is `done` when the body stands within 1 tile of the lane's far end. If that walk stops (`stuck`, `no path`) after every building is down, the job is still `done` and `stopped_short` says why and how far the body is from the last building, as `stuck: no progress for 2 seconds; you are 6.2 tiles from the last one`. Before then it fails where it stops, with the reason and `placed N of M; the next goes at X, Y`: `you ran out of <item>`, the build check's reason (`blocked by tree-01 at ...`), `stuck`, `no path`, or `the walk beside the line ended out of build reach of the next one`. `rejected` at once when the first one is out of `reach.build`, the agent has none of the item, or the item is an underground belt; ends not in a straight line are `bad_request`. |
| `insert` | `{"x", "y", "item", "count"}`; `count` default all the agent carries | `{"inserted", "short", "entity"}`. Instant. Into one of the agent's buildings within `reach.interact`; the game puts the item where it belongs (fuel slot, furnace input, chest, assembler input, module slots, a rocket silo's input or its rocket's payload) and `rejected` when the building can't take it. Asking for more than the agent carries hands over what it has, as a ctrl-click does, and `short` says how many it was missing (left out when it had enough); carrying none is `rejected`. `inserted` can be less than asked when the building fills up. Modules go only where the machine and its recipe allow all their effects; the rejection says which effect is refused, or that the module slots are full or missing. A rocket silo takes its payload (`raw-fish`, `satellite`) while the rocket is still being built. The gun and armor the agent has equipped stay on it and don't count as carried. |
| `take` | `{"x", "y", "item", "count"}`; `item` and `count` optional | `{"taken": [{"name", "count"}], "inventory_full", "entity"}`. Instant. With no `item`, takes everything in the building's output inventories (`chest`, `crafter_output`, `burnt_result`); with one, that item from any inventory. On a transport belt, underground belt or splitter it picks up what lies on that building's lanes instead, everything or the one item (decision 62). `count` caps the total. `rejected` when there is nothing to take; the message then says what the machine is doing: what it is making and in about how many ticks the next one is done, or its status (`no_fuel`, `no_ingredients`, ...). For a belt it says the belt has nothing, or none of the item, on it. |
| `rotate` | `{"x", "y"}` | The building, as `inspect` shows it but without `distance`, turned a quarter clockwise. An underground belt turns around instead, as in the game: an entrance becomes an exit facing the opposite way, and an exit an entrance; one end of a joined pair turns the other with it. `rejected` when it can't turn. |
| `inspect` | `{"x", "y"}` within 32 tiles | `{"name", "type", "position", "distance", "direction", "status", "inventories": [{"name", "slots", "items"}], "recipe", "progress", "burning", "mining", "drops_into", "drops_at", "fluids": [{"name", "amount"}], "pipes_to": [{"name", "position"}], "amount", "item", "rocket": {"status", "parts", "parts_required", "payload": [{"name", "count"}]}, "underground", "paired_with": {"name", "position"}, "power": {"demand_kw", "capacity_kw", "satisfaction"}}`; fields that don't apply to the entity are left out. `status` is the game's entity status (`working`, `no_fuel`, `no_power`, `no_input_fluid`, `no_ingredients`, `waiting_for_space_in_destination`, ...), except that a machine connected to no generator, because it is in no pole's supply area or its poles have no generator, shows `not_plugged_in_electric_network` where the game says `no_power`, as the plug icon over it shows a player; `no_power` then means its network's generators can't run it (decision 59). A drill or inserter shows `drops_into` the building its output goes into (a belt, or one of the agent's buildings with an inventory, whose selection box holds the drop point), whether or not it is running yet, or else `drops_at`, where its output lands on the ground because nothing is there (decision 54). An entity with fluid boxes shows its `fluids` and the entities its pipe connections join (`pipes_to`). `amount` is what a resource tile has left; `item` names the item of an `item-on-ground`. A rocket silo shows `rocket`: `status` is the game's silo status (`building_rocket`, then the rocket rising through `doors_opening`, `rocket_rising` and `arms_advance` to `rocket_ready`, then `launch_starting` and on through `rocket_flying` to `doors_closing`), `parts` the rocket parts made toward the rocket being built (back to 0 once it stands in the silo), and `payload` what the rocket will carry. An underground belt shows which end it is, `underground` (`input` or `output`), and the other end of its pair, `paired_with`, once there is one. An electric pole, and any machine on an electric network, shows `power`, what hovering a pole of that network shows (decision 55): `demand_kw`, what its machines ask for, `capacity_kw`, what its steam engines, turbines and solar panels can give (accumulators count only what they gave), and `satisfaction`, the share of the demand met from 0 to 1 (left out when nothing asks); below 1 the machines run slower and show `low_power`. Taken from the engine's last electric update. A machine in reach of no pole has no `power`. |
| `set_recipe` | `{"x", "y", "recipe"}` | `{"returned": [{"name", "count"}], "entity"}`. Instant. Sets what one of the agent's assembling machines within `reach.interact` makes; ingredients it held that the new recipe doesn't use come back to the inventory (spilled at the agent's feet if it is full). `rejected` for other buildings, unknown or locked recipes, and recipes the machine can't make. |
| `research` | `{"tech", "cancel", "show", "researched"}`, all optional | With no `tech`, the state: `{"current": {"name", "progress"}, "queue", "available": [{"name", "unlocks", "leads_to", "cost": {"units", "packs", "seconds_per_unit"}, "trigger"}], "researched"}`. `current` is left out when nothing is being researched; its `progress` runs from 0 to 1. `available` lists technologies whose prerequisites are researched or queued; each has a lab `cost` (`units` of `seconds_per_unit` each, every unit taking one of each science pack in `packs`) or, for the ones that unlock when the force crafts or mines something, a `trigger` in words (`craft 1 lab`), and `leads_to` names the technologies that have it as a prerequisite. `researched` is how many technologies are researched; with `researched: true` the result also has `researched_names`. With `tech`, adds it to the end of the research queue, behind any of its prerequisites already there, and returns `{"current", "queue"}`; with `cancel: true`, takes it out, along with whatever was queued behind it as a prerequisite, and returns the same. With `show: true`, returns the technology without touching the queue, as the tech tree screen shows it: `{"name", "state", "unlocks", "leads_to", "cost", "trigger", "prerequisites", "needs"}`, where `state` is `researched`, `current`, `queued`, `available` or `locked` and `needs` lists every prerequisite, all the way back, that is neither researched nor queued, each after its own prerequisites; it can include technologies that unlock by an action rather than labs, and `show` on one of those gives its `trigger`. `rejected` for unknown technologies (with `show` too); with `cancel`, for one not in the queue; and when queueing, for trigger technologies, prerequisites neither researched nor queued (named), researched ones, ones already in the queue, a full queue (it holds at most 7 technologies, the current one included), and a technology the engine's queue won't take. |
| `launch` | `{"x", "y"}` | `{"launched": [{"name", "count"}], "entity"}`. Instant. Launches the rocket from one of the agent's rocket silos within `reach.interact`, as the silo's Launch button does. `rejected` when it isn't a rocket silo, the rocket isn't built yet (the message gives the parts, such as 37/100), it is still rising into launch position, a launch is already under way, or the rocket has no payload (the game's button doesn't launch an empty rocket). The game counts the launch when the rocket reaches space, about 19 s later. |
| `wait` | `{"id", "timeout"}`; `timeout` 0 to 600 s, default 60 | The job once it is no longer running, or when `timeout` seconds of real time have passed (then still `running`). Handled by the daemon, which polls the job; the game keeps running. |

## Dev methods

| Method | Params | Result |
|---|---|---|
| `lua` | `{"code": "<lua>"}` | The value of the code. Expressions return their value (`game.tick`); statements need `return`. Game objects come back as text such as `"[LuaSurface: nauvis]"`. Runtime and syntax errors are `game_error`. |
| `world_hash` | none | `{"tick", "entities", "hash"}`: an order-independent fingerprint of every entity on the main surface. Same seed plus same inputs at the same ticks gives the same hash. |
| `milestones` | none | `{"tick", "packs": [{"name", "made_by_hand", "made_by_machine", "used_by_labs", "first_automated_research", "machine_made_by_minute"}], "rocket_launched_tick"}`, one entry per science pack in the lab's order (decision 43). `made_by_machine` is the force's production of the pack less what the agent hand-crafted; `used_by_labs` is what labs have used up. `first_automated_research` is the tick on which labs first used up more packs than were ever hand-crafted, so one of them was machine-made; it is left out until then, and the mod notices it at the start of the next tick. `machine_made_by_minute[k]` is how many packs machines had made by the start of tick 3600·(k+1). `rocket_launched_tick` is the tick the first rocket reached space (the game's `on_rocket_launched`, decision 49), or null before then. |
| `snapshot` | `{"path": "<absolute .zip>"}` | `{"path"}`. The server quits (saving), the save is copied to `path`, and the server starts again from it. |
| `reload` | none | `{}`. Restarts the server from its current state so mod code changes load. Factorio's `game.reload_mods()` does nothing in multiplayer, and the headless server is multiplayer. |
| `screenshot` | `{"x", "y", "zoom", "width", "height", "path"}`, all optional (defaults: map origin, zoom 1, 1280x720, `<run dir>/screenshots/`) | `{"path", "tick", "width", "height"}`. Renders the map with the camera client, without GUI, at noon lighting. Needs a daemon started with `--camera`; otherwise `unavailable`. |

## Daemon to mod

Internal to the daemon, documented here because the mod must match. The daemon sends `/factobot <method> <params as JSON>` (agent and harness methods) or `/factobot-dev <lua>` (the `lua` dev method) over RCON. The mod prints one JSON line, `{"ok": true, "result": ..., "tick": N}` or `{"ok": false, "error": "<message>", "code": "<code>", "tick": N}`, and refuses calls from players. `code` is `rejected`, `bad_request` or `unavailable` when the caller or the world state caused the error, and absent for mod bugs, which the daemon reports as `game_error`. Lua writes an empty list as `{}`, so the daemon turns every empty object in an agent result or the dev `milestones` result into `[]`. Lua can't write a null either, so the daemon adds `rocket_launched_tick: null` to the `milestones` result when the mod leaves it out.
