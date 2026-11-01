//! Minimal Source RCON client for Factorio.
//!
//! Factorio answers each command with exactly one response packet, however
//! large the body (a 300 KB `rcon.print` arrives as one packet). It does not
//! echo the empty "end of response" marker some RCON servers support, so a
//! response is matched to its request by packet id alone.

use std::time::Duration;

use thiserror::Error;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;

const TYPE_AUTH: i32 = 3;
const TYPE_EXEC_COMMAND: i32 = 2;
const TYPE_AUTH_RESPONSE: i32 = 2;
const TYPE_RESPONSE_VALUE: i32 = 0;
/// Factorio's own cap is far larger than any sane response; this only stops a
/// corrupt length prefix from allocating gigabytes.
const MAX_PACKET_LEN: usize = 64 * 1024 * 1024;

#[derive(Debug, Error)]
pub enum RconError {
    #[error("rcon i/o: {0}")]
    Io(#[from] std::io::Error),
    #[error("rcon authentication rejected")]
    AuthRejected,
    #[error("rcon protocol violation: {0}")]
    Protocol(String),
    #[error("rcon timed out after {0:?}")]
    Timeout(Duration),
}

#[derive(Debug, PartialEq, Eq)]
struct Packet {
    id: i32,
    kind: i32,
    body: String,
}

fn encode(id: i32, kind: i32, body: &str) -> Vec<u8> {
    let len = 4 + 4 + body.len() + 2;
    let mut buf = Vec::with_capacity(4 + len);
    buf.extend_from_slice(&i32::try_from(len).unwrap_or(i32::MAX).to_le_bytes());
    buf.extend_from_slice(&id.to_le_bytes());
    buf.extend_from_slice(&kind.to_le_bytes());
    buf.extend_from_slice(body.as_bytes());
    buf.extend_from_slice(&[0, 0]);
    buf
}

async fn read_packet<R: AsyncRead + Unpin>(reader: &mut R) -> Result<Packet, RconError> {
    let len = reader.read_i32_le().await?;
    let len = usize::try_from(len)
        .ok()
        .filter(|len| (10..=MAX_PACKET_LEN).contains(len))
        .ok_or_else(|| RconError::Protocol(format!("bad packet length {len}")))?;
    let mut payload = vec![0u8; len];
    reader.read_exact(&mut payload).await?;
    let id = i32::from_le_bytes(payload[0..4].try_into().expect("4 bytes"));
    let kind = i32::from_le_bytes(payload[4..8].try_into().expect("4 bytes"));
    let body = &payload[8..len - 2];
    let body = String::from_utf8(body.to_vec())
        .map_err(|_| RconError::Protocol("response body is not UTF-8".into()))?;
    Ok(Packet { id, kind, body })
}

pub struct Rcon {
    stream: TcpStream,
    next_id: i32,
    timeout: Duration,
}

impl Rcon {
    pub async fn connect(addr: &str, password: &str, timeout: Duration) -> Result<Self, RconError> {
        let stream = tokio::time::timeout(timeout, TcpStream::connect(addr))
            .await
            .map_err(|_| RconError::Timeout(timeout))??;
        stream.set_nodelay(true)?;
        let mut rcon = Self {
            stream,
            next_id: 1,
            timeout,
        };
        let id = rcon.send(TYPE_AUTH, password).await?;
        let reply = rcon.receive().await?;
        if reply.kind != TYPE_AUTH_RESPONSE {
            return Err(RconError::Protocol(format!(
                "expected auth response, got packet type {}",
                reply.kind
            )));
        }
        if reply.id == -1 {
            return Err(RconError::AuthRejected);
        }
        if reply.id != id {
            return Err(RconError::Protocol(format!(
                "auth response id {} does not match request {id}",
                reply.id
            )));
        }
        Ok(rcon)
    }

    /// Run one console command and return what it printed via `rcon.print`.
    pub async fn exec(&mut self, command: &str) -> Result<String, RconError> {
        let id = self.send(TYPE_EXEC_COMMAND, command).await?;
        loop {
            let reply = self.receive().await?;
            // A reply to an earlier command that timed out arrives late;
            // drop it rather than mistaking it for this command's answer.
            if reply.id < id {
                continue;
            }
            if reply.id != id || reply.kind != TYPE_RESPONSE_VALUE {
                return Err(RconError::Protocol(format!(
                    "response (id {}, type {}) does not match request {id}",
                    reply.id, reply.kind
                )));
            }
            return Ok(reply.body);
        }
    }

    async fn send(&mut self, kind: i32, body: &str) -> Result<i32, RconError> {
        let id = self.next_id;
        self.next_id = self.next_id.checked_add(1).unwrap_or(1);
        self.stream.write_all(&encode(id, kind, body)).await?;
        Ok(id)
    }

    async fn receive(&mut self) -> Result<Packet, RconError> {
        tokio::time::timeout(self.timeout, read_packet(&mut self.stream))
            .await
            .map_err(|_| RconError::Timeout(self.timeout))?
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn reads_a_large_packet_split_across_reads() {
        let body = "x".repeat(300_000);
        let wire = encode(7, TYPE_RESPONSE_VALUE, &body);
        let (mut tx, mut rx) = tokio::io::duplex(4096);
        let writer = tokio::spawn(async move {
            for chunk in wire.chunks(1000) {
                tx.write_all(chunk).await.unwrap();
            }
        });
        let packet = read_packet(&mut rx).await.unwrap();
        writer.await.unwrap();
        assert_eq!(packet.id, 7);
        assert_eq!(packet.body.len(), 300_000);
    }

    #[tokio::test]
    async fn rejects_a_corrupt_length_prefix() {
        let mut wire = encode(1, TYPE_RESPONSE_VALUE, "ok");
        wire[0..4].copy_from_slice(&(-5i32).to_le_bytes());
        let err = read_packet(&mut wire.as_slice()).await.unwrap_err();
        assert!(matches!(err, RconError::Protocol(_)), "{err}");
    }
}
