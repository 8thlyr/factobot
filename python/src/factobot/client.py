from __future__ import annotations

import base64
import itertools
import json
import os
import socket
import tempfile
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = 3


class FactobotError(Exception):
    """The daemon answered with `ok: false`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def default_socket() -> Path:
    """Same resolution as `fac --socket`: FACTOBOT_SOCKET, then the runtime dir."""
    if explicit := os.environ.get("FACTOBOT_SOCKET"):
        return Path(explicit)
    if runtime := os.environ.get("XDG_RUNTIME_DIR"):
        base = Path(runtime)
    else:
        base = Path(tempfile.gettempdir()) / f"factobot-{os.environ.get('USER', 'user')}"
    return base / "factobot" / "fac.sock"


class Client:
    """One connection to a factobot daemon. Calls are sequential."""

    def __init__(self, socket_path: str | os.PathLike[str] | None = None, timeout: float = 30.0):
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(timeout)
        self._sock.connect(os.fspath(socket_path or default_socket()))
        self._reader = self._sock.makefile("r", encoding="utf-8")
        self._ids = itertools.count(1)
        # The `hud` of the latest answer that had one (docs/protocol.md).
        self.hud: dict[str, Any] | None = None

    def call(self, method: str, params: Any = None) -> Any:
        request_id = next(self._ids)
        request = {"v": PROTOCOL_VERSION, "id": request_id, "method": method, "params": params}
        self._sock.sendall(json.dumps(request).encode() + b"\n")
        line = self._reader.readline()
        if not line:
            raise ConnectionError("daemon closed the connection")
        response = json.loads(line)
        if response.get("id") != request_id:
            raise ConnectionError(f"response id {response.get('id')} != request {request_id}")
        if "hud" in response:
            self.hud = response["hud"]
        if not response["ok"]:
            error = response["error"]
            raise FactobotError(error["code"], error["message"])
        return response["result"]

    def status(self) -> dict[str, Any]:
        return self.call("status")

    def screenshot(
        self, path: str | os.PathLike[str], *, zoom: float | None = None, grid: bool = True
    ) -> dict[str, Any]:
        """What the agent's screen shows (`screen`), written to `path` as a PNG.

        Returns the result with the file's absolute `path` in place of the
        image data, as `fac screenshot` prints it. `grid` lays map coordinates
        over the picture. Needs a world started with a camera.
        """
        result = self.call("screen", {"zoom": zoom, "grid": grid})
        file = Path(path).absolute()
        file.write_bytes(base64.b64decode(result.pop("png_base64")))
        result["path"] = os.fspath(file)
        return result

    def close(self) -> None:
        self._reader.close()
        self._sock.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
