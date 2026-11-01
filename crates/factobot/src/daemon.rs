//! The factobot daemon: owns one game server and its RCON connection, and
//! serves the socket protocol in `protocol.rs` to the CLI and other clients.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{Context, Result, bail};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};
use tokio::signal::unix::{SignalKind, signal};
use tokio::sync::Mutex;

use crate::protocol::{ErrorBody, ErrorCode, PROTOCOL_VERSION, Request, Response};
use crate::rcon::Rcon;
use crate::server::{Server, ServerConfig};

struct State {
    rcon: Mutex<Rcon>,
}

pub async fn run(config: ServerConfig, socket: PathBuf) -> Result<()> {
    // Install handlers before start-up: it can take a minute, and a signal
    // that hit the default handler would orphan the Factorio child.
    let mut sigint = signal(SignalKind::interrupt())?;
    let mut sigterm = signal(SignalKind::terminate())?;
    let listener = bind(&socket)?;
    let started = tokio::select! {
        // Dropping the start future kills the child (`kill_on_drop`).
        _ = sigint.recv() => None,
        _ = sigterm.recv() => None,
        started = Server::start(&config) => Some(started),
    };
    let (mut server, rcon) = match started {
        Some(Ok(started)) => started,
        Some(Err(err)) => {
            let _ = fs::remove_file(&socket);
            return Err(err);
        }
        None => {
            let _ = fs::remove_file(&socket);
            return Ok(());
        }
    };
    let state = Arc::new(State {
        rcon: Mutex::new(rcon),
    });
    eprintln!("factobot daemon ready on {}", socket.display());

    let outcome = tokio::select! {
        _ = sigint.recv() => Ok(()),
        _ = sigterm.recv() => Ok(()),
        status = server.exited() => Err(anyhow::anyhow!("Factorio exited unexpectedly ({status:?})")),
        err = accept_loop(listener, state.clone()) => Err(err),
    };

    let _ = fs::remove_file(&socket);
    if outcome.is_ok() {
        let mut rcon = state.rcon.lock().await;
        server.stop(Some(&mut rcon)).await?;
    }
    outcome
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

async fn accept_loop(listener: UnixListener, state: Arc<State>) -> anyhow::Error {
    loop {
        match listener.accept().await {
            Ok((stream, _)) => {
                let state = state.clone();
                tokio::spawn(async move {
                    if let Err(err) = serve(stream, state).await {
                        tracing::debug!("client connection ended: {err}");
                    }
                });
            }
            Err(err) => return err.into(),
        }
    }
}

async fn serve(stream: UnixStream, state: Arc<State>) -> Result<()> {
    let (read, mut write) = stream.into_split();
    let mut lines = BufReader::new(read).lines();
    while let Some(line) = lines.next_line().await? {
        let response = match serde_json::from_str::<Request>(&line) {
            Ok(request) if request.v != PROTOCOL_VERSION => Response::err(
                request.id,
                ErrorCode::BadRequest,
                format!(
                    "protocol version {} is not supported; this daemon speaks {PROTOCOL_VERSION}",
                    request.v
                ),
            ),
            Ok(request) => match handle(&state, &request).await {
                Ok(result) => Response::ok(request.id, result),
                Err(error) => Response::err(request.id, error.code, error.message),
            },
            Err(err) => Response::err(0, ErrorCode::BadRequest, format!("invalid request: {err}")),
        };
        let mut out = serde_json::to_vec(&response)?;
        out.push(b'\n');
        write.write_all(&out).await?;
    }
    Ok(())
}

async fn handle(state: &State, request: &Request) -> Result<Value, ErrorBody> {
    match request.method.as_str() {
        "status" => {
            let game = call_mod(state, "status", &Value::Null).await?;
            Ok(json!({
                "daemon": {
                    "version": env!("CARGO_PKG_VERSION"),
                    "protocol": PROTOCOL_VERSION,
                },
                "game": game,
            }))
        }
        other => Err(ErrorBody {
            code: ErrorCode::UnknownMethod,
            message: format!("unknown method {other:?}"),
        }),
    }
}

/// Call a method of the factobot mod's `/factobot` command and unwrap its
/// `{ok, result | error}` reply.
async fn call_mod(state: &State, method: &str, params: &Value) -> Result<Value, ErrorBody> {
    let command = format!("/factobot {method} {params}");
    let raw = state
        .rcon
        .lock()
        .await
        .exec(&command)
        .await
        .map_err(|err| ErrorBody {
            code: ErrorCode::Unavailable,
            message: err.to_string(),
        })?;
    let reply: Value = serde_json::from_str(raw.trim()).map_err(|err| ErrorBody {
        code: ErrorCode::GameError,
        message: format!("mod returned non-JSON ({err}): {}", raw.trim()),
    })?;
    if reply["ok"] == Value::Bool(true) {
        Ok(reply["result"].clone())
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
