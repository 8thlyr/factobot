//! Socket client used by the `fac` agent commands.

use std::path::Path;
use std::time::Duration;

use anyhow::{Context, Result, bail};
use serde_json::Value;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;
use tokio::time::timeout;

use crate::protocol::{PROTOCOL_VERSION, Request, Response};

/// How long connect, write and read may take together.
///
/// `--wait` runs for up to `protocol::WAIT_MAX_S` (600 s). A minute past that
/// is the 660 s a playtest harness gives each shell call, so a wait that runs
/// to its limit can still come back as a reply instead of a killed command.
const CALL_DEADLINE: Duration = Duration::from_secs(660);

pub async fn call(socket: &Path, method: &str, params: Value) -> Result<Response> {
    call_with_deadline(socket, method, params, CALL_DEADLINE).await
}

async fn call_with_deadline(
    socket: &Path,
    method: &str,
    params: Value,
    deadline: Duration,
) -> Result<Response> {
    match timeout(deadline, exchange(socket, method, params)).await {
        Ok(response) => response,
        Err(_) => bail!(
            "no reply from the world at {} after {} seconds",
            socket.display(),
            format_seconds(deadline)
        ),
    }
}

/// Connect, write one request and read one response. No deadline of its own:
/// `call_with_deadline` bounds the three steps together.
async fn exchange(socket: &Path, method: &str, params: Value) -> Result<Response> {
    // `fac-agent` has no `daemon` subcommand, so this must not tell the agent
    // to run one. The world is down, or FACTOBOT_SOCKET points at the wrong place.
    let stream = UnixStream::connect(socket).await.with_context(|| {
        format!(
            "no world is answering at {}; check FACTOBOT_SOCKET",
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

/// Whole seconds when the deadline is whole, otherwise the shortest decimal.
fn format_seconds(deadline: Duration) -> String {
    let ms = deadline.as_millis();
    let whole = ms / 1000;
    let frac = ms % 1000;
    if frac == 0 {
        whole.to_string()
    } else {
        let digits = format!("{frac:03}");
        format!("{whole}.{}", digits.trim_end_matches('0'))
    }
}

#[cfg(test)]
mod tests {
    use std::time::{Duration, Instant};

    use serde_json::json;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use tokio::net::UnixListener;

    use super::{call, call_with_deadline};
    use crate::protocol::Response;

    #[test]
    fn deadline_is_wait_plus_a_minute() {
        assert_eq!(super::CALL_DEADLINE, Duration::from_secs(660));
        assert_eq!(super::format_seconds(super::CALL_DEADLINE), "660");
        assert_eq!(super::format_seconds(Duration::from_millis(100)), "0.1");
    }

    #[tokio::test]
    async fn silent_daemon_fails_within_the_deadline() {
        let dir = tempfile::tempdir().unwrap();
        let socket = dir.path().join("fac.sock");
        let listener = UnixListener::bind(&socket).unwrap();
        tokio::spawn(async move {
            // Accept and hold the connection. Dropping it would look like a
            // closed daemon, which fails at once instead of at the deadline.
            let (stream, _) = listener.accept().await.unwrap();
            std::future::pending::<()>().await;
            drop(stream);
        });

        let deadline = Duration::from_millis(100);
        let started = Instant::now();
        let result = tokio::time::timeout(
            Duration::from_secs(5),
            call_with_deadline(&socket, "status", json!({}), deadline),
        )
        .await;
        let elapsed = started.elapsed();
        let err = result
            .expect("call did not return within the test deadline")
            .expect_err("a silent daemon should fail");
        assert!(
            elapsed >= Duration::from_millis(75),
            "returned in {elapsed:?}, before the deadline"
        );

        let message = format!("{err:#}");
        assert!(message.contains(&socket.display().to_string()), "{message}");
        assert!(message.contains("0.1"), "{message}");
        assert!(message.contains("seconds"), "{message}");
    }

    #[tokio::test]
    async fn valid_line_still_succeeds() {
        let dir = tempfile::tempdir().unwrap();
        let socket = dir.path().join("fac.sock");
        let listener = UnixListener::bind(&socket).unwrap();
        tokio::spawn(async move {
            let (stream, _) = listener.accept().await.unwrap();
            let (read, mut write) = stream.into_split();
            let mut incoming = String::new();
            BufReader::new(read).read_line(&mut incoming).await.unwrap();
            let response = Response::ok(1, json!({ "ready": true }));
            let mut line = serde_json::to_vec(&response).unwrap();
            line.push(b'\n');
            write.write_all(&line).await.unwrap();
        });

        let response = tokio::time::timeout(
            Duration::from_secs(5),
            call_with_deadline(&socket, "status", json!({}), Duration::from_secs(2)),
        )
        .await
        .expect("call did not return")
        .expect("a valid reply should succeed");
        assert!(response.ok);
        assert_eq!(response.result, Some(json!({ "ready": true })));
    }

    #[tokio::test]
    async fn missing_socket_does_not_mention_fac_daemon() {
        let dir = tempfile::tempdir().unwrap();
        let socket = dir.path().join("missing.sock");
        let err = call(&socket, "status", json!({}))
            .await
            .expect_err("a missing socket should fail");
        let message = format!("{err:#}");
        assert!(!message.contains("fac daemon"), "{message}");
        assert!(message.contains("no world is answering"), "{message}");
        assert!(message.contains("FACTOBOT_SOCKET"), "{message}");
        assert!(message.contains(&socket.display().to_string()), "{message}");
    }
}
