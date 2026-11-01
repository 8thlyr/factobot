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
| 18 | Milestone | Sustained throughput from machines, plus a production score | A tier counts as reached at ≥ N packs/min of that tier's science, produced by machines and held for 10 game-minutes; hand-crafted packs don't count. A value-weighted production score is plotted continuously and breaks ties. N for each tier is still to be set. |
| 19 | Outages | Pause the game during API errors and retries | Slow calls that succeed still count against the agent. Pausing is driven by the model-call proxy (`inspect_swe` routes CLI agent model calls through Inspect; this is from its docs and still needs testing). Total paused time is capped and logged, and a run that exceeds the cap is void. |
| 20 | Budget | Game-time cap and $ cap; 5 seeds per stage | A run stops at whichever cap it hits first. Results are reported as medians with confidence intervals. |

## Still open

- Per-tier throughput thresholds N and the game-time cap for each stage.
- How to build and version the starting saves for the staged ladder, and how to make sure they are fair.
- The cap on paused time and the dollar cap.
- How many seeds the full rocket run gets, given its cost.
- The graphical client download needs the account's service token (`FACTORIO_TOKEN`); the mod portal API key in `.env.local` does not authorize downloads.
