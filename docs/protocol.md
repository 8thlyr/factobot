# Daemon protocol, version 1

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

The daemon creates a missing socket directory with mode 0700. It appends every call on either socket to `<run dir>/calls.jsonl`: `unix_ms`, `duration_ms`, `surface` (`agent` or `dev`), the game `tick` the mod answered at, `method`, `params` and the full `response`.

## Request

```json
{"v": 1, "id": 7, "method": "status", "params": null}
```

| Field | Type | Meaning |
|---|---|---|
| `v` | integer | Protocol version. The daemon rejects any other value with `bad_request`. |
| `id` | integer | Chosen by the client; echoed in the response. |
| `method` | string | See [Methods](#methods). |
| `params` | any | Method arguments; `null` or omitted when there are none. |

## Response

```json
{"v": 1, "id": 7, "ok": true, "result": {}}
{"v": 1, "id": 7, "ok": false, "error": {"code": "unknown_method", "message": "unknown method \"jump\""}}
```

| Error code | Meaning |
|---|---|
| `bad_request` | The line was not a valid request, used another protocol version, or had missing or out-of-range params. `id` is 0 when it could not be parsed. |
| `unknown_method` | No such method. |
| `rejected` | The game's rules forbid the action: out of reach, recipe locked, missing ingredients, nothing to mine. The message says which rule and by how much. |
| `game_error` | The game or the factobot mod failed to run the call (a bug, not a rule). |
| `unavailable` | The daemon could not reach the game, or the agent has no body. The `fac` CLI also uses this code when it cannot reach the daemon. |

## Agent methods

### `status`

No params. Returns:

```json
{
  "daemon": {"version": "0.1.0", "protocol": 1},
  "game": {
    "tick": 227,
    "tick_paused": false,
    "speed": 1,
    "game_version": "2.1.24",
    "mod_version": "0.4.0",
    "connected_players": 0
  }
}
```

The other agent methods act through the agent's body, a playerless `character` (decisions 30 to 37 and 39 to 42). Positions are map tiles `{"x", "y"}`, x east and y south. Every collection in a result is a JSON list, empty or not.

### Jobs

`walk`, `mine` and `craft` start a job and return it at once; the job then runs in game time. Walking and mining use the body, so starting either cancels the running one (`state: "cancelled"`, `error` says why). Crafts run in the character's hand-craft queue alongside them, first in first out.

A job is `{"id", "kind", "state", "started_tick", "ended_tick", "error"}` plus fields by kind. `state` is `running`, `done`, `failed` or `cancelled`; `ended_tick` and `error` appear once it has ended.

| Kind | Extra fields |
|---|---|
| `walk` | `target`, `position` (latest), `distance_walked` |
| `mine` | `target {"name", "position"}`, `count` (resources only), `mined` `[{"name", "count"}]`: what the inventory has gained of the target's products since the job started, so crafts that use those items meanwhile lower it |
| `craft` | `recipe`, `count`, `crafts_ahead` (crafts left in the queue until this job is done, its own included) |

| Method | Params | Result |
|---|---|---|
| `observe` | `{"radius"}` 1 to 32, default 10 | `{"position", "reach": {"build", "interact", "mine"}, "inventory": [{"name", "count"}], "crafting": [{"recipe", "count", "prerequisite"}], "jobs": [running jobs], "radius", "entities": [{"name", "type", "position", "distance", "item"}], "entities_not_shown", "resources": [{"name", "tiles", "amount", "nearest", "distance"}]}`. Entities are the nearest 50 within the radius other than resources and the agent; `item` names the item of an `item-on-ground`. Resources are summed per kind; water tiles are listed among them as `water`, with no `amount`. |
| `map` | none | `{"position", "patches": [{"name", "tiles", "amount", "nearest", "distance", "center", "area": {"left_top", "right_bottom"}}]}`: resource patches and water (`name` `water`, no `amount`) in explored chunks, nearest first. Tiles in touching chunks count as one patch. Explored chunks are freeplay's starting area (200 tiles around spawn) and the 5x5 chunks around every chunk the agent has entered. |
| `walk` | `{"x", "y", "within"}`; `within` 0 to 10, default 1; the target at most 500 tiles away | The job. The route comes from the game's pathfinder; the job ends within about `within` tiles of the target, fails with `no path` when nothing walkable reaches it or the pathfinder gives no route in 10 seconds, and fails with `stuck` after 2 seconds without progress. |
| `mine` | `{"x", "y", "count"}`; `count` 1 to 1000, default 1 | The job. Mines what the agent would select at that point. Resources, trees and rocks must be within `reach.mine` of their collision box; the agent's own buildings and items on the ground within `reach.interact` of their bounding box, else `rejected` (a point too far away for either is rejected without saying what is there). A mined building comes back to the inventory with everything it held. Fluids such as crude oil can't be mined by hand. Resources stop after `count` units, everything else when it is gone; a full inventory fails the job. |
| `craft` | `{"recipe", "count"}`; `count` 1 to 1000, default 1 | The job. `rejected` when the recipe is unknown, locked, needs a machine, or there are not enough ingredients for `count` crafts (intermediates included). |
| `job` | `{"id"}` | The job. |
| `jobs` | none | `{"running": [jobs]}` |
| `cancel` | `{"id"}` | The cancelled walk or mine job. Crafts can't be cancelled. |
| `place` | `{"item", "x", "y", "direction"}`; `direction` `north` (default), `east`, `south` or `west` | The placed building, as `inspect` shows it but without `distance`. Instant. The position snaps to the tile grid as the cursor does. `rejected` when the agent has none of the item, it isn't a building, its nearest edge would be more than `reach.build` away, or the game's manual build check fails (overlap, including with the agent; water; a mining drill with nothing to mine under it; an offshore pump not on the shore facing the water), with the reason. |
| `insert` | `{"x", "y", "item", "count"}`; `count` default all the agent carries | `{"inserted", "entity"}`. Instant. Into one of the agent's buildings within `reach.interact`; the game puts the item where it belongs (fuel slot, furnace input, chest) and `rejected` when the building can't take it. The gun and armor the agent has equipped stay on it and don't count as carried. |
| `take` | `{"x", "y", "item", "count"}`; both optional | `{"taken": [{"name", "count"}], "inventory_full", "entity"}`. Instant. With no `item`, takes everything in the building's output inventories (`chest`, `crafter_output`, `burnt_result`); with one, that item from any inventory. `count` caps the total. |
| `rotate` | `{"x", "y"}` | The building, as `inspect` shows it but without `distance`, turned a quarter clockwise. `rejected` when it can't turn. |
| `inspect` | `{"x", "y"}` within 32 tiles | `{"name", "type", "position", "distance", "direction", "status", "inventories": [{"name", "slots", "items"}], "recipe", "progress", "burning", "mining", "drops_into", "drops_at", "fluids": [{"name", "amount"}], "pipes_to": [{"name", "position"}], "amount", "item"}`; fields that don't apply to the entity are left out. `status` is the game's entity status (`working`, `no_fuel`, `no_power`, `no_input_fluid`, `no_ingredients`, `waiting_for_space_in_destination`, ...). A drill or inserter shows `drops_into` the entity its output goes into, or else `drops_at`, where it lands on the ground. An entity with fluid boxes shows its `fluids` and the entities its pipe connections join (`pipes_to`). `amount` is what a resource tile has left; `item` names the item of an `item-on-ground`. |
| `set_recipe` | `{"x", "y", "recipe"}` | `{"returned": [{"name", "count"}], "entity"}`. Instant. Sets what one of the agent's assembling machines within `reach.interact` makes; ingredients it held that the new recipe doesn't use come back to the inventory (spilled at the agent's feet if it is full). `rejected` for other buildings, unknown or locked recipes, and recipes the machine can't make. |
| `research` | `{"tech", "cancel"}`, both optional | `{"current": {"name", "progress"}, "queue", "available": [{"name", "unlocks", "cost": {"units", "packs_per_unit": [{"name", "count"}], "seconds_per_unit"}, "trigger"}], "researched"}`. `current` is left out when nothing is being researched; its `progress` runs from 0 to 1. With no `tech`, only the state: `available` lists technologies whose prerequisites are researched or queued; each has a lab `cost` or, for the ones that unlock when the force crafts or mines something, a `trigger` in words (`craft 1 lab`). With `tech`, adds it to the end of the research queue, behind any of its prerequisites already there; with `cancel: true`, takes it out, along with whatever was queued behind it as a prerequisite. `rejected` for unknown technologies, trigger technologies, prerequisites neither researched nor queued (named), researched ones, ones already in the queue, a `cancel` of one not in the queue, and a technology the engine's queue won't take. |
| `wait` | `{"id", "timeout"}`; `timeout` 0 to 600 s, default 60 | The job once it is no longer running, or when `timeout` seconds of real time have passed (then still `running`). Handled by the daemon, which polls the job; the game keeps running. |

## Dev methods

| Method | Params | Result |
|---|---|---|
| `lua` | `{"code": "<lua>"}` | The value of the code. Expressions return their value (`game.tick`); statements need `return`. Game objects come back as text such as `"[LuaSurface: nauvis]"`. Runtime and syntax errors are `game_error`. |
| `world_hash` | none | `{"tick", "entities", "hash"}`: an order-independent fingerprint of every entity on the main surface. Same seed plus same inputs at the same ticks gives the same hash. |
| `milestones` | none | `{"tick", "packs": [{"name", "made_by_hand", "made_by_machine", "used_by_labs", "first_automated_research", "machine_made_by_minute"}]}`, one entry per science pack in the lab's order (decision 43). `made_by_machine` is the force's production of the pack less what the agent hand-crafted; `used_by_labs` is what labs have used up. `first_automated_research` is the tick on which labs first used up more packs than were ever hand-crafted, so one of them was machine-made; it is left out until then, and the mod notices it at the start of the next tick. `machine_made_by_minute[k]` is how many packs machines had made by the start of tick 3600·(k+1). |
| `snapshot` | `{"path": "<absolute .zip>"}` | `{"path"}`. The server quits (saving), the save is copied to `path`, and the server starts again from it. |
| `reload` | none | `{}`. Restarts the server from its current state so mod code changes load. Factorio's `game.reload_mods()` does nothing in multiplayer, and the headless server is multiplayer. |
| `screenshot` | `{"x", "y", "zoom", "width", "height", "path"}`, all optional (defaults: map origin, zoom 1, 1280x720, `<run dir>/screenshots/`) | `{"path", "tick", "width", "height"}`. Renders the map with the camera client, without GUI, at noon lighting. Needs a daemon started with `--camera`; otherwise `unavailable`. |

## Daemon to mod

Internal to the daemon, documented here because the mod must match. The daemon sends `/factobot <method> <params as JSON>` (agent and harness methods) or `/factobot-dev <lua>` (the `lua` dev method) over RCON. The mod prints one JSON line, `{"ok": true, "result": ..., "tick": N}` or `{"ok": false, "error": "<message>", "code": "<code>", "tick": N}`, and refuses calls from players. `code` is `rejected`, `bad_request` or `unavailable` when the caller or the world state caused the error, and absent for mod bugs, which the daemon reports as `game_error`. Lua writes an empty list as `{}`, so the daemon turns every empty object in an agent result or the dev `milestones` result into `[]`.
