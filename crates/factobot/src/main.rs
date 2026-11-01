mod client;
mod daemon;
mod protocol;
mod rcon;
mod server;

use std::path::PathBuf;
use std::process::ExitCode;

use clap::{Parser, Subcommand};
use serde_json::Value;

use crate::server::ServerConfig;

/// Play Factorio from the command line. Every command prints one JSON object
/// on stdout: `{"ok": true, "result": ...}` or `{"ok": false, "error": ...}`.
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
    /// Run the daemon in the foreground: start a headless server, then serve
    /// agent commands until SIGINT or SIGTERM. Harness use only.
    #[command(
        hide = true,
        after_help = "Examples:\n  fac daemon\n  fac daemon --seed 42\n  fac daemon --save tests/worlds/start.zip\n  fac daemon --run-dir /tmp/fb-1 --rcon-port 27016 --game-port 34198 --socket /tmp/fb-1/fac.sock"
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
        #[arg(long, default_value_t = 27015)]
        rcon_port: u16,
        /// Map seed for a new world (only used when the run directory has no save).
        #[arg(long, conflicts_with = "save")]
        seed: Option<u32>,
        /// Start from a copy of this save (only used when the run directory has no save).
        #[arg(long)]
        save: Option<PathBuf>,
    },
    /// Harness debug tools on the dev socket. Agents do not get this socket.
    #[command(hide = true, subcommand)]
    Dev(DevCommand),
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
            rcon_port,
            seed,
            save,
        } => {
            let config = ServerConfig {
                factorio_dir,
                run_dir,
                mod_dir,
                game_port,
                rcon_port,
                seed,
                initial_save: save,
            };
            let sockets = daemon::Sockets {
                dev: dev_socket(&cli.socket, cli.dev_socket),
                agent: cli.socket,
            };
            match daemon::run(config, sockets).await {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("fac daemon: {err:#}");
                    ExitCode::FAILURE
                }
            }
        }
        Command::Status => agent_call(&cli.socket, "status", Value::Null).await,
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
            };
            agent_call(&socket, method, params).await
        }
    }
}

fn dev_socket(agent: &std::path::Path, explicit: Option<PathBuf>) -> PathBuf {
    explicit.unwrap_or_else(|| agent.with_file_name("dev.sock"))
}

async fn agent_call(socket: &std::path::Path, method: &str, params: Value) -> ExitCode {
    let response = client::call(socket, method, params).await;
    let (body, ok) = match response {
        Ok(response) => {
            let ok = response.ok;
            (serde_json::to_value(&response), ok)
        }
        Err(err) => (
            Ok(serde_json::json!({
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

/// `FACTORIO_VERSION` comes from mise.toml, read at runtime or else baked in
/// when `fac` was built under mise.
fn default_factorio_dir() -> PathBuf {
    let version = std::env::var("FACTORIO_VERSION")
        .ok()
        .or(option_env!("FACTORIO_VERSION").map(str::to_owned))
        .unwrap_or_default();
    data_home("XDG_CACHE_HOME", ".cache")
        .join("factobot/factorio")
        .join(version)
}

fn default_run_dir() -> PathBuf {
    data_home("XDG_STATE_HOME", ".local/state").join("factobot/run")
}
