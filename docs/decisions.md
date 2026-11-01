# Architecture decisions

Decided 2026-11-01. Background is in `research.md`.

| # | Topic | Decision | Notes |
|---|---|---|---|
| 1 | Base | Fresh build | Our own mod, daemon and CLI. Borrow patterns from FLE's Lua (MIT) and autorio's design: real walking and harness-observed scoring. |
| 2 | Timing | Real-time, game speed 1 | The game runs continuously, so thinking time costs game time. Actions are async: commands start walking, mining or crafting and return a job ID, and the agent can poll or wait on it. Results record game ticks and wall-clock time separately; the model's speed is part of the score. Changed from turn-based on 2026-11-01: pausing made thinking free and time unrealistic. |
| 3 | Actions | Player-like | Real walking (`walking_state` along pathfinder routes), reach limits, real mining and craft times, fog of war. No auto-routing helpers: the agent places belts itself, tile by tile or by blueprint. |
| 4 | Vision | Both, as tracks | A synthetic top-down render is the cheap default. Real screenshots come from an Xvfb spectator client (`take_screenshot{by_player=...}`). Text state is always available. |
| 5 | Menus | API stand-ins first | The first release exposes craft, research and set-recipe as commands, with structured state that resembles the menus. Phase 2: evaluate czp3009/factorio-mcp injection as a separate real-UI track. |
| 6 | Host | Headless server + optional spectator | The free headless server is the source of truth. A graphical spectator joins only when the vision track is on. Text-only runs need no game license. |
| 7 | Interface | CLI first | `fac <verb>` commands that return JSON. An MCP wrapper over the same daemon API comes later. The agent's sandbox exposes only the CLI, not harness code or RCON. |
| 8 | Game | Factorio 2.1.24 (stable on 2026-11-01), base game only | Pinned with its checksums in `mise.toml`. Space Age, Quality and Elevated Rails are disabled in the generated `mod-list.json`. |
| 9 | Enemies | Peaceful, with no enemy bases, for the first release | Combat tasks come later. |
| 10 | Infra | Develop on jcnuc, run evals on anvil | jcnuc has a display for watching the game. Game binaries are downloaded at runtime and never baked into images. |
| 11 | Language | Rust core + thin Python layer | One Rust binary holds the daemon (RCON, jobs, telemetry, process supervision, synthetic renderer, screenshots), the `fac` CLI and the MCP server. A Python package contains the Inspect AI tasks, scorers and leaderboard tools, and acts as a plain client of the daemon's versioned JSON socket API (no PyO3). The mod stays Lua. MCP via `rmcp` (official SDK, spec 2026-07-28). FLE's Python renderer (MIT) is the reference for a Rust port. autorio, czp3009/factorio-mcp and factorioctl have no license, so we take ideas from them only. |
| 12 | RCON client | Our own, about 150 lines in `crates/factobot/src/rcon.rs` | The `factorio-rcon` crate (0.1.0, 224 downloads) was too young to depend on. Probed on 2.1.24: Factorio answers each command with exactly one packet regardless of size (300 KB tested) and ignores the empty end-of-response marker, so responses are matched by packet id. |
| 13 | Agent-facing interface | Binary `fac`, crate `factobot` | Every command prints one JSON object. The daemon calls the mod through the `/factobot` console command, never `/c` or `/sc` (those disable achievements and need a repeated first call). |
| 14 | Repo, CI and license | `8thlyr/factobot`, private until launch; CI on the repo's self-hosted runner on anvil; MIT OR Apache-2.0 | The runner (`factobot-home-1`, label `factobot`) runs as the `actions-factobot` user, following the bladeaiui and nexus runners. |
| 15 | Launch scope | Leaderboard of current frontier models, flagship rocket-run video, technical report, live viewer website | Eval API budget $500-2,000. |
| 25 | Harness debug channel | A second daemon socket (`dev.sock`) with `lua`, `world_hash`, `snapshot` and `reload`; agents only get the agent socket | Developers and tests need to read and set any game state; agents must not. Agent sandboxes mount the agent socket file alone, since the default puts `dev.sock` beside it. `reload` restarts the server from its save because `game.reload_mods()` does nothing in multiplayer, and the headless server is multiplayer. The daemon exits non-zero if the server dies outside a restart. |
| 26 | Mod type checking | lua-language-server checks the mod against types generated from Factorio's own API docs by FMTK 2.1.9 | API misuse fails lint before it reaches the game. FMTK is the standard Factorio mod toolkit (justarandomgeek); it has few npm downloads because most people install it as a VS Code extension. |
| 27 | Freeplay start | The mod turns off freeplay's crash site wreck and intro, and charts freeplay's starting area itself when the map is created | Freeplay builds the wreck and charts the start when the first player is created, so the world depended on whether a camera, viewer or agent joined first; a live test caught the world hash changing. The wreck's items still go to the player's inventory, so the starting resources are the same. |
| 28 | Watching and screenshots | Graphical spectator clients: a camera on a private Xvfb (Mesa llvmpipe) for screenshots, and a viewer window for people; the mod removes the body of every player | The headless server can't render. Spectators without characters keep the world unchanged, which a live test checks with the world hash. They connect over the game port with user verification off, so no account token goes near them. |
| 29 | Agent playtests | Claude Code headless, restricted to `fac` commands, in an empty workspace with no host settings, CLAUDE.md, skills or MCP; the agent's `fac` refuses harness subcommands | Finds usability problems in commands before the benchmark. It is a development check; the benchmark itself will need a real sandbox. |
| 30 | Agent body | A `character` entity the mod creates when the map is created, with no player attached, at the spawn point with freeplay's starting items | The headless server has no player to use. Probed on 2.1.24: a playerless character walks at the normal 0.15 tiles/tick through `walking_state`, mines through `mining_state` at the character's 0.5 mining speed and `resource_reach_distance` 2.7, and hand-crafts through `begin_crafting` with intermediates queued automatically, so the engine enforces speeds, reach and craft times. FLE uses the same kind of body but teleports and inserts items instantly in its default mode. |
| 31 | Fog of war | The mod keeps the set of explored chunks: freeplay's starting area, plus the 5x5 chunks around every chunk the agent enters, which it also generates. Map queries see only explored chunks | A player's character reveals 5x5 chunks around it, but a playerless character reveals nothing, and the headless server builds no chart at all without a connected client (probed: `force.chart` and `chart_all` leave `is_chunk_charted` false). The mod still calls `force.chart` so a viewer sees the same area. |
| 32 | Jobs | `walk`, `mine` and `craft` return a job at once and run in game time. Walking and mining use the body, so starting one cancels the other; crafting runs in the hand-craft queue alongside them, first in first out | Decision 2 made actions asynchronous. A player can't walk and mine at once but can craft while doing either. `fac job ID --wait` and `--wait` on each action block in real time; nothing pauses the game while an agent waits. |
| 33 | Walking | The pathfinder plans a route from `surface.request_path` with the character's collision box and mask; the mod steers along it in the eight directions a player can walk, one direction change per tick | Same movement a player has, without the agent steering tick by tick over RCON. A route that stops making progress for 2 seconds fails as `stuck`. |
| 34 | Rejections | An action the game rules forbid (out of reach, recipe locked, missing ingredients, nothing to mine) fails at once with error code `rejected` and a message that says why | Agents learn the rules from the errors, so the message names the limit, for example the reach distance and how far away the target is. |
| 35 | Remote watching | `fac daemon --listen <address>` moves the game port off localhost, and `fac watch HOST` joins from another machine as a spectator. Every player is a spectator whatever its name; RCON stays on localhost | Worlds run on anvil (decision 10) while the person watching sits at jcnuc. A joining client simulates the game itself and draws it on its own GPU, which looks far better than streaming a screen. With user verification off a client can claim any name, so the mod no longer trusts the `factobot-*` prefix and removes every player's body. Listen only on a private network such as the tailnet: anyone who reaches the port can watch the whole map. |

## Goal

A public release meant to be credible to frontier-AI eval people. Priorities:

1. Runs inside Inspect AI (`inspect eval factobot/...`).
2. Trustworthy scores: the harness observes completion itself, rules are enforced, versions are pinned, and the agent's sandbox exposes only the CLI.
3. Setup takes one command.
4. Recordings, timelapses and a leaderboard that people want to watch.
5. Many environments can run in parallel.

## Benchmark design

| # | Topic | Decision | Notes |
|---|---|---|---|
| 16 | Structure | Four tracks | **Staged ladder** (scored): one task per science tier, each starting from a fixed save that has a working factory for the tier below. **Full run to rocket** (flagship): starts from nothing, records milestone timestamps, and is the source of the headline videos. **Lab tasks**: short throughput goals on fixed maps. **Skill probes** (internal): narrow checks for building tools and diagnosing failures. |
| 17 | Clock | Score in game ticks | Each run also reports wall-clock time, tokens and dollar cost. |
| 18 | Milestone | Clock on first automated research, gated by sustained throughput | A tier's time is the tick at which labs first research with that tier's pack made by an assembler (hand-crafted packs never count). The tier only counts if machines then sustain ≥ N packs/min of it for 10 game-minutes within the stage cap. A value-weighted production score is recorded continuously. N per tier is still to be set. |
| 19 | Outages | Pause the game during API errors and retries | Slow calls that succeed still count against the agent. Pausing is driven by the model-call proxy (`inspect_swe` routes CLI agent model calls through Inspect; this is from its docs and still needs testing). Total paused time is capped and logged, and a run that exceeds the cap is void. |
| 20 | Budget | Game-time cap of 2x the human gap per ladder stage, plus a $ cap; 5 seeds per stage | A run stops at whichever cap it hits first. Results are reported as medians with confidence intervals. The slowest finishing score is therefore 0.5. |
| 21 | Human reference (score 1.00) | Average player: red 5 h, green 12 h, blue 25 h, purple + yellow 42 h, rocket 50 h, cumulative from a fresh start | Source and method in `docs/human-baselines.md`: HowLongToBeat median "main story" of 50 h (n=286) split by the per-tier time profile of 7 timed runs. No peaceful-mode adjustment. Provisional until decision 24 replaces it. |
| 22 | Ladder stages | Fresh start → red, red → green, green → blue, blue → purple + yellow, purple + yellow → rocket | Reference gaps 5, 7, 13, 17 and 8 h. Purple and yellow are one stage because neither needs the other in the tech tree and experts build them together. Military science is unscored: the rocket path never needs it. |
| 23 | Score | Per stage: reference time / agent time. Headline: geometric mean over stages | Above 1.00 is faster than an average player. An unreached stage scores half of what finishing exactly at the cap would (0.5 x 0.5 = 0.25 with 2x caps). The full run reports the same ratio per tier and for the rocket. |
| 24 | Own human baseline | Before launch, average players play our seeds and settings with the factobot mod recording milestone ticks | Validates or replaces the provisional anchors in decision 21 for the paper. |

## Still open

- Per-tier sustained throughput N for decision 18.
- How to build and version the starting saves for the staged ladder, and how to make sure they are fair.
- The cap on paused time and the dollar cap.
- How many seeds the full rocket run gets, given its cost.
- How to recruit and brief players for the human baseline (decision 24).
