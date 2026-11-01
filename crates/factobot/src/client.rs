//! Socket client used by the `fac` agent commands.

use std::path::Path;

use anyhow::{Context, Result, bail};
use serde_json::Value;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;

use crate::protocol::{PROTOCOL_VERSION, Request, Response};

pub async fn call(socket: &Path, method: &str, params: Value) -> Result<Response> {
    let stream = UnixStream::connect(socket).await.with_context(|| {
        format!(
            "no factobot daemon at {}; start one with `fac daemon` (or set FACTOBOT_SOCKET)",
            socket.display()
        )
    })?;
    let (read, mut write) = stream.into_split();
    let request = Request {
        v: PROTOCOL_VERSION,
        id: 1,
        method: method.to_owned(),
        params,
    };
    let mut line = serde_json::to_vec(&request)?;
    line.push(b'\n');
    write.write_all(&line).await?;

    let mut reply = String::new();
    if BufReader::new(read).read_line(&mut reply).await? == 0 {
        bail!("daemon closed the connection without replying");
    }
    serde_json::from_str(&reply).context("daemon sent an invalid response")
}
