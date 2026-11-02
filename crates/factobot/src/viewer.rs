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
//!
//! Loading sprites takes a client about 45 s of every CPU thread, and
//! several minutes on a loaded machine, so clients share one sprite atlas
//! cache per client build (`atlas-cache/` beside its `bin/`): with it a
//! client starts in about 5 s.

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
    client_dir: PathBuf,
    atlas: Atlas,
    client: Child,
    xvfb: Option<Child>,
}

impl Viewer {
    /// Launch the client and point it at the server. Joining finishes
    /// asynchronously; the daemon waits for the player to show up in game,
    /// then calls `publish_atlas`.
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
        let xvfb = match kind {
            Kind::Camera => Some(start_xvfb(&dir).await?),
            Kind::Viewer => None,
        };
        let display = xvfb.as_ref().map(|(_, display)| display.clone());
        let (client, write_dir, atlas) = spawn_client(
            client_dir,
            &dir,
            mods_dir,
            kind.player_name(),
            &server.to_string(),
            nice,
            |command| {
                command.arg("--disable-audio");
                if let Some(display) = &display {
                    command
                        .arg("--window-size")
                        .arg("1280x720")
                        .env("DISPLAY", display)
                        .env_remove("WAYLAND_DISPLAY");
                }
            },
        )
        .await?;
        Ok(Self {
            kind,
            write_dir,
            client_dir: client_dir.to_path_buf(),
            atlas,
            client,
            xvfb: xvfb.map(|(xvfb, _)| xvfb),
        })
    }

    /// Once the client is in game, its sprite atlas is complete: when it
    /// built one, share it with the clients that start after it.
    pub async fn publish_atlas(&mut self) -> Result<()> {
        if self.atlas != Atlas::Build {
            return Ok(());
        }
        self.atlas = Atlas::Off;
        let (write_dir, shared) = (self.write_dir.clone(), shared_atlas(&self.client_dir));
        tokio::task::spawn_blocking(move || publish_atlas(&write_dir, &shared)).await?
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
    let (mut client, write_dir, atlas) =
        spawn_client(client_dir, &dir, &mods, name, server, None, |_| {}).await?;
    let status = client.wait().await?;
    // The window closed. A client that got as far as joining wrote its whole
    // atlas; share it with the next one.
    let log = fs::read(dir.join("client.log")).unwrap_or_default();
    if atlas == Atlas::Build && String::from_utf8_lossy(&log).contains("Factorio initialised") {
        let shared = shared_atlas(client_dir);
        if let Err(err) =
            tokio::task::spawn_blocking(move || publish_atlas(&write_dir, &shared)).await?
        {
            eprintln!("fac watch: sprite atlas not shared: {err:#}");
        }
    }
    if !status.success() {
        bail!(
            "Factorio exited with {status}; see {}",
            dir.join("client.log").display()
        );
    }
    Ok(())
}

/// How a client uses the shared sprite atlas cache.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Atlas {
    /// A mod ships images, which the cache would have to include.
    Off,
    /// Load the shared cache, read-only.
    Shared,
    /// Build a cache in write-data, to publish once the client is in game.
    Build,
}

/// What `cache-sprite-atlas` writes into write-data: about 1.1 GB.
const ATLAS_FILES: [&str; 2] = ["atlas-cache.dat", "crop-cache.dat"];

fn shared_atlas(client_dir: &Path) -> PathBuf {
    client_dir.join("atlas-cache")
}

/// Start a client from `client_command` plus `setup`. With the shared atlas
/// cache, wait until the client has read it: a cache made for another
/// renderer (a Mesa or GPU change) is rejected, and the client then stalls
/// trying to rewrite the read-only files. That cache is moved aside and the
/// client restarted to build a new one.
async fn spawn_client(
    client_dir: &Path,
    dir: &Path,
    mods_dir: &Path,
    name: &str,
    server: &str,
    nice: Option<u8>,
    setup: impl Fn(&mut Command),
) -> Result<(Child, PathBuf, Atlas)> {
    let shared = shared_atlas(client_dir);
    let mut atlas = if mods_have_images(mods_dir)? {
        Atlas::Off
    } else if ATLAS_FILES.iter().all(|f| shared.join(f).is_file()) {
        Atlas::Shared
    } else {
        Atlas::Build
    };
    loop {
        let (mut command, write_dir) =
            client_command(client_dir, dir, mods_dir, name, server, nice, atlas)?;
        setup(&mut command);
        let mut client = command.spawn().context("starting graphical Factorio")?;
        if atlas == Atlas::Shared && !read_shared_atlas(&dir.join("client.log"), &mut client).await
        {
            let _ = client.kill().await;
            let stale = shared.with_file_name(format!("atlas-cache.stale-{}", std::process::id()));
            if fs::rename(&shared, &stale).is_ok() {
                let _ = fs::remove_dir_all(&stale);
            }
            atlas = Atlas::Build;
            continue;
        }
        return Ok((client, write_dir, atlas));
    }
}

/// Whether the client read the shared atlas cache. Factorio logs which way
/// it went within seconds of starting; a client that exits first, or never
/// says, is left to the caller's own checks.
async fn read_shared_atlas(log: &Path, client: &mut Child) -> bool {
    let deadline = tokio::time::Instant::now() + Duration::from_secs(120);
    while tokio::time::Instant::now() < deadline {
        let text = fs::read(log).unwrap_or_default();
        let text = String::from_utf8_lossy(&text);
        if text.contains("Atlases loaded from disk cache") {
            return true;
        }
        if text.contains("Atlases were not loaded from disk cache") {
            return false;
        }
        if client.try_wait().ok().flatten().is_some() {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(250)).await;
    }
    true
}

/// Copy the atlas cache a client built into the shared directory. Two
/// clients that built one at once both copy; the first rename wins.
fn publish_atlas(write_dir: &Path, shared: &Path) -> Result<()> {
    if shared.exists() {
        return Ok(());
    }
    let staging = shared.with_file_name(format!("atlas-cache.new-{}", std::process::id()));
    let result = (|| -> Result<()> {
        fs::create_dir_all(&staging)?;
        for file in ATLAS_FILES {
            let copy = staging.join(file);
            fs::copy(write_dir.join(file), &copy)
                .with_context(|| format!("copying {file} from {}", write_dir.display()))?;
            let mut permissions = fs::metadata(&copy)?.permissions();
            permissions.set_readonly(true);
            fs::set_permissions(&copy, permissions)?;
        }
        Ok(())
    })();
    if result.is_ok() && fs::rename(&staging, shared).is_ok() {
        // The run's copy lives on /tmp, often a tmpfs.
        for file in ATLAS_FILES {
            let _ = fs::remove_file(write_dir.join(file));
        }
        return Ok(());
    }
    let _ = fs::remove_dir_all(&staging);
    result
}

/// Whether a mod ships PNG or JPEG files, which go into the sprite atlas.
fn mods_have_images(dir: &Path) -> Result<bool> {
    for entry in fs::read_dir(dir).with_context(|| format!("reading {}", dir.display()))? {
        let path = entry?.path();
        if path.is_dir() {
            if mods_have_images(&path)? {
                return Ok(true);
            }
        } else if path.extension().is_some_and(|ext| {
            ["png", "jpg", "jpeg"]
                .iter()
                .any(|e| ext.eq_ignore_ascii_case(e))
        }) {
            return Ok(true);
        }
    }
    Ok(false)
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
    atlas: Atlas,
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
    let cache = if atlas == Atlas::Off {
        ""
    } else {
        "[graphics]\ncache-sprite-atlas=true\n"
    };
    fs::write(
        &config_ini,
        format!(
            "[path]\nread-data={}\nwrite-data={}\n{cache}",
            client_dir.join("data").display(),
            write_dir.display()
        ),
    )?;
    for file in ATLAS_FILES {
        let link = write_dir.join(file);
        let _ = fs::remove_file(&link);
        if atlas == Atlas::Shared {
            std::os::unix::fs::symlink(shared_atlas(client_dir).join(file), &link)?;
        }
    }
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
    fs::create_dir_all(dir)?;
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
