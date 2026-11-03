"""Run an agent harness in a bubblewrap sandbox that shows it `fac` and nothing of the harness.

The sandbox is the same for every harness, so no harness's own permission
rules have to hold it. Inside it the agent finds:

- `/opt/factobot/bin/fac`: a wrapper that refuses the harness-only
  subcommands, in front of the real binary at `/opt/factobot/libexec/fac`;
- `/run/factobot/fac.sock`: the world's agent socket, alone in its directory
  (`FACTOBOT_SOCKET` points at it);
- `/opt/agent/bin/`: the harness binary;
- `/home/agent`: a throwaway home holding only what the harness needs to
  authenticate, with the empty working directory `/home/agent/work`;
- `/usr` and `/etc` read-only, a private `/tmp`, `/dev` and `/proc`, and the
  host's network, so the harness can reach its model API.

Everything else is absent: the repository and its worktrees, the run
directory with the config, call log and dev socket, `/run/user`, the rest of
`$HOME`, and the host's processes (`--unshare-pid` gives the sandbox its own
`/proc`, so the server's command line is not visible).
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

BWRAP = "/usr/bin/bwrap"
HOME = "/home/agent"
WORKDIR = f"{HOME}/work"
SOCKET_DIR = "/run/factobot"
FAC_BIN = "/opt/factobot/bin"
FAC_REAL = "/opt/factobot/libexec/fac"
AGENT_BIN = "/opt/agent/bin"

# Harness-only parts of `fac` that an agent must not reach. Without the dev
# socket and the game binary they could not work in the sandbox anyway; the
# wrapper says so plainly instead of letting them fail obscurely.
WRAPPER = """\
#!/bin/sh
for arg in "$@"; do
  case "$arg" in
    dev|daemon|watch|--dev-socket|--dev-socket=*)
      echo '{{"ok":false,"error":{{"code":"forbidden","message":"not available to agents"}}}}'
      exit 1
      ;;
  esac
done
exec {fac} "$@"
"""


def write_wrapper(directory: Path) -> Path:
    """Write the agent's `fac` into `directory`, which the sandbox mounts at FAC_BIN."""
    directory.mkdir(parents=True, exist_ok=True)
    wrapper = directory / "fac"
    wrapper.write_text(WRAPPER.format(fac=shlex.quote(FAC_REAL)))
    wrapper.chmod(0o755)
    return wrapper


def resolve_binary(name: str) -> Path:
    """The real file behind `name` on PATH, through symlinks and mise's shims."""
    found = shutil.which(name)
    if found is None:
        raise FileNotFoundError(f"{name} is not on PATH")
    path = Path(found).resolve()
    if path.name == "mise":
        # A mise command wrapper is a symlink to mise itself; ask mise for the tool.
        path = Path(
            subprocess.run(
                ["mise", "which", name], check=True, capture_output=True, text=True
            ).stdout.strip()
        ).resolve()
    return path


def bwrap_command(
    command: list[str],
    *,
    home: Path,
    socket_dir: Path,
    fac: Path,
    wrapper_dir: Path,
    binaries: dict[str, Path],
    expose: Sequence[Path] = (),
) -> list[str]:
    """The bwrap invocation that runs `command` in the sandbox.

    `home` is mounted read-write at HOME, `socket_dir` (holding the agent
    socket only) read-only at SOCKET_DIR, `wrapper_dir` at FAC_BIN, the real
    `fac` at FAC_REAL, and each of `binaries` at AGENT_BIN/<name>. `expose`
    adds host paths read-only at the same path, for a custom harness that needs
    more than one file.
    """
    args = [
        BWRAP,
        "--unshare-all",
        "--share-net",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
    ]
    # Arch and most current distributions link these into /usr; mirror the host.
    for top in ("/bin", "/sbin", "/lib", "/lib64"):
        path = Path(top)
        if path.is_symlink():
            args += ["--symlink", os.readlink(path), top]
        elif path.is_dir():
            args += ["--ro-bind", top, top]
    args += [
        "--ro-bind",
        "/etc",
        "/etc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/var/tmp",
        "--tmpfs",
        "/run",
        # systemd-resolved's stub resolv.conf lives here; /etc/resolv.conf links to it.
        "--ro-bind-try",
        "/run/systemd/resolve",
        "/run/systemd/resolve",
        "--ro-bind",
        os.fspath(socket_dir),
        SOCKET_DIR,
        "--ro-bind",
        os.fspath(wrapper_dir),
        FAC_BIN,
        "--ro-bind",
        os.fspath(fac),
        FAC_REAL,
    ]
    for name, path in binaries.items():
        args += ["--ro-bind", os.fspath(path), f"{AGENT_BIN}/{name}"]
    for path in expose:
        args += ["--ro-bind", os.fspath(path), os.fspath(path)]
    args += ["--bind", os.fspath(home), HOME, "--chdir", WORKDIR, "--", *command]
    return args


def base_env() -> dict[str, str]:
    """The environment every harness starts from inside the sandbox."""
    return {
        "PATH": f"{FAC_BIN}:{AGENT_BIN}:/usr/local/bin:/usr/bin:/bin",
        "HOME": HOME,
        "USER": "agent",
        "SHELL": "/bin/bash",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "TERM": "dumb",
        "TMPDIR": "/tmp",
        "FACTOBOT_SOCKET": f"{SOCKET_DIR}/fac.sock",
    }
