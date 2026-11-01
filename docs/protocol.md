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
| `bad_request` | The line was not a valid request, or used another protocol version. `id` is 0 when it could not be parsed. |
| `unknown_method` | No such method. |
| `game_error` | The game or the factobot mod rejected the call. |
| `unavailable` | The daemon could not reach the game. The `fac` CLI also uses this code when it cannot reach the daemon. |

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
    "mod_version": "0.1.0",
    "connected_players": 0
  }
}
```

## Dev methods

| Method | Params | Result |
|---|---|---|
| `lua` | `{"code": "<lua>"}` | The value of the code. Expressions return their value (`game.tick`); statements need `return`. Game objects come back as text such as `"[LuaSurface: nauvis]"`. Runtime and syntax errors are `game_error`. |
| `world_hash` | none | `{"tick", "entities", "hash"}`: an order-independent fingerprint of every entity on the main surface. Same seed plus same inputs at the same ticks gives the same hash. |
| `snapshot` | `{"path": "<absolute .zip>"}` | `{"path"}`. The server quits (saving), the save is copied to `path`, and the server starts again from it. |
| `reload` | none | `{}`. Restarts the server from its current state so mod code changes load. Factorio's `game.reload_mods()` does nothing in multiplayer, and the headless server is multiplayer. |
| `screenshot` | `{"x", "y", "zoom", "width", "height", "path"}`, all optional (defaults: map origin, zoom 1, 1280x720, `<run dir>/screenshots/`) | `{"path", "tick", "width", "height"}`. Renders the map with the camera client, without GUI, at noon lighting. Needs a daemon started with `--camera`; otherwise `unavailable`. |

## Daemon to mod

Internal to the daemon, documented here because the mod must match. The daemon sends `/factobot <method> <params as JSON>` (agent and harness methods) or `/factobot-dev <lua>` (the `lua` dev method) over RCON. The mod prints one JSON line, `{"ok": true, "result": ..., "tick": N}` or `{"ok": false, "error": "<message>", "tick": N}`, and refuses calls from players.
