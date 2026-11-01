# Daemon protocol, version 1

Every factobot client (the `fac` CLI, the Python package, the MCP server) talks to the daemon with this protocol. The Rust types in `crates/factobot/src/protocol.rs` are the reference implementation; change both together and bump the version on any breaking change.

## Transport

Newline-delimited JSON over a Unix stream socket. A connection carries any number of requests; the daemon answers each one, in order, with one line.

Socket path, first match wins:

1. `--socket` flag (CLI) or the `socket_path` argument (Python).
2. `FACTOBOT_SOCKET`.
3. `$XDG_RUNTIME_DIR/factobot/fac.sock`.
4. `$TMPDIR/factobot-$USER/factobot/fac.sock`.

The daemon creates the socket's directory with mode 0700.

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

## Methods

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

## Daemon to mod

Internal to the daemon, documented here because the mod must match. The daemon sends `/factobot <method> <params as JSON>` over RCON. The mod prints one JSON line, `{"ok": true, "result": ...}` or `{"ok": false, "error": "<message>"}`, and refuses calls from players.
