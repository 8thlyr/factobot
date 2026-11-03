# Development

## Hosts

| Host | Role | Checkout |
|---|---|---|
| jcnuc | Day-to-day development; has a display for watching the game | `~/projects/factobot` |
| anvil | Long eval runs and parallel environments | `~/projects/factobot` |

## Setup

[mise](https://mise.jdx.dev) pins every tool (Rust, uv, StyLua, lua-language-server, Node and FMTK) and the Factorio version with its checksums. From a fresh checkout:

```bash
mise trust && mise install          # toolchain
uv sync --project python            # Python env in python/.venv
mise run fetch-factorio             # free headless server into ~/.cache/factobot/factorio/<version>
mise run check                      # everything CI runs
```

`mise tasks` lists the rest: `fmt`, `lint`, `test`, `test-live`, `luals-types`, `dev`, `playtest`. `lint` generates lua-language-server types for the pinned Factorio API with FMTK (into `target/factorio-luals`), so a misspelled field or method on a game object fails lint before it reaches the game.

Screenshots, the live viewer and the camera tests also need Xvfb and Mesa (`sudo pacman -S --needed xorg-server-xvfb mesa` on Arch) and the graphical client: `mise run fetch-factorio -- --client` (needs `FACTORIO_TOKEN`). The CI runner on anvil has a copy of the client in `/home/actions-factobot/.cache/factobot/factorio/`; refresh it there when `FACTORIO_VERSION` changes.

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
target/debug/fac daemon --seed 42             # foreground; Ctrl-C saves and stops the server
target/debug/fac status                       # in another shell
```

The daemon keeps its scratch state in `~/.local/state/factobot/run`: `server.log` is the game's log and `calls.jsonl` records every call with its game tick. Several daemons can run side by side with distinct `--run-dir`, `--socket`, `--rcon-port` and `--game-port`.

### Stopping a world

Stop a world by signalling its daemon: Ctrl-C, SIGTERM (`kill`, `systemctl --user stop`) or SIGHUP (closing its terminal). The daemon sends the server `/quit`, which writes `save.zip` in the run directory, waits up to 60 s for the server to exit, and kills it only after that; more signals while it waits change nothing. Never signal the server itself: Factorio saves on its first SIGTERM or SIGINT but quits mid-save on a second, which leaves the old `save.zip` and a partial `save.tmp.zip`. So the daemon starts the server in its own process group, where a terminal's Ctrl-C does not reach it, and with SIGTERM blocked, so a SIGTERM sent to every process of a systemd unit or session misses it. SIGINT sent to the server by hand still saves and quits. A daemon killed with SIGKILL takes its server with it, unsaved. There is no autosave (decision 47), so a world is saved only when it stops.

A world run as a systemd user unit (`systemd-run --user ...`) stops with a complete save under the default `KillMode=control-group` and `TimeoutStopSec=90`. `start_world` gives the daemon 90 s on exit. A playtest runner that gets SIGTERM or SIGHUP ends the run as `--timeout` does: it stops the agent, stops the world, and writes `summary.json` with `"stopped": true`. When the daemon got the signal too and is already saving, the summary's `end_tick` and packs come from the runner's last poll, at most 5 s earlier. When the signal lands while the world boots, the agent never starts, and if the daemon stopped before the runner's first poll, the summary's ticks and packs are null.

### Dev tools

`fac dev` talks to the daemon's dev socket, which agents never get:

```bash
fac dev lua game.tick                         # read anything; expressions return their value
fac dev lua 'game.speed = 10'                 # change anything
fac dev lua - < setup.lua                     # multi-line scripts from stdin
fac dev hash                                  # deterministic fingerprint of the world
fac dev milestones                            # science packs by hand and machine, and when automated research began
fac dev snapshot /tmp/before.zip              # save the world (the server restarts)
fac dev reload                                # restart from the current state to load mod edits
fac dev screenshot --at 10,-4 --zoom 0.5 -o /tmp/base.png   # needs a daemon started with --camera
```

### Seeing the game

The daemon can keep two graphical spectator clients connected, and other machines can join with `fac watch`. The mod turns every player into a bodiless spectator, and puts it in the `factobot-spectators` permission group, which denies every input action except moving the view, remote view, changing the surface the view is on, toggling entity info and opening read-only windows such as production statistics (decision 38). Watching never changes the world (a live test checks the world hash with and without a camera).

- `--camera` renders on a private Xvfb display with Mesa llvmpipe, no GPU needed. `fac dev screenshot` and `World.screenshot` use it to write a PNG of any area. Read the PNG to check that a build looks the way the code says it does.
- `--viewer` opens a normal window on the current display. `mise run dev` (on jcnuc, from a terminal on the desktop) starts a persistent world with a viewer and a camera; pan with WASD, zoom with the mouse wheel. Viewers reconnect after `fac dev reload`.
- `fac watch HOST` opens that window on another machine, joined to a daemon started with `--listen <address>`. The daemon's game port then listens on that address instead of localhost (Factorio binds one address, so its own camera and viewer connect there too); RCON stays on localhost. To watch a world on anvil from jcnuc, run `mise run serve` on anvil (it listens on anvil's tailnet address) and `mise run watch` from a terminal on jcnuc's desktop (`HOST=` picks another server). Both checkouts must have the same `mod/factobot`, file for file, or Factorio refuses the join with a mod mismatch. The window does not follow a `fac dev reload`; run `mise run watch` again.

Clients load in about 5 s from a shared sprite atlas cache, kept in `atlas-cache/` beside the client's `bin/`; each cache is 1.1 GB to 1.6 GB. Without it, loading sprites takes about 45 s of every CPU thread, and minutes on a loaded machine; that once pushed a `fac watch` join past its 180 s limit in CI. Factorio builds a different atlas for each renderer and rejects one built by another, so the camera (llvmpipe under Xvfb) publishes to `atlas-cache/xvfb/` and windowed clients (the viewer and `fac watch`) to `atlas-cache/window/`. A client tries its own kind's cache first, then the other kind's (a window under `xvfb-run` renders like the camera); if both are missing or rejected, it builds one and publishes it to its own kind's directory, replacing the cache there. A rejected cache of the other kind stays, since the renderer that built it may still use it. The daemon's camera and viewer publish once they have joined; `fac watch` publishes when you close its window, if it got as far as loading the game, so quitting it with Ctrl-C publishes nothing. So the caches fill themselves, once per machine, renderer and Factorio version, and a Mesa or GPU change costs one rebuild. If a mod ever ships images, clients skip the cache. Their logs are in `<run dir>/factobot-camera/` and `<run dir>/factobot-viewer/`, and for `fac watch` in `~/.local/state/factobot/watch/<name>/`.

### Playtests

`mise run playtest -- playtests/smoke.md --model sonnet` boots a fresh world and runs Claude Code headless against it. A `.lua` file of the same name next to the task (`playtests/power-and-research.lua`) runs in the world first, to give the agent items or research so the playtest covers only the new commands. The agent works in an empty temporary directory, and its only allowed tool is running `fac ...`. Its `fac` refuses `dev`, `daemon`, `watch` and `--dev-socket`, and its sandbox gets the agent socket only, with no host settings, CLAUDE.md, skills or MCP servers. The run directory (`target/playtests/<task>-<time>/`) holds `transcript.jsonl`, the world's `calls.jsonl`, and `summary.json` with turns, cost, `fac` calls and errors, and the final answer. Use it on each new command to see whether an agent can find and use it from `--help` alone. This is a development check, not the benchmark sandbox.

`mise run playtest-red` plays ladder stage 1 (a fresh map to automated red science) with Claude Code, `opus` by default (`MODEL=` and `SEED=` change it), at game speed 1. The game port listens on this host's tailnet address, and the run prints `watch with: fac watch <address>:<port>` on stderr; watch it from jcnuc with `HOST=<address>:<port> mise run watch`, from a checkout with the same `mod/factobot`. `--until automation-science-pack` has the harness stop the agent once labs research with a machine-made pack (decision 43), and `summary.json` then holds `milestone_tick` and the packs made and used; the 36000 s timeout is decision 20's 2x cap on the 5 h reference. The exit status is 0 only when the harness saw the milestone. A save keeps the milestone ticks it reached, so `--until` with a `--save` (or a setup) that has already reached the milestone fails before the agent starts.

`--save` starts a playtest from a copy of a save instead of a new map, so a fresh agent can take over where a run stopped: each run leaves `world/save.zip` in its run directory, written when the server quits. `mise run playtest -- playtests/keep-going.md --model opus --save target/playtests/<run>/world/save.zip --timeout 36000 --listen $(tailscale ip -4)` continues a finished red-science run toward green science with no milestone to stop it, so unless the agent quits, `--timeout` ends the run (1800 s when not given). The new agent remembers nothing of the old one and has to look around first. Its `summary.json` records the save's absolute path under `save` and leaves `seed` null, since no map was generated from `--seed`. A save carries its tick and pack counts into the run, so `end_tick` and `packs` include the old run's; `start_tick` and `packs_at_start` hold them as the agent started, and the new agent's share is the difference.

### Benchmark runs

`uv run --project python --extra anthropic inspect eval factobot/red_science --model anthropic/<model> -M max_retries=0` runs ladder stage 1 on seeds 1 to 5 (decision 44). `-M max_retries=0` turns off the provider SDK's own retries for the `anthropic` and `openai` providers (xAI's provider takes `-M disable_retry=true` instead; Google's SDK client has no such switch), so that Inspect retries the failures the provider counts as retryable and the game pauses from the first retry on, the first failed attempt running in game time (decision 45). `-T 'seeds=[1]'` picks fewer seeds, `-T throughput=N` applies decision 18's gate, and `-T pause_cap=S` voids a run paused longer than S seconds for model outages. A void or broken seed shows as an error in the log while the other seeds play on; the metrics cover the seeds that scored. Inspect reaches each model provider through that provider's SDK: `--extra anthropic` and `--extra openai` install the locked ones for `anthropic/...` and `openai/...` models, and `--with <package>` adds another provider's (Inspect's error names the package). A stage runs in real time for up to its game-time cap (10 h for red science), so cap a trial run with Inspect's `--time-limit`. The `fac` binary comes from `FACTOBOT_FAC` or `PATH`. `inspect view` shows each run's transcript and score; the score's metadata has `start_tick`, `end_tick` and `stage_ticks` (the ticks the stage took), `paused_seconds` (seconds paused for outages) and `outages`. The live tests in `python/tests/test_tasks.py` run the task with Inspect's scripted `mockllm` model, and a scripted failing model, against real worlds.

## Test worlds

`factobot.harness.start_world` boots a throwaway world with its own ports, sockets and run directory, and stops it afterwards. Live tests and development scripts use it to set up an exact situation and check the result:

```python
from factobot.harness import start_world

with start_world(seed=7, speed=20) as world:      # or save="fixtures/x.zip"
    world.lua('game.surfaces[1].create_entity{name="wooden-chest", position={0, 0}, force="player"}')
    world.run_to_tick(900)                         # pause and advance exactly to a tick
    print(world.agent.status(), world.world_hash())
```

`run_ticks` and `run_to_tick` pause the game and step it with `game.ticks_to_run`, so assertions land on exact ticks however fast the machine is. `speed` runs timed actions faster than real time. `camera=True` adds the screenshot client (`world.screenshot(path, at=(x, y))`). A failed daemon leaves its run directory in `/tmp/factobot-world-*` with `server.log`, `daemon.log` and `calls.jsonl`.

A world stops with the process that started it, even when that process is killed outright and never reaches its cleanup: the harness has Linux send the daemon SIGTERM when its parent dies, and the daemon stops its server and clients. The signal follows the thread that called `start_world`, so open worlds from a thread that outlives them. The camera client renders every frame on the CPU with no frame-rate cap, over 200% of a core while idle, so it runs at `nice` 15. Nice only ranks processes within one scheduling group: the camera's cpu cgroup, or, when the cpu controller is off, its session's autogroup, and the harness starts each world in a session of its own. The camera yields to its own server and to whatever shares its group, but not to processes in other systemd slices, services or sessions, which it competes with at normal weight.

anvil and the CI runner share their cores with other projects. `mise run worlds` lists the worlds running on the machine with the worktree they came from, their age and CPU, and the load average; check it before a live test run. A world whose starter is gone shows as `ORPHAN`, and `mise run worlds -- --kill-orphans` stops those.

## Layout

| Path | What |
|---|---|
| `crates/factobot` | Rust: daemon, `fac` CLI, RCON client, server supervisor, camera and viewer clients |
| `mod/factobot` | Lua mod loaded into the game; the daemon symlinks it into each run's mod directory |
| `python` | Python client, `factobot.harness` test worlds and the Inspect AI tasks and scorer (`factobot.tasks`) |
| `scripts` | Shell helpers run through mise tasks |
| `docs` | Research, decisions, protocol |
