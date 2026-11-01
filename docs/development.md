# Development

## Hosts

| Host | Role | Checkout |
|---|---|---|
| jcnuc | Day-to-day development; has a display for watching the game | `~/projects/factobot` |
| anvil | Long eval runs and parallel environments | `~/projects/factobot` |

## Setup

[mise](https://mise.jdx.dev) pins every tool (Rust, uv, StyLua, lua-language-server) and the Factorio version with its checksums. From a fresh checkout:

```bash
mise trust && mise install          # toolchain
uv sync --project python            # Python env in python/.venv
mise run fetch-factorio             # free headless server into ~/.cache/factobot/factorio/<version>
mise run check                      # everything CI runs
```

`mise tasks` lists the rest: `fmt`, `lint`, `test`, `test-live`.

The vision track also needs Xvfb and Mesa (`sudo pacman -S --needed xorg-server-xvfb mesa` on Arch) and the graphical client, `scripts/fetch-factorio --client` under mise.

## Secrets

`.env.local` (gitignored, mode 600) is loaded by mise. Keys it may hold:

| Key | Used for |
|---|---|
| `FACTORIO_USERNAME` | factorio.com account name |
| `FACTORIO_TOKEN` | Service token for downloading the graphical client: `service-token` in `~/.factorio/player-data.json` after one login in the game, or from `https://auth.factorio.com/api-login` |
| `FACTORIO_MOD_API_KEY` | Mod portal API key, for publishing the mod later. It does not authorize game downloads. |

## Running a game by hand

```bash
cargo build
target/debug/fac daemon                       # foreground; Ctrl-C saves and stops the server
target/debug/fac status                       # in another shell
```

The daemon keeps its scratch state in `~/.local/state/factobot/run` (`server.log` is the game's log). Several daemons can run side by side with distinct `--run-dir`, `--socket`, `--rcon-port` and `--game-port`.

## Layout

| Path | What |
|---|---|
| `crates/factobot` | Rust: daemon, `fac` CLI, RCON client, server supervisor |
| `mod/factobot` | Lua mod loaded into the game; the daemon symlinks it into each run's mod directory |
| `python` | Python client (and later the Inspect AI tasks and scorers) |
| `scripts` | Shell helpers run through mise tasks |
| `docs` | Research, decisions, protocol |
