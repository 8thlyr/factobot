# factobot

A Factorio benchmark for AI agents, built for public release: agents play through the `fac` CLI in real time, under the limits a human player has. `docs/decisions.md` is the source of truth for design; read it before changing behavior, and record any new decision there with its reason.

## Layout and commands

`docs/development.md` covers setup, hosts and layout. Run commands through mise so the pinned toolchain and Factorio version apply:

- `mise run check` before every push: format, lint, unit tests, then the live end-to-end tests. CI runs the same tasks.
- `mise run test-live` boots a real headless server. It is the proof for any change to the daemon, the mod or the protocol; a change there is not done until it passes.

## Invariants

- **Fair play.** Agent-facing commands enforce what a player faces: reach, walking time, mining and crafting time, inventory cost, fog of war. A shortcut that lets an agent act at a distance or instantly is a benchmark bug, however convenient.
- **Real time.** The world never pauses for the agent. The harness pauses only for model API outages (decision 19).
- **One protocol.** `docs/protocol.md`, `crates/factobot/src/protocol.rs` and `python/src/factobot/client.py` change together. Breaking changes bump `PROTOCOL_VERSION`.
- **Mod calls.** The daemon reaches the game only through the mod's `/factobot` command, which returns one JSON line. Keep `/c` and `/sc` for manual debugging.
- **Agent sandbox.** Agents get the `fac` binary and nothing else: no RCON password, no harness source, no `fac daemon`.
- **Game files.** Download the game at runtime with `scripts/fetch-factorio`. Commit no game binaries, data or sprites, and bake none into images (Factorio terms of service).

## Conventions

- Rust 2024, clippy clean with `-D warnings`. Python 3.12+, ruff and basedpyright clean. Lua is formatted with StyLua and checked by lua-language-server against `.luarc.json`.
- Every `fac` subcommand prints one JSON object on stdout, exits non-zero on failure, and has `--help` with examples.
- Tests catch behavior a caller would notice. The live suite drives the real game; mocks of the game prove nothing.
- Secrets live in `.env.local` (gitignored). Name the key, never print its value.
- Docs and PR text: plain sentences, no em dashes.
- PRs target `main` and merge with merge commits.

## Reference code

`reference/` (gitignored) holds a clone of FLE (MIT): copying is allowed with attribution. autorio, czp3009/factorio-mcp and factorioctl are unlicensed: study them, copy nothing.
