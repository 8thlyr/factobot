//! Graphical Factorio clients that join the daemon's server as spectators.
//!
//! - The **camera** renders under its own Xvfb display (Mesa llvmpipe, no
//!   GPU) and takes screenshots for `fac dev screenshot`.
//! - The **viewer** opens a normal window on the caller's display so a person
//!   can watch the game live.
//!
//! Both need the graphical build (`scripts/fetch-factorio --client`). The mod
//! turns any player named `factobot-*` into a spectator without a character,
//! so watching never changes the world.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use anyhow::{Context, Result, bail};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::{Child, Command};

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
        game_port: u16,
    ) -> Result<Self> {
        let binary = client_dir.join("bin/x64/factorio");
        if !binary.is_file() {
            bail!(
                "no graphical Factorio at {}; run `mise run fetch-factorio -- --client` (needs FACTORIO_TOKEN)",
                binary.display()
            );
        }
        let dir = run_dir.join(kind.player_name());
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
            format!("{{\"service-username\": \"{}\"}}\n", kind.player_name()),
        )?;

        let (xvfb, display) = match kind {
            Kind::Camera => {
                let (xvfb, display) = start_xvfb(&dir).await?;
                (Some(xvfb), Some(display))
            }
            Kind::Viewer => (None, None),
        };

        let log = fs::File::create(dir.join("client.log"))?;
        // The camera renders every frame on the CPU (Mesa llvmpipe), over
        // 200% of a core with nobody watching, and has no frame-rate cap.
        // At low priority it yields to the server, which shares its cgroup,
        // and to other processes in that cgroup. Nice does not reach across
        // cpu-controller cgroups (other systemd slices, users or services),
        // so it competes with those at normal weight. Screenshots just take
        // longer under load.
        let mut command = match kind {
            Kind::Camera => {
                let mut nice = Command::new("nice");
                nice.args(["-n", "15"]).arg(&binary);
                nice
            }
            Kind::Viewer => Command::new(&binary),
        };
        command
            .arg("--config")
            .arg(&config_ini)
            .arg("--mod-directory")
            .arg(mods_dir)
            .arg("--mp-connect")
            .arg(format!("127.0.0.1:{game_port}"))
            .arg("--disable-audio")
            .stdin(Stdio::null())
            .stdout(Stdio::from(log.try_clone()?))
            .stderr(Stdio::from(log))
            .kill_on_drop(true);
        if let Some(display) = display {
            command
                .arg("--window-size")
                .arg("1280x720")
                .env("DISPLAY", display)
                .env_remove("WAYLAND_DISPLAY");
        }
        let client = command
            .spawn()
            .with_context(|| format!("starting {}", binary.display()))?;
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
