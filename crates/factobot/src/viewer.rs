//! Graphical Factorio clients that join a game server as spectators.
//!
//! - The **camera** renders under its own Xvfb display (Mesa llvmpipe, no
//!   GPU) and takes screenshots for `fac dev screenshot`.
//! - The **viewer** opens a normal window on the caller's display so a person
//!   can watch the game live.
//! - **`fac watch`** opens the same window on another machine, joining a
//!   daemon started with `--listen` (`watch`).
//!
//! All need the graphical build (`scripts/fetch-factorio --client`). The mod
//! turns every player into a spectator without a character, so watching
//! never changes the world.

use std::fs;
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use anyhow::{Context, Result, bail};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::{Child, Command};

use crate::server;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Camera,
    Viewer,
}

impl Kind {
    pub fn player_name(self) -> &'static str {
        match self {
            Self::Camera => "factobot-camera",
            Self::Viewer => "factobot-viewer",
        }
    }
}

pub struct Viewer {
    pub kind: Kind,
    /// The client's write-data directory (`script-output/` lives here).
    pub write_dir: PathBuf,
    client: Child,
    xvfb: Option<Child>,
}

impl Viewer {
    /// Launch the client and point it at the server. Joining finishes
    /// asynchronously; the daemon waits for the player to show up in game.
    pub async fn start(
        kind: Kind,
        client_dir: &Path,
        mods_dir: &Path,
        run_dir: &Path,
        server: SocketAddr,
    ) -> Result<Self> {
        let dir = run_dir.join(kind.player_name());
        // The camera renders every frame on the CPU (Mesa llvmpipe), over 200%
        // of a core with nobody watching, and has no frame-rate cap. It starts
        // under `nice`, so every Factorio thread, llvmpipe workers included,
        // inherits the low priority. At low priority it yields to the server
        // and to anything else in its scheduling group: its cpu cgroup, or with
        // the cpu controller off, its session's autogroup (the harness starts
        // each world in a session of its own, so then only that world). Nice
        // does not reach across groups (other systemd slices, users, services
        // or sessions), so it competes with those at normal weight.
        // Screenshots just take longer under load.
        let nice = (kind == Kind::Camera).then_some(15);
        let (mut command, write_dir) = client_command(
            client_dir,
            &dir,
            mods_dir,
            kind.player_name(),
            &server.to_string(),
            nice,
        )?;
        command.arg("--disable-audio");
        let xvfb = match kind {
            Kind::Camera => {
                let (xvfb, display) = start_xvfb(&dir).await?;
                command
                    .arg("--window-size")
                    .arg("1280x720")
                    .env("DISPLAY", display)
                    .env_remove("WAYLAND_DISPLAY");
                Some(xvfb)
            }
            Kind::Viewer => None,
        };
        let client = command.spawn().context("starting graphical Factorio")?;
        Ok(Self {
            kind,
            write_dir,
            client,
            xvfb,
        })
    }

    pub fn exit_status(&mut self) -> Option<std::process::ExitStatus> {
        self.client.try_wait().ok().flatten()
    }

    pub async fn stop(&mut self) {
        let _ = self.client.kill().await;
        if let Some(xvfb) = &mut self.xvfb {
            let _ = xvfb.kill().await;
        }
    }
}

/// Join the server at `server` (`HOST:PORT`) in a window on this display as
/// the spectator `name`, and return once the window closes. The client
/// loads the factobot mod from `mod_dir`, which must match the server's copy
/// file for file, or Factorio refuses the join.
pub async fn watch(
    client_dir: &Path,
    mod_dir: &Path,
    state_dir: &Path,
    server: &str,
    name: &str,
) -> Result<()> {
    let mod_dir = mod_dir
        .canonicalize()
        .with_context(|| format!("mod directory {}", mod_dir.display()))?;
    let dir = state_dir.join(name);
    let mods = dir.join("mods");
    server::write_mods(&mods, &mod_dir)?;
    let (mut command, _) = client_command(client_dir, &dir, &mods, name, server, None)?;
    let status = command
        .spawn()
        .context("starting graphical Factorio")?
        .wait()
        .await?;
    if !status.success() {
        bail!(
            "Factorio exited with {status}; see {}",
            dir.join("client.log").display()
        );
    }
    Ok(())
}

/// A graphical client that joins `server` as `name`, with its config,
/// write-data and log under `dir`, started under `nice -n <nice>` when
/// given. Returns the command and the write-data directory.
fn client_command(
    client_dir: &Path,
    dir: &Path,
    mods_dir: &Path,
    name: &str,
    server: &str,
    nice: Option<u8>,
) -> Result<(Command, PathBuf)> {
    let binary = client_dir.join("bin/x64/factorio");
    if !binary.is_file() {
        bail!(
            "no graphical Factorio at {}; run `mise run fetch-factorio -- --client` (needs FACTORIO_TOKEN)",
            binary.display()
        );
    }
    let write_dir = dir.join("write-data");
    fs::create_dir_all(&write_dir)?;
    let config_ini = dir.join("config.ini");
    fs::write(
        &config_ini,
        format!(
            "[path]\nread-data={}\nwrite-data={}\n",
            client_dir.join("data").display(),
            write_dir.display()
        ),
    )?;
    // The server runs without user verification, so a bare username is
    // enough to join. No account token goes near the client.
    fs::write(
        write_dir.join("player-data.json"),
        format!("{}\n", serde_json::json!({ "service-username": name })),
    )?;

    let log = fs::File::create(dir.join("client.log"))?;
    // `nice` execs Factorio, so the child's pid is still Factorio's.
    let mut command = match nice {
        Some(n) => {
            let mut command = Command::new("nice");
            command.arg("-n").arg(n.to_string()).arg(&binary);
            command
        }
        None => Command::new(&binary),
    };
    command
        .arg("--config")
        .arg(&config_ini)
        .arg("--mod-directory")
        .arg(mods_dir)
        .arg("--mp-connect")
        .arg(server)
        .stdin(Stdio::null())
        .stdout(Stdio::from(log.try_clone()?))
        .stderr(Stdio::from(log))
        .kill_on_drop(true);
    Ok((command, write_dir))
}

/// Start Xvfb on a free display number and return it with `:N`.
async fn start_xvfb(dir: &Path) -> Result<(Child, String)> {
    // `-displayfd 1`: Xvfb picks a free display and prints its number on
    // stdout once it accepts connections.
    let log = fs::File::create(dir.join("xvfb.log"))?;
    let mut child = Command::new("Xvfb")
        .args([
            "-displayfd",
            "1",
            "-screen",
            "0",
            "1280x720x24",
            "-nolisten",
            "tcp",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(log))
        .kill_on_drop(true)
        .spawn()
        .context("starting Xvfb (install xorg-server-xvfb)")?;
    let stdout = child.stdout.take().context("Xvfb stdout")?;
    let mut line = String::new();
    tokio::time::timeout(
        Duration::from_secs(20),
        BufReader::new(stdout).read_line(&mut line),
    )
    .await
    .context("Xvfb did not report a display within 20 s")??;
    let number = line.trim();
    if number.is_empty() {
        bail!(
            "Xvfb exited without a display; see {}",
            dir.join("xvfb.log").display()
        );
    }
    Ok((child, format!(":{number}")))
}
