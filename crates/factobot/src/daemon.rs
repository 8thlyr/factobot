//! The factobot daemon: owns one game server and its RCON connection, and
//! serves the socket protocol in `protocol.rs` on two sockets:
//!
//! - the agent socket, with the agent-facing methods only;
//! - the dev socket, with those plus harness tools (`lua`, `reload`,
//!   `snapshot`, `world_hash`). Agents never get this socket.
//!
//! Every call on either socket is appended to `<run_dir>/calls.jsonl`.

use std::fs;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result, bail};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};
use tokio::signal::unix::{SignalKind, signal};
use tokio::sync::Mutex;

use crate::protocol::{ErrorBody, ErrorCode, PROTOCOL_VERSION, Request, Response};
use crate::rcon::Rcon;
use crate::server::{Server, ServerConfig};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Surface {
    Agent,
    Dev,
}

impl Surface {
    fn name(self) -> &'static str {
        match self {
            Self::Agent => "agent",
            Self::Dev => "dev",
        }
    }
}

struct Game {
    server: Server,
    rcon: Rcon,
}

struct State {
    config: ServerConfig,
    game: Mutex<Game>,
    calls: std::sync::Mutex<fs::File>,
}

pub struct Sockets {
    pub agent: PathBuf,
    pub dev: PathBuf,
}

pub async fn run(config: ServerConfig, sockets: Sockets) -> Result<()> {
    // Install handlers before start-up: it can take a minute, and a signal
    // that hit the default handler would orphan the Factorio child.
    let mut sigint = signal(SignalKind::interrupt())?;
    let mut sigterm = signal(SignalKind::terminate())?;
    let agent_listener = bind(&sockets.agent)?;
    let dev_listener = match bind(&sockets.dev) {
        Ok(listener) => listener,
        Err(err) => {
            let _ = fs::remove_file(&sockets.agent);
            return Err(err);
        }
    };
    let remove_sockets = || {
        let _ = fs::remove_file(&sockets.agent);
        let _ = fs::remove_file(&sockets.dev);
    };
    let calls_path = config.run_dir.join("calls.jsonl");
    let calls = match fs::create_dir_all(&config.run_dir).and_then(|()| {
        fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&calls_path)
    }) {
        Ok(calls) => calls,
        Err(err) => {
            remove_sockets();
            return Err(
                anyhow::Error::from(err).context(format!("opening {}", calls_path.display()))
            );
        }
    };

    let started = tokio::select! {
        // Dropping the start future kills the child (`kill_on_drop`).
        _ = sigint.recv() => None,
        _ = sigterm.recv() => None,
        started = Server::start(&config) => Some(started),
    };
    let (server, rcon) = match started {
        Some(Ok(started)) => started,
        Some(Err(err)) => {
            remove_sockets();
            return Err(err);
        }
        None => {
            remove_sockets();
            return Ok(());
        }
    };
    let state = Arc::new(State {
        config,
        game: Mutex::new(Game { server, rcon }),
        calls: std::sync::Mutex::new(calls),
    });
    eprintln!(
        "factobot daemon ready on {} (dev: {})",
        sockets.agent.display(),
        sockets.dev.display()
    );

    let outcome = tokio::select! {
        _ = sigint.recv() => Ok(()),
        _ = sigterm.recv() => Ok(()),
        err = watch_server(state.clone()) => Err(err),
        err = accept_loop(agent_listener, state.clone(), Surface::Agent) => Err(err),
        err = accept_loop(dev_listener, state.clone(), Surface::Dev) => Err(err),
    };

    remove_sockets();
    let mut game = state.game.lock().await;
    let Game { server, rcon } = &mut *game;
    server.stop(Some(rcon)).await?;
    outcome
}

/// Fails once the game server has exited outside a restart: after a crash,
/// or when `reload`/`snapshot` could not start it again. The daemon then
/// exits non-zero instead of answering `unavailable` forever.
async fn watch_server(state: Arc<State>) -> anyhow::Error {
    loop {
        tokio::time::sleep(Duration::from_millis(500)).await;
        if let Some(status) = state.game.lock().await.server.exit_status() {
            return anyhow::anyhow!(
                "Factorio exited unexpectedly ({status}); see {}",
                state.config.run_dir.join("server.log").display()
            );
        }
    }
}

fn bind(socket: &Path) -> Result<UnixListener> {
    if let Some(dir) = socket.parent().filter(|dir| !dir.exists()) {
        fs::create_dir_all(dir)?;
        fs::set_permissions(dir, fs::Permissions::from_mode(0o700))?;
    }
    if socket.exists() {
        if std::os::unix::net::UnixStream::connect(socket).is_ok() {
            bail!("a daemon is already listening on {}", socket.display());
        }
        fs::remove_file(socket).with_context(|| format!("removing stale {}", socket.display()))?;
    }
    UnixListener::bind(socket).with_context(|| format!("binding {}", socket.display()))
}

async fn accept_loop(listener: UnixListener, state: Arc<State>, surface: Surface) -> anyhow::Error {
    loop {
        match listener.accept().await {
            Ok((stream, _)) => {
                let state = state.clone();
                tokio::spawn(async move {
                    if let Err(err) = serve(stream, state, surface).await {
                        tracing::debug!("client connection ended: {err}");
                    }
                });
            }
            Err(err) => return err.into(),
        }
    }
}

async fn serve(stream: UnixStream, state: Arc<State>, surface: Surface) -> Result<()> {
    let (read, mut write) = stream.into_split();
    let mut lines = BufReader::new(read).lines();
    while let Some(line) = lines.next_line().await? {
        let started = Instant::now();
        let (response, request, tick) = match serde_json::from_str::<Request>(&line) {
            Ok(request) if request.v != PROTOCOL_VERSION => (
                Response::err(
                    request.id,
                    ErrorCode::BadRequest,
                    format!(
                        "protocol version {} is not supported; this daemon speaks {PROTOCOL_VERSION}",
                        request.v
                    ),
                ),
                Some(request),
                None,
            ),
            Ok(request) => {
                let (outcome, tick) = handle(&state, surface, &request).await;
                let response = match outcome {
                    Ok(result) => Response::ok(request.id, result),
                    Err(error) => Response::err(request.id, error.code, error.message),
                };
                (response, Some(request), tick)
            }
            Err(err) => (
                Response::err(0, ErrorCode::BadRequest, format!("invalid request: {err}")),
                None,
                None,
            ),
        };
        log_call(&state, surface, request.as_ref(), &response, tick, started);
        let mut out = serde_json::to_vec(&response)?;
        out.push(b'\n');
        write.write_all(&out).await?;
    }
    Ok(())
}

fn log_call(
    state: &State,
    surface: Surface,
    request: Option<&Request>,
    response: &Response,
    tick: Option<u64>,
    started: Instant,
) {
    let unix_ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |elapsed| elapsed.as_millis());
    let entry = json!({
        "unix_ms": unix_ms,
        "duration_ms": started.elapsed().as_secs_f64() * 1000.0,
        "surface": surface.name(),
        "tick": tick,
        "method": request.map(|r| r.method.as_str()),
        "params": request.map(|r| &r.params),
        "response": response,
    });
    let mut line = entry.to_string();
    line.push('\n');
    let mut file = state
        .calls
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner);
    if let Err(err) = file.write_all(line.as_bytes()) {
        tracing::warn!("could not append to calls.jsonl: {err}");
    }
}

type Outcome = (Result<Value, ErrorBody>, Option<u64>);

async fn handle(state: &State, surface: Surface, request: &Request) -> Outcome {
    match (surface, request.method.as_str()) {
        (_, "status") => match call_mod(state, "status", &Value::Null).await {
            Ok((game, tick)) => (
                Ok(json!({
                    "daemon": {
                        "version": env!("CARGO_PKG_VERSION"),
                        "protocol": PROTOCOL_VERSION,
                    },
                    "game": game,
                })),
                Some(tick),
            ),
            Err(err) => (Err(err), None),
        },
        (Surface::Dev, "world_hash") => split(call_mod(state, "world_hash", &Value::Null).await),
        (Surface::Dev, "lua") => match request.params.get("code").and_then(Value::as_str) {
            Some(code) => split(call_command(state, &format!("/factobot-dev {code}")).await),
            None => (
                Err(bad_params("lua needs params {\"code\": \"<lua>\"}")),
                None,
            ),
        },
        (Surface::Dev, "reload") => (restart(state, None).await.map(|()| json!({})), None),
        (Surface::Dev, "snapshot") => match request.params.get("path").and_then(Value::as_str) {
            Some(path) => {
                let path = PathBuf::from(path);
                (
                    restart(state, Some(&path))
                        .await
                        .map(|()| json!({ "path": path })),
                    None,
                )
            }
            None => (
                Err(bad_params(
                    "snapshot needs params {\"path\": \"<file.zip>\"}",
                )),
                None,
            ),
        },
        (_, other) => (
            Err(ErrorBody {
                code: ErrorCode::UnknownMethod,
                message: format!("unknown method {other:?}"),
            }),
            None,
        ),
    }
}

fn split(result: Result<(Value, u64), ErrorBody>) -> Outcome {
    match result {
        Ok((value, tick)) => (Ok(value), Some(tick)),
        Err(err) => (Err(err), None),
    }
}

fn bad_params(message: &str) -> ErrorBody {
    ErrorBody {
        code: ErrorCode::BadRequest,
        message: message.to_owned(),
    }
}

/// Stop the server (it saves on quit), optionally copy the save to
/// `snapshot`, and start it again from that save with the current mod code.
async fn restart(state: &State, snapshot: Option<&Path>) -> Result<(), ErrorBody> {
    let unavailable = |err: anyhow::Error| ErrorBody {
        code: ErrorCode::Unavailable,
        message: format!("{err:#}"),
    };
    let mut game = state.game.lock().await;
    let Game { server, rcon } = &mut *game;
    server.stop(Some(rcon)).await.map_err(unavailable)?;
    // A bad snapshot path must not leave the world down: start the server
    // again whatever the copy did, then report the copy's error.
    let copied = match snapshot {
        Some(path) => copy_save(&state.config.run_dir.join("save.zip"), path),
        None => Ok(()),
    };
    let (server, rcon) = Server::start(&state.config).await.map_err(unavailable)?;
    *game = Game { server, rcon };
    copied.map_err(|err| ErrorBody {
        code: ErrorCode::BadRequest,
        message: format!("{err:#}"),
    })
}

fn copy_save(save: &Path, to: &Path) -> Result<()> {
    if let Some(dir) = to.parent().filter(|dir| !dir.as_os_str().is_empty()) {
        fs::create_dir_all(dir).with_context(|| format!("creating {}", dir.display()))?;
    }
    fs::copy(save, to).with_context(|| format!("copying the save to {}", to.display()))?;
    Ok(())
}

/// Call a method of the factobot mod's `/factobot` command.
async fn call_mod(state: &State, method: &str, params: &Value) -> Result<(Value, u64), ErrorBody> {
    call_command(state, &format!("/factobot {method} {params}")).await
}

/// Run a mod command and unwrap its `{ok, result | error, tick}` reply.
async fn call_command(state: &State, command: &str) -> Result<(Value, u64), ErrorBody> {
    let raw = {
        let mut game = state.game.lock().await;
        match game.rcon.exec(command).await {
            Ok(raw) => raw,
            Err(err) => {
                let status = game
                    .server
                    .exit_status()
                    .map(|status| format!(" (Factorio exited: {status})"))
                    .unwrap_or_default();
                return Err(ErrorBody {
                    code: ErrorCode::Unavailable,
                    message: format!("{err}{status}"),
                });
            }
        }
    };
    let reply: Value = serde_json::from_str(raw.trim()).map_err(|err| ErrorBody {
        code: ErrorCode::GameError,
        message: format!("mod returned non-JSON ({err}): {}", raw.trim()),
    })?;
    let tick = reply["tick"].as_u64().unwrap_or_default();
    if reply["ok"] == Value::Bool(true) {
        Ok((reply["result"].clone(), tick))
    } else {
        Err(ErrorBody {
            code: ErrorCode::GameError,
            message: reply["error"]
                .as_str()
                .unwrap_or("mod reported an error without a message")
                .to_owned(),
        })
    }
}
