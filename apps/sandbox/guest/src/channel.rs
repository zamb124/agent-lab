use anyhow::{Context, Result, ensure};
use serde::Serialize;
use serde_json::Value;
use tokio::io::{self, AsyncBufRead, AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};

pub const LIMIT: usize = 1 << 20;

pub async fn line(
    reader: &mut (impl AsyncBufRead + Unpin),
    limit: usize,
) -> Result<Option<Vec<u8>>> {
    let mut buf = Vec::new();
    let n = reader
        .take(limit as u64 + 1)
        .read_until(b'\n', &mut buf)
        .await?;
    if n == 0 {
        return Ok(None);
    }
    ensure!(
        buf.pop() == Some(b'\n') && !buf.contains(&b'\r'),
        "invalid or oversized frame"
    );
    Ok(Some(buf))
}

/// Only the outer channel can emit terminal frames. User stdout is data.
pub struct Channel {
    reader: BufReader<io::Stdin>,
    writer: io::Stdout,
    attempt: Option<String>,
    sequence: u32,
}

impl Channel {
    pub fn new() -> Self {
        Self {
            reader: BufReader::new(io::stdin()),
            writer: io::stdout(),
            attempt: None,
            sequence: 0,
        }
    }

    async fn write(&mut self, mut frame: Vec<u8>) -> Result<()> {
        frame.push(b'\n');
        self.writer.write_all(&frame).await?;
        self.writer.flush().await?;
        Ok(())
    }

    pub async fn begin(&mut self, stage: &str) -> Result<Vec<u8>> {
        self.write(serde_json::to_vec(&serde_json::json!({"ready": stage}))?)
            .await?;
        self.receive("invoke").await
    }

    async fn receive(&mut self, kind: &str) -> Result<Vec<u8>> {
        let frame = line(&mut self.reader, LIMIT + 128)
            .await?
            .context("missing task frame")?;
        let (header, data) = std::str::from_utf8(&frame)?
            .split_once(' ')
            .context("invalid task frame")?;
        ensure!(data.len() <= LIMIT, "task input limit exceeded");
        let (id, rest) = header.split_once(':').context("invalid task header")?;
        ensure!(
            id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()),
            "invalid attempt identifier"
        );
        let attempt = self.attempt.get_or_insert_with(|| id.to_owned());
        ensure!(
            attempt == id && rest == format!("{}:{kind}", self.sequence),
            "unexpected task frame"
        );
        Ok(data.as_bytes().to_vec())
    }

    async fn send(&mut self, kind: &str, data: &impl Serialize) -> Result<()> {
        let attempt = self.attempt.as_ref().context("missing assignment")?;
        self.sequence = self.sequence.checked_add(1).context("too many frames")?;
        let mut frame = format!("{attempt}:{}:{kind} ", self.sequence).into_bytes();
        serde_json::to_writer(&mut frame, data)?;
        self.write(frame).await
    }

    pub async fn call(&mut self, data: &[u8]) -> Result<Vec<u8>> {
        let call: Value = serde_json::from_slice(data).context("invalid capability request")?;
        ensure!(call.is_object(), "invalid capability request");
        self.send("call", &call).await?;
        let mut reply = self.receive("reply").await?;
        serde_json::from_slice::<serde::de::IgnoredAny>(&reply)?;
        reply.push(b'\n');
        Ok(reply)
    }

    pub async fn finish(&mut self, result: Result<Value>) -> Result<()> {
        match result {
            Ok(value) => self.send("result", &value).await,
            Err(error) if self.attempt.is_some() => {
                let mut detail = format!("{error:#}");
                detail.truncate(detail.floor_char_boundary(4096));
                self.send("error", &detail).await
            }
            Err(error) => Err(error),
        }
    }
}
