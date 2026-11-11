# factobot

A benchmark where AI agents play Factorio through a command line: they read game state, walk, mine, craft, build and research under the same limits a human player has, while the game runs in real time.

Status: early development. The daemon starts a pinned Factorio headless server with the factobot mod. The agent has a body and can look around (`fac observe`, `fac inventory`, `fac map`, `fac inspect`), walk, mine and hand-craft, place buildings, fuel, load and empty them, set assembler recipes, research and launch rockets (`fac launch`), with the game's own speeds, reach, craft times and tech tree. The mod records milestones, among them when labs first research with machine-made science packs and the tick of the first rocket launch, and the first ladder stage, a fresh map to automated red science, runs in Inspect AI and is scored from that tick. The later stages need starting saves; `docs/decisions.md` has the plan. `python -m factobot.report` turns run directories into a markdown and HTML leaderboard.

```console
$ uv run --project python --extra anthropic inspect eval factobot/red_science --model anthropic/<model> -M max_retries=0 -T 'seeds=[1]'
```

```console
$ fac walk -38.5,-2.5 --wait
{"hud":{"free_slots":76,"research":"none","time":"0:00:04"},"id":1,"ok":true,"result":{"distance_walked":38.31,"ended_tick":276,"id":1,"kind":"walk","position":{"x":-37.31,"y":-2.43},"started_tick":17,"state":"done","target":{"x":-38.5,"y":-2.5}},"v":3}
$ fac mine -38.5,-2.5 --count 2 --wait
{"hud":{"free_slots":75,"research":"none","time":"0:00:08"},"id":1,"ok":true,"result":{"count":2,"ended_tick":520,"id":2,"kind":"mine","mined":[{"count":2,"name":"iron-ore"}],"started_tick":278,"state":"done","target":{"name":"iron-ore","position":{"x":-38.5,"y":-2.5}}},"v":3}
$ fac craft iron-gear-wheel --count 5
{"error":{"code":"rejected","message":"can hand-craft 4 iron-gear-wheel right now, not 5; one craft needs iron-plate 2 (have 8)"},"hud":{"free_slots":75,"research":"none","time":"0:00:09"},"id":1,"ok":false,"v":3}
```

Every answer carries `hud`, what a player's screen always shows: the game clock, free inventory slots, the research bar, and warnings when research stands still, power runs short or machines in view show a warning icon.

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
