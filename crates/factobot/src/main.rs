mod client;
mod daemon;
mod protocol;
mod rcon;
mod server;
mod viewer;

use std::net::IpAddr;
use std::path::PathBuf;
use std::process::ExitCode;

use clap::{Parser, Subcommand};
use serde_json::{Value, json};

use crate::server::ServerConfig;

/// Play Factorio from the command line. Every command prints one JSON object
/// on stdout: `{"ok": true, "result": ...}` or `{"ok": false, "error": ...}`.
///
/// The game runs in real time and does not wait for you. Positions are map
/// tiles as X,Y: x grows to the east, y grows to the south. `walk`, `mine`,
/// `craft` and `place --to` start a job and return at once; follow it with
/// `fac job ID`, or pass `--wait` to block until it ends. `place`, `insert`,
/// `take`, `rotate`, `recipe`, `research` and `launch` happen at once.
#[derive(Parser)]
#[command(name = "fac", version)]
struct Cli {
    /// Daemon socket.
    #[arg(long, env = "FACTOBOT_SOCKET", default_value_os_t = default_socket(), global = true)]
    socket: PathBuf,
    /// Harness debug socket [default: dev.sock next to --socket].
    #[arg(long, env = "FACTOBOT_DEV_SOCKET", global = true, hide = true)]
    dev_socket: Option<PathBuf>,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Show the daemon and game state: game tick, versions, connected players.
    #[command(after_help = "Examples:\n  fac status\n  fac status | jq .result.game.tick")]
    Status,
    /// What the agent sees around itself: position, reach, inventory,
    /// crafting queue, running jobs, the nearest 50 things (fish in the
    /// water among them), resources and water. Machines show the status
    /// their icon shows (working, no_fuel, no_power, no_ingredients,
    /// full_output, ...): not_plugged_in_electric_network means it is in no
    /// pole's supply area or its poles have no generator, and no_power that
    /// the generators can't run it.
    /// A straight belt run is one entry from its first tile to its last.
    /// Belts, underground belts and splitters carry `items`: what lies on
    /// them, per item, left out when there is none.
    #[command(
        after_help = "Examples:\n  fac observe\n  fac observe --radius 24\n\nFor just your items, `fac inventory` is shorter."
    )]
    Observe {
        /// How far to look, in tiles (1 to 32).
        #[arg(long, default_value_t = 10.0, value_parser = parse_finite)]
        radius: f64,
    },
    /// What you carry: every item with its count, or only the items you
    /// name (0 for one you have none of).
    #[command(
        after_help = "Examples:\n  fac inventory\n  fac inventory coal iron-plate copper-plate"
    )]
    Inventory {
        /// Item names, e.g. coal (default: everything).
        items: Vec<String>,
    },
    /// Resource patches and water on the explored map, nearest first: ore,
    /// stone, coal, oil, water. Walking reveals the area around the agent.
    #[command(after_help = "Examples:\n  fac map")]
    Map,
    /// Walk to a position along a planned route, at running speed. One walk
    /// goes at most 500 tiles. The route goes through whole tiles: you can't
    /// be routed between two buildings standing side by side. When there is
    /// no route, the error says whether you or the target is closed in and
    /// what stands in the way. If something solid keeps you from getting
    /// --within of it, the walk ends as near as you get at the end of its
    /// route; 2 seconds without getting nearer the next point of its route
    /// fails it as `stuck`.
    #[command(
        after_help = "Examples:\n  fac walk 12,-30\n  fac walk 12,-30 --within 2 --wait\n\nA new walk, mine or line replaces the running one."
    )]
    Walk {
        /// Destination as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        to: (f64, f64),
        /// Stop once this close to the destination, in tiles (0 to 10).
        /// Use it to walk up to something solid, like a tree.
        #[arg(long, default_value_t = 1.0, value_parser = parse_finite)]
        within: f64,
        #[command(flatten)]
        wait: WaitArg,
    },
    /// Mine what is at a position: a resource, tree or rock, a fish in the
    /// water (5 raw-fish), one of your buildings (it comes back to your
    /// inventory with what it holds), or an item on the ground. It must be
    /// in reach: see `reach` in `fac observe`. Resources, trees and rocks
    /// need `mine` reach (2.7 tiles to their edge), so walk up to them with
    /// `--within 2` first; fish, buildings and items need `interact` reach.
    #[command(
        after_help = "Examples:\n  fac walk 11.3,-58.6 --within 2 --wait\n  fac mine 11.3,-58.6            # a tree: mines it down\n  fac mine -74.5,-6.5 --count 10 --wait\n  fac mine 58.1,1.8 --wait        # a fish from `fac observe`\n  fac mine 3,4 --wait             # pick up your stone furnace\n\nA new walk, mine or line replaces the running one."
    )]
    Mine {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
        /// Units to take from a resource tile (trees, rocks and fish always
        /// come whole).
        #[arg(long, default_value_t = 1)]
        count: u32,
        #[command(flatten)]
        wait: WaitArg,
    },
    /// Hand-craft items. Ingredients leave the inventory at once; missing
    /// intermediates are crafted first, and carried ones (gears, circuits)
    /// are used before any are crafted: the job's `used` lists what it
    /// took. The job's `eta_tick` says when it should be done. Crafting runs
    /// alongside walking and mining, so you can walk and build while it
    /// runs instead of waiting for it.
    #[command(
        after_help = "Examples:\n  fac craft iron-gear-wheel --count 4\n  fac craft stone-furnace --wait"
    )]
    Craft {
        /// Recipe name, e.g. iron-gear-wheel.
        recipe: String,
        #[arg(long, default_value_t = 1)]
        count: u32,
        #[command(flatten)]
        wait: WaitArg,
    },
    /// Show a job, or wait for it to end.
    #[command(after_help = "Examples:\n  fac job 3\n  fac job 3 --wait 30")]
    Job {
        id: u64,
        #[command(flatten)]
        wait: WaitArg,
    },
    /// List running jobs.
    #[command(after_help = "Examples:\n  fac jobs")]
    Jobs,
    /// Stop a running walk, mine or line job.
    #[command(after_help = "Examples:\n  fac cancel 3")]
    Cancel { id: u64 },
    /// Place a building from your inventory, within build reach. It snaps to
    /// the tile grid; the result shows where it went. If the same building
    /// already stands there facing the same way, nothing is used up and the
    /// result says `already_there`; facing another way, rotate it instead.
    /// If the building leaves you no walkable way out, the result says
    /// `enclosed` and what to mine to get out.
    ///
    /// With --to, drag a straight line of them (belts, pipes, walls, poles
    /// with --spacing) from X,Y to the --to end, as a player does while
    /// running: this starts a job. The first one must be in build reach. You
    /// walk beside the line at running speed and each one goes down when it
    /// comes into build reach, one item each; ones already there are kept.
    /// The job is done with you beside the far end; if something stops you
    /// getting there after the last one is down, `stopped_short` says how
    /// far from it you stand. The job fails where it stops, saying why (out
    /// of items, something in the way, the walk ending out of build reach of
    /// the next one) with how many it placed and where the next one goes.
    #[command(
        after_help = "Examples:\n  fac place stone-furnace 3,4\n  fac place burner-mining-drill -70,-6 --direction south\n  fac place transport-belt 5.5,0.5 --direction east\n  fac place underground-belt 6.5,0.5 --direction east                     # entrance\n  fac place underground-belt 10.5,0.5 --direction east --belt-type output # exit\n  fac place transport-belt 0.5,0.5 --to 30.5,0.5 --wait   # 31 belts moving east\n  fac place pipe 2.5,-3.5 --to 2.5,-20.5                   # a job; follow it with fac job\n  fac place small-electric-pole 0.5,2.5 --to 40.5,2.5 --spacing 7\n\nUnderground belts: give the entrance and the exit the same --direction, the\nway items travel (both east above, for items moving east), and put the exit\nfurther along that way with at most 4 tiles between them (underground-belt;\nfast and express go further). The result shows `underground` (input or\noutput) and, once the pair joins, `paired_with`: the other end. Don't rotate\nan end to make an exit: rotating turns it into the other kind facing the\nopposite way, which doesn't join the entrance.\n\nA line's job shows `placed`, `already_there`, `tiles` (how many the line\nhas) and `next` (where the next one goes) as it runs. Starting a line stops a\nrunning walk or mine, and a new walk, mine or line stops it."
    )]
    Place {
        /// Item name, e.g. stone-furnace.
        item: String,
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
        /// Which way the building faces. A mining drill drops its output on
        /// that side; an inserter picks up from that side and drops on the
        /// opposite one; a belt, underground belts included, moves items
        /// that way [default: north, or for a line the way it runs].
        #[arg(long, value_parser = ["north", "east", "south", "west"])]
        direction: Option<String>,
        /// For an underground belt: `input` is the entrance where items go
        /// under, `output` the exit where they come up [default: input].
        #[arg(long, value_parser = ["input", "output"], conflicts_with = "to")]
        belt_type: Option<String>,
        /// Place a straight line from X,Y to this end, as X,Y: both ends
        /// share x or y. At most 500 tiles long.
        #[arg(long, value_parser = parse_pair, allow_hyphen_values = true)]
        to: Option<(f64, f64)>,
        /// With --to, tiles from one building to the next (1 to 64)
        /// [default: the building's length, so they touch].
        #[arg(long, requires = "to")]
        spacing: Option<u32>,
        /// With --to, block until the line is done, at most this many
        /// seconds of real time (default 60, up to 600).
        #[arg(long, requires = "to", num_args = 0..=1, default_missing_value = "60", value_parser = parse_finite)]
        wait: Option<f64>,
    },
    /// Put items from your inventory into a building in reach: fuel,
    /// furnace ore, chest contents, assembler ingredients, modules (into
    /// module slots, where the machine and its recipe allow them), rocket
    /// parts' ingredients and a rocket's payload into a rocket silo. The
    /// building takes only what it can use. Asking for more than you carry
    /// puts in what you have and the result's `short` says how many were
    /// missing; carrying none is an error.
    #[command(
        after_help = "Examples:\n  fac insert 3,4 coal 5\n  fac insert 3,4 coal --count 5   # the same\n  fac insert 3,4 iron-ore         # all you carry\n  fac insert 3,4 coal 50          # carrying 20: inserted 20, short 30\n  fac insert 12.5,0.5 productivity-module 4\n  fac insert 12.5,0.5 raw-fish 1  # the rocket's payload"
    )]
    Insert {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
        /// Item name, e.g. coal.
        item: String,
        /// How many (default: all you carry); the same as --count.
        #[arg(value_name = "COUNT", conflicts_with = "count")]
        how_many: Option<u32>,
        /// How many (default: all you carry).
        #[arg(long)]
        count: Option<u32>,
    },
    /// Take items out of a building in reach. With no item, takes what it
    /// made: a furnace's or assembler's output, a chest's contents, or a
    /// burnt fuel's leftovers. On a belt, underground belt or splitter,
    /// picks up the items lying on it, as by hand, from every lane: both
    /// belts of a splitter, and an underground belt's lanes below ground
    /// too. If there is nothing, the error says what a machine is doing
    /// (when its next item is done, or what it lacks), or that a belt has
    /// nothing on it.
    #[command(
        after_help = "Examples:\n  fac take 3,4                    # the plates a furnace made\n  fac take 3,4 coal 2             # any item, from any slot\n  fac take 3,4 coal --count 2     # the same\n  fac take 5.5,0.5 iron-plate 4   # plates off a belt tile"
    )]
    Take {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
        /// Item name (default: everything in its output, or on a belt).
        item: Option<String>,
        /// At most this many; the same as --count. Needs an item before it.
        #[arg(value_name = "COUNT", conflicts_with = "count")]
        how_many: Option<u32>,
        /// At most this many.
        #[arg(long)]
        count: Option<u32>,
    },
    /// Turn a building in reach a quarter turn clockwise. An underground
    /// belt turns around instead: an entrance becomes an exit facing the
    /// opposite way, and an exit an entrance. One end of a joined pair
    /// turns the other with it, so the pair carries items the other way.
    #[command(after_help = "Examples:\n  fac rotate 5.5,0.5")]
    Rotate {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
    },
    /// Look at one thing up close, within 32 tiles: what a building holds,
    /// whether it is working or what it lacks (fuel, power, ingredients),
    /// where its output goes, the fluids in it and what its pipes join;
    /// how much ore a tile has; a rocket silo's rocket parts, rocket status
    /// and payload; which end of an underground belt it is and its partner;
    /// the items on each lane of a belt, underground belt or splitter
    /// (`lanes`, left and right facing the way items travel).
    /// A pole, or a machine on electric power, shows its network's `power`:
    /// `demand_kw`, `capacity_kw` and `satisfaction` (below 1 is
    /// `low_power`: add generators). A drill or inserter shows `drops_into`
    /// the building its output goes into, or `drops_at` when nothing is
    /// there and it would land on the ground.
    #[command(
        after_help = "Examples:\n  fac inspect 3,4\n  fac inspect 2.5,-4.5   # a pole: its network's power\n  fac inspect 5.5,0.5    # a belt: what is on each lane"
    )]
    Inspect {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
    },
    /// Choose what an assembling machine in reach makes. Ingredients inside
    /// that the new recipe doesn't use come back to your inventory, or are
    /// dropped at your feet if it is full.
    #[command(after_help = "Examples:\n  fac recipe 10.5,4.5 iron-gear-wheel")]
    Recipe {
        /// Position as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
        /// Recipe name, e.g. iron-gear-wheel.
        recipe: String,
    },
    /// Research: with no technology, show the current research and its
    /// progress, the queue, what can be researched next with its cost and
    /// where each leads (`leads_to`), and how many technologies are
    /// researched. With one, queue every prerequisite not yet researched or
    /// queued, each after its own, then the technology, as the tech screen
    /// does, and show the queue. The queue holds at most 7 technologies, the
    /// current one included; if the technology and its missing prerequisites
    /// don't all fit, nothing is queued and the message gives the slots
    /// needed. Labs need power and science packs. Some early technologies
    /// instead unlock when you craft or mine something; if the technology is
    /// one, or a missing prerequisite is one, nothing is queued and the
    /// message names what to craft or mine.
    #[command(
        after_help = "Examples:\n  fac research\n  fac research automation\n  fac research automation --cancel\n  fac research chemical-science-pack --show   # look it up without queueing\n  fac research --researched                   # also list what is researched\n\n--show gives a technology's state (researched, current, queued, available or\nlocked), cost, unlocks, prerequisites, `needs` (every prerequisite still to\nresearch, each after its own prerequisites) and `leads_to`. `needs` can include\ntechnologies that unlock by an action rather than labs; --show on one gives its\n`trigger`."
    )]
    Research {
        /// Technology name, e.g. automation.
        tech: Option<String>,
        /// Take it out of the research queue instead.
        #[arg(long, requires = "tech", conflicts_with = "show")]
        cancel: bool,
        /// Look the technology up without queueing it.
        #[arg(long, requires = "tech")]
        show: bool,
        /// Also list the names of the researched technologies.
        #[arg(long, conflicts_with = "tech")]
        researched: bool,
    },
    /// Launch the rocket from a rocket silo in reach, as its Launch button
    /// does. The rocket must be built (all rocket parts made) and standing
    /// ready in the silo, with a payload in it: insert raw-fish or a
    /// satellite first. The game counts the launch about 19 s later, when
    /// the rocket reaches space.
    #[command(
        after_help = "Examples:\n  fac inspect 12.5,0.5                     # rocket.status rocket_ready?\n  fac insert 12.5,0.5 raw-fish --count 1\n  fac launch 12.5,0.5"
    )]
    Launch {
        /// Position of the silo as X,Y.
        #[arg(value_parser = parse_pair, allow_hyphen_values = true)]
        at: (f64, f64),
    },
    /// Run the daemon in the foreground: start a headless server, then serve
    /// agent commands until SIGINT, SIGTERM or SIGHUP, which save the world
    /// and stop the server. Harness use only.
    #[command(
        hide = true,
        after_help = "Examples:\n  fac daemon\n  fac daemon --seed 42 --camera\n  fac daemon --seed 42 --viewer          # watch in a window on $DISPLAY\n  fac daemon --listen 100.89.40.47        # let `fac watch` join from that network\n  fac daemon --save tests/worlds/start.zip\n  fac daemon --run-dir /tmp/fb-1 --rcon-port 27016 --game-port 34198 --socket /tmp/fb-1/fac.sock"
    )]
    Daemon {
        /// Extracted Factorio headless build.
        #[arg(long, env = "FACTOBOT_FACTORIO_DIR", default_value_os_t = default_factorio_dir())]
        factorio_dir: PathBuf,
        /// Scratch directory for this server's config, mods, save and logs.
        #[arg(long, env = "FACTOBOT_RUN_DIR", default_value_os_t = default_run_dir())]
        run_dir: PathBuf,
        /// The factobot Lua mod source.
        #[arg(long, env = "FACTOBOT_MOD_DIR", default_value = concat!(env!("CARGO_MANIFEST_DIR"), "/../../mod/factobot"))]
        mod_dir: PathBuf,
        #[arg(long, default_value_t = 34197)]
        game_port: u16,
        /// Address the game port listens on. Anyone who can reach it can
        /// join as a spectator with `fac watch`; RCON stays on localhost.
        #[arg(long, default_value = "127.0.0.1")]
        listen: IpAddr,
        #[arg(long, default_value_t = 27015)]
        rcon_port: u16,
        /// Map seed for a new world (only used when the run directory has no save).
        #[arg(long, conflicts_with = "save")]
        seed: Option<u32>,
        /// Start from a copy of this save (only used when the run directory has no save).
        #[arg(long)]
        save: Option<PathBuf>,
        /// Keep a spectator client on a private Xvfb display for `fac dev screenshot`.
        #[arg(long)]
        camera: bool,
        /// Keep a spectator client open in a window on the current display.
        #[arg(long)]
        viewer: bool,
        /// Extracted graphical Factorio build, for --camera and --viewer.
        #[arg(long, env = "FACTOBOT_CLIENT_DIR", default_value_os_t = default_client_dir())]
        client_dir: PathBuf,
    },
    /// Watch a daemon's game from another machine: open a spectator window
    /// on this display joined to the server at HOST. The daemon must listen
    /// on an address this machine reaches (`fac daemon --listen`), and this
    /// checkout's mod must match the daemon's file for file. Returns when
    /// the window closes. Harness use only.
    #[command(
        hide = true,
        after_help = "Examples:\n  fac watch anvil\n  fac watch 100.89.40.47:34198\n  fac watch anvil --name factobot-watch-laptop"
    )]
    Watch {
        /// Server as HOST or HOST:PORT (port 34197 by default).
        server: String,
        /// Player name; must be unique on the server. It also names this
        /// client's state directory, so it cannot contain a path separator.
        #[arg(long, default_value_t = format!("factobot-watch-{}", hostname()), value_parser = parse_player_name)]
        name: String,
        /// The factobot Lua mod source.
        #[arg(long, env = "FACTOBOT_MOD_DIR", default_value = concat!(env!("CARGO_MANIFEST_DIR"), "/../../mod/factobot"))]
        mod_dir: PathBuf,
        /// Extracted graphical Factorio build.
        #[arg(long, env = "FACTOBOT_CLIENT_DIR", default_value_os_t = default_client_dir())]
        client_dir: PathBuf,
    },
    /// Harness debug tools on the dev socket. Agents do not get this socket.
    #[command(hide = true, subcommand)]
    Dev(DevCommand),
}

#[derive(clap::Args)]
struct WaitArg {
    /// Block until the job ends, at most this many seconds of real time
    /// (default 60, up to 600). The game keeps running while you wait.
    #[arg(long, num_args = 0..=1, default_missing_value = "60", value_parser = parse_finite)]
    wait: Option<f64>,
}

#[derive(Subcommand)]
enum DevCommand {
    /// Run Lua in the game and print the result. Expressions return their
    /// value; statements return null. Reads stdin when CODE is `-`.
    #[command(
        after_help = "Examples:\n  fac dev lua game.tick\n  fac dev lua 'game.speed = 10'\n  fac dev lua - < setup.lua"
    )]
    Lua { code: String },
    /// Restart the server from its current state so mod changes take effect.
    #[command(after_help = "Examples:\n  fac dev reload")]
    Reload,
    /// Save the world to a zip (the server restarts to do it).
    #[command(after_help = "Examples:\n  fac dev snapshot /tmp/before-build.zip")]
    Snapshot { path: PathBuf },
    /// Deterministic fingerprint of every entity on the map, with the tick.
    #[command(after_help = "Examples:\n  fac dev hash")]
    Hash,
    /// Science milestones for scoring: per science pack, how many were made
    /// by hand and by machines, how many labs used, the tick labs first
    /// researched with a machine-made one, and machine-made packs so far at
    /// the end of each game minute; and the tick of the first rocket launch.
    #[command(after_help = "Examples:\n  fac dev milestones")]
    Milestones,
    /// Render part of the map to a PNG with the camera client (daemon needs
    /// --camera). Coordinates are map tiles; zoom 1 is the game's default.
    #[command(
        after_help = "Examples:\n  fac dev screenshot\n  fac dev screenshot --at 10,-4 --zoom 0.5 --size 1920x1080 -o /tmp/base.png"
    )]
    Screenshot {
        /// Map position at the centre of the image, as X,Y.
        #[arg(long, default_value = "0,0", value_parser = parse_pair)]
        at: (f64, f64),
        #[arg(long, default_value_t = 1.0, value_parser = parse_finite)]
        zoom: f64,
        /// Image size in pixels, as WIDTHxHEIGHT.
        #[arg(long, default_value = "1280x720", value_parser = parse_size)]
        size: (u32, u32),
        /// Where to write the PNG [default: <run dir>/screenshots/].
        #[arg(short, long)]
        output: Option<PathBuf>,
    },
}

#[tokio::main]
async fn main() -> ExitCode {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_env("FACTOBOT_LOG"))
        .with_writer(std::io::stderr)
        .init();
    let cli = Cli::parse();
    match cli.command {
        Command::Daemon {
            factorio_dir,
            run_dir,
            mod_dir,
            game_port,
            listen,
            rcon_port,
            seed,
            save,
            camera,
            viewer,
            client_dir,
        } => {
            let config = ServerConfig {
                factorio_dir,
                run_dir,
                mod_dir,
                game_port,
                listen,
                rcon_port,
                seed,
                initial_save: save,
            };
            let viewers = daemon::Viewers {
                client_dir,
                kinds: [
                    (camera, viewer::Kind::Camera),
                    (viewer, viewer::Kind::Viewer),
                ]
                .into_iter()
                .filter_map(|(on, kind)| on.then_some(kind))
                .collect(),
            };
            let sockets = daemon::Sockets {
                dev: dev_socket(&cli.socket, cli.dev_socket),
                agent: cli.socket,
            };
            match daemon::run(config, viewers, sockets).await {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("fac daemon: {err:#}");
                    ExitCode::FAILURE
                }
            }
        }
        Command::Watch {
            server,
            name,
            mod_dir,
            client_dir,
        } => {
            let server = if server.contains(':') {
                server
            } else {
                format!("{server}:34197")
            };
            let state_dir = data_home("XDG_STATE_HOME", ".local/state").join("factobot/watch");
            match viewer::watch(&client_dir, &mod_dir, &state_dir, &server, &name).await {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("fac watch: {err:#}");
                    ExitCode::FAILURE
                }
            }
        }
        Command::Status => agent_call(&cli.socket, "status", Value::Null).await,
        Command::Observe { radius } => {
            agent_call(&cli.socket, "observe", json!({ "radius": radius })).await
        }
        Command::Inventory { items } => {
            let params = if items.is_empty() {
                Value::Null
            } else {
                json!({ "items": items })
            };
            agent_call(&cli.socket, "inventory", params).await
        }
        Command::Map => agent_call(&cli.socket, "map", Value::Null).await,
        Command::Walk {
            to: (x, y),
            within,
            wait,
        } => {
            let params = json!({ "x": x, "y": y, "within": within });
            job_call(&cli.socket, "walk", params, wait.wait).await
        }
        Command::Mine {
            at: (x, y),
            count,
            wait,
        } => {
            let params = json!({ "x": x, "y": y, "count": count });
            job_call(&cli.socket, "mine", params, wait.wait).await
        }
        Command::Craft {
            recipe,
            count,
            wait,
        } => {
            let params = json!({ "recipe": recipe, "count": count });
            job_call(&cli.socket, "craft", params, wait.wait).await
        }
        Command::Job { id, wait } => match wait.wait {
            Some(timeout) => {
                agent_call(&cli.socket, "wait", json!({ "id": id, "timeout": timeout })).await
            }
            None => agent_call(&cli.socket, "job", json!({ "id": id })).await,
        },
        Command::Jobs => agent_call(&cli.socket, "jobs", Value::Null).await,
        Command::Cancel { id } => agent_call(&cli.socket, "cancel", json!({ "id": id })).await,
        Command::Place {
            item,
            at: (x, y),
            direction,
            belt_type,
            to,
            spacing,
            wait,
        } => match to {
            Some((to_x, to_y)) => {
                let params = json!({
                    "item": item, "x": x, "y": y, "to_x": to_x, "to_y": to_y,
                    "direction": direction, "spacing": spacing,
                });
                job_call(&cli.socket, "place_line", params, wait).await
            }
            None => {
                let params = json!({
                    "item": item, "x": x, "y": y, "direction": direction, "belt_type": belt_type,
                });
                agent_call(&cli.socket, "place", params).await
            }
        },
        Command::Insert {
            at: (x, y),
            item,
            how_many,
            count,
        } => {
            let params = json!({ "x": x, "y": y, "item": item, "count": count.or(how_many) });
            agent_call(&cli.socket, "insert", params).await
        }
        Command::Take {
            at: (x, y),
            item,
            how_many,
            count,
        } => {
            let params = json!({ "x": x, "y": y, "item": item, "count": count.or(how_many) });
            agent_call(&cli.socket, "take", params).await
        }
        Command::Rotate { at: (x, y) } => {
            agent_call(&cli.socket, "rotate", json!({ "x": x, "y": y })).await
        }
        Command::Inspect { at: (x, y) } => {
            agent_call(&cli.socket, "inspect", json!({ "x": x, "y": y })).await
        }
        Command::Recipe { at: (x, y), recipe } => {
            let params = json!({ "x": x, "y": y, "recipe": recipe });
            agent_call(&cli.socket, "set_recipe", params).await
        }
        Command::Research {
            tech,
            cancel,
            show,
            researched,
        } => {
            let params = json!({
                "tech": tech, "cancel": cancel, "show": show, "researched": researched,
            });
            agent_call(&cli.socket, "research", params).await
        }
        Command::Launch { at: (x, y) } => {
            agent_call(&cli.socket, "launch", json!({ "x": x, "y": y })).await
        }
        Command::Dev(command) => {
            let socket = dev_socket(&cli.socket, cli.dev_socket);
            let (method, params) = match command {
                DevCommand::Lua { code } => {
                    let code = if code == "-" {
                        match std::io::read_to_string(std::io::stdin()) {
                            Ok(code) => code,
                            Err(err) => {
                                eprintln!("fac dev lua: reading stdin: {err}");
                                return ExitCode::FAILURE;
                            }
                        }
                    } else {
                        code
                    };
                    ("lua", serde_json::json!({ "code": code }))
                }
                DevCommand::Reload => ("reload", Value::Null),
                DevCommand::Snapshot { path } => {
                    let path = std::path::absolute(&path).unwrap_or(path);
                    ("snapshot", serde_json::json!({ "path": path }))
                }
                DevCommand::Hash => ("world_hash", Value::Null),
                DevCommand::Milestones => ("milestones", Value::Null),
                DevCommand::Screenshot {
                    at: (x, y),
                    zoom,
                    size: (width, height),
                    output,
                } => {
                    let output = output.map(|path| std::path::absolute(&path).unwrap_or(path));
                    (
                        "screenshot",
                        serde_json::json!({
                            "x": x, "y": y, "zoom": zoom,
                            "width": width, "height": height, "path": output,
                        }),
                    )
                }
            };
            agent_call(&socket, method, params).await
        }
    }
}

fn dev_socket(agent: &std::path::Path, explicit: Option<PathBuf>) -> PathBuf {
    explicit.unwrap_or_else(|| agent.with_file_name("dev.sock"))
}

fn parse_finite(text: &str) -> Result<f64, String> {
    match text.trim().parse::<f64>() {
        Ok(value) if value.is_finite() => Ok(value),
        _ => Err(format!("expected a finite number, got {text:?}")),
    }
}

fn parse_pair(text: &str) -> Result<(f64, f64), String> {
    let (a, b) = text.split_once(',').ok_or("expected X,Y")?;
    Ok((parse_finite(a)?, parse_finite(b)?))
}

fn parse_size(text: &str) -> Result<(u32, u32), String> {
    let (w, h) = text.split_once('x').ok_or("expected WIDTHxHEIGHT")?;
    match (w.parse(), h.parse()) {
        (Ok(w), Ok(h)) => Ok((w, h)),
        _ => Err(format!("expected WIDTHxHEIGHT, got {text:?}")),
    }
}

/// A player name that is a single plain path component, so joining it to the
/// watch state directory never leaves that directory.
fn parse_player_name(text: &str) -> Result<String, String> {
    let mut parts = std::path::Path::new(text).components();
    match (parts.next(), parts.next()) {
        (Some(std::path::Component::Normal(part)), None) if part == text => Ok(text.to_owned()),
        _ => Err(format!("expected a plain player name, got {text:?}")),
    }
}

/// Start a job, then with `--wait` block until it ends and print the job.
async fn job_call(
    socket: &std::path::Path,
    method: &str,
    params: Value,
    wait: Option<f64>,
) -> ExitCode {
    let Some(timeout) = wait else {
        return agent_call(socket, method, params).await;
    };
    let started = client::call(socket, method, params).await;
    let id = match &started {
        Ok(response) if response.ok => response.result.as_ref().and_then(|job| job["id"].as_u64()),
        _ => None,
    };
    match id {
        Some(id) => agent_call(socket, "wait", json!({ "id": id, "timeout": timeout })).await,
        None => print_response(started),
    }
}

async fn agent_call(socket: &std::path::Path, method: &str, params: Value) -> ExitCode {
    print_response(client::call(socket, method, params).await)
}

fn print_response(response: anyhow::Result<protocol::Response>) -> ExitCode {
    let (body, ok) = match response {
        Ok(response) => {
            let ok = response.ok;
            (serde_json::to_value(&response), ok)
        }
        Err(err) => (
            Ok(json!({
                "ok": false,
                "error": {"code": "unavailable", "message": format!("{err:#}")},
            })),
            false,
        ),
    };
    match body.map(|body| println!("{body}")) {
        Ok(()) if ok => ExitCode::SUCCESS,
        _ => ExitCode::FAILURE,
    }
}

fn data_home(var: &str, fallback: &str) -> PathBuf {
    std::env::var_os(var).map_or_else(
        || PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(fallback),
        PathBuf::from,
    )
}

fn default_socket() -> PathBuf {
    std::env::var_os("XDG_RUNTIME_DIR")
        .map_or_else(
            || std::env::temp_dir().join(format!("factobot-{}", whoami())),
            PathBuf::from,
        )
        .join("factobot/fac.sock")
}

fn whoami() -> String {
    std::env::var("USER").unwrap_or_else(|_| "user".into())
}

fn hostname() -> String {
    std::fs::read_to_string("/proc/sys/kernel/hostname")
        .map(|name| name.trim().to_owned())
        .unwrap_or_else(|_| "host".into())
}

/// `FACTORIO_VERSION` comes from mise.toml, read at runtime or else baked in
/// when `fac` was built under mise.
fn factorio_version() -> String {
    std::env::var("FACTORIO_VERSION")
        .ok()
        .or(option_env!("FACTORIO_VERSION").map(str::to_owned))
        .unwrap_or_default()
}

fn default_factorio_dir() -> PathBuf {
    data_home("XDG_CACHE_HOME", ".cache")
        .join("factobot/factorio")
        .join(factorio_version())
}

/// Where `scripts/fetch-factorio --client` puts the graphical build.
fn default_client_dir() -> PathBuf {
    data_home("XDG_CACHE_HOME", ".cache")
        .join("factobot/factorio")
        .join(format!("{}-client", factorio_version()))
}

fn default_run_dir() -> PathBuf {
    data_home("XDG_STATE_HOME", ".local/state").join("factobot/run")
}
