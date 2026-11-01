# factobot

A benchmark where AI agents play Factorio through a command line: they read game state, walk, mine, craft, build and research under the same limits a human player has, while the game runs in real time.

Status: early development. The daemon starts a pinned Factorio headless server with the factobot mod, and `fac status` reports live game state through it. The action and observation commands, the Inspect AI tasks and the scoring come next; `docs/decisions.md` has the plan.

```console
$ fac status
{"id":1,"ok":true,"result":{"daemon":{"protocol":1,"version":"0.1.0"},"game":{"connected_players":0,"game_version":"2.1.24","mod_version":"0.1.0","speed":1,"tick":165,"tick_paused":false}},"v":1}
```

## How it fits together

```mermaid
flowchart LR
  A[agent, sandboxed] -->|fac CLI| D[fac daemon]
  P[Python / Inspect AI] -->|socket protocol| D
  D -->|RCON| S[Factorio headless server]
  S --- M[factobot Lua mod]
```

- [`docs/decisions.md`](docs/decisions.md): architecture and benchmark decisions.
- [`docs/research.md`](docs/research.md): prior work (FLE, autorio and others) and feasibility notes.
- [`docs/protocol.md`](docs/protocol.md): the daemon socket protocol.
- [`docs/development.md`](docs/development.md): setup and day-to-day commands.

## License

Licensed under either of [Apache License 2.0](LICENSE-APACHE) or [MIT](LICENSE-MIT), at your option.

Factorio is a trademark of Wube Software. factobot downloads the game at runtime and never redistributes it.
