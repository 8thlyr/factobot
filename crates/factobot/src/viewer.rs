//! Graphical Factorio clients that join a game server as spectators.
//!
//! - The **camera** renders under its own Xvfb display (Mesa llvmpipe, no
//!   GPU) and takes screenshots for `fac dev screenshot` and the agent's
//!   `fac screenshot`.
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
//! several minutes on a loaded machine, so clients share a sprite atlas
//! cache per client build and renderer (`atlas-cache/` beside its `bin/`):
//! with it a client starts in about 5 s.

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
    /// Where this client publishes the atlas cache it builds.
    shared_atlas: PathBuf,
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
        let shared = shared_atlas(client_dir, kind);
        let (client, write_dir, atlas) = spawn_client(
            client_dir,
            kind,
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
            shared_atlas: shared,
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
        let (write_dir, shared) = (self.write_dir.clone(), self.shared_atlas.clone());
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
    let shared = shared_atlas(client_dir, Kind::Viewer);
    let (mut client, write_dir, atlas) = spawn_client(
        client_dir,
        Kind::Viewer,
        &dir,
        &mods,
        name,
        server,
        None,
        |_| {},
    )
    .await?;
    let status = client.wait().await?;
    // The window closed. A client that got as far as joining wrote its whole
    // atlas; share it with the next one.
    let log = fs::read(dir.join("client.log")).unwrap_or_default();
    if atlas == Atlas::Build
        && String::from_utf8_lossy(&log).contains("Factorio initialised")
        && let Err(err) =
            tokio::task::spawn_blocking(move || publish_atlas(&write_dir, &shared)).await?
    {
        eprintln!("fac watch: sprite atlas not shared: {err:#}");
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

/// Where clients of `kind` publish the atlas cache they build. Factorio
/// builds a different atlas for each renderer (on jcnuc, llvmpipe picks the
/// very-high preset with 16384-pixel bitmaps and the Intel GPU a lower one
/// with 8192) and rejects one built by another. The camera always renders
/// on llvmpipe under Xvfb, and windowed clients usually on the desktop's
/// GPU, so each kind keeps its own cache rather than overwriting the other's.
fn shared_atlas(client_dir: &Path, kind: Kind) -> PathBuf {
    client_dir.join("atlas-cache").join(match kind {
        Kind::Camera => "xvfb",
        Kind::Viewer => "window",
    })
}

/// A sibling of the shared cache directory `shared`, named
/// `<its name>.<suffix>-<pid>`.
fn beside(shared: &Path, suffix: &str) -> PathBuf {
    let name = shared.file_name().unwrap_or_default().to_string_lossy();
    shared.with_file_name(format!("{name}.{suffix}-{}", std::process::id()))
}

/// Start a client from `client_command` plus `setup`. It tries its own
/// kind's shared atlas cache first, then the other kind's (a window under
/// `xvfb-run` renders like the camera), waiting each time until the client
/// has read it. A cache made for another renderer is rejected, and the
/// client then stalls trying to rewrite the read-only files, so it is
/// killed and the next cache tried. With none left, the client builds its
/// own. A rejected cache stays: the renderer it was built on may still use
/// it, and a client that builds a new one replaces it when it publishes.
#[allow(clippy::too_many_arguments)]
async fn spawn_client(
    client_dir: &Path,
    kind: Kind,
    dir: &Path,
    mods_dir: &Path,
    name: &str,
    server: &str,
    nice: Option<u8>,
    setup: impl Fn(&mut Command),
) -> Result<(Child, PathBuf, Atlas)> {
    let spawn = |atlas: Atlas, shared: &Path| -> Result<(Child, PathBuf)> {
        let (mut command, write_dir) =
            client_command(client_dir, shared, dir, mods_dir, name, server, nice, atlas)?;
        setup(&mut command);
        let client = command.spawn().context("starting graphical Factorio")?;
        Ok((client, write_dir))
    };
    let own = shared_atlas(client_dir, kind);
    if mods_have_images(mods_dir)? {
        let (client, write_dir) = spawn(Atlas::Off, &own)?;
        return Ok((client, write_dir, Atlas::Off));
    }
    let other = match kind {
        Kind::Camera => Kind::Viewer,
        Kind::Viewer => Kind::Camera,
    };
    for shared in [own.clone(), shared_atlas(client_dir, other)] {
        if !ATLAS_FILES.iter().all(|f| shared.join(f).is_file()) {
            continue;
        }
        let (mut client, write_dir) = spawn(Atlas::Shared, &shared)?;
        if read_shared_atlas(&dir.join("client.log"), &mut client).await {
            return Ok((client, write_dir, Atlas::Shared));
        }
        let _ = client.kill().await;
    }
    let (client, write_dir) = spawn(Atlas::Build, &own)?;
    Ok((client, write_dir, Atlas::Build))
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

/// Copy the atlas cache a client built into the shared directory `shared`,
/// its own kind's, replacing any cache there: the client built its own
/// because it found none it could use. Two clients that built one at once
/// both publish; either result serves.
fn publish_atlas(write_dir: &Path, shared: &Path) -> Result<()> {
    let staging = beside(shared, "new");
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
    if result.is_ok() {
        let stale = beside(shared, "stale");
        let replaced = fs::rename(shared, &stale).is_ok();
        let published = fs::rename(&staging, shared).is_ok();
        if replaced {
            let _ = fs::remove_dir_all(&stale);
        }
        if published {
            // The run's copy lives on /tmp, often a tmpfs.
            for file in ATLAS_FILES {
                let _ = fs::remove_file(write_dir.join(file));
            }
            return Ok(());
        }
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
/// given. A client on the shared atlas cache reads it from `shared`.
/// Returns the command and the write-data directory.
#[allow(clippy::too_many_arguments)]
fn client_command(
    client_dir: &Path,
    shared: &Path,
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
    let mut graphics = String::from("[graphics]\n");
    if atlas != Atlas::Off {
        graphics.push_str("cache-sprite-atlas=true\n");
    }
    if name == Kind::Camera.player_name() {
        // Warning icons (no power, unplugged, no fuel, ...) blink on and off
        // every half second of the client's own clock, so half of all
        // screenshots missed them (probed on 2.1.24).
        graphics.push_str("enable-warning-icons-blinking=false\n");
    }
    fs::write(
        &config_ini,
        format!(
            "[path]\nread-data={}\nwrite-data={}\n{graphics}",
            client_dir.join("data").display(),
            write_dir.display()
        ),
    )?;
    for file in ATLAS_FILES {
        let link = write_dir.join(file);
        let _ = fs::remove_file(&link);
        if atlas == Atlas::Shared {
            // A relative target would resolve against write-data, not the
            // working directory a relative `--client-dir` is relative to.
            std::os::unix::fs::symlink(std::path::absolute(shared.join(file))?, &link)?;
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
