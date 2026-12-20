use crate::{
    Invocation, Session,
    channel::{Channel, line},
};
use anyhow::{Context, Result, bail, ensure};
use http_body_util::{BodyExt, Full, Limited};
use hyper::{Request, body::Bytes, client::conn::http1};
use hyper_util::rt::TokioIo;
use serde_json::Value;
use std::{
    io,
    os::{fd::AsRawFd, unix::process::ExitStatusExt},
    process::Stdio,
    time::Duration,
};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{TcpStream, unix::pipe},
    process::{ChildStdin, Command},
    time::{sleep, timeout},
};

pub enum InputStream {
    Closed,
    Bootstrap,
    Sdk(Vec<u8>),
    Json(Vec<u8>),
    Server(u16, Value),
}

pub fn command(argv: &[String]) -> Result<Command> {
    ensure!(
        !argv.is_empty() && argv.iter().all(|s| !s.trim().is_empty()),
        "invalid command"
    );
    let mut cmd = Command::new(&argv[0]);
    cmd.args(&argv[1..])
        .process_group(0)
        .kill_on_drop(true)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    Ok(cmd)
}

pub fn object(raw: &[u8], origin: &str) -> Result<Value> {
    let value: Value = serde_json::from_slice(raw)
        .with_context(|| format!("{origin} must return one JSON object"))?;
    ensure!(value.is_object(), "{origin} must return one JSON object");
    Ok(value)
}

async fn bounded(stream: impl AsyncRead + Unpin, limit: usize) -> Result<Vec<u8>> {
    let mut bytes = Vec::new();
    stream
        .take(limit as u64 + 1)
        .read_to_end(&mut bytes)
        .await?;
    ensure!(bytes.len() <= limit, "guest output limit exceeded");
    Ok(bytes)
}

struct Tools {
    requests: BufReader<pipe::Receiver>,
    replies: pipe::Sender,
}

impl Tools {
    fn attach(cmd: &mut Command) -> Result<Self> {
        let (send, requests) = pipe::pipe()?;
        let (replies, receive) = pipe::pipe()?;
        let send = send.into_blocking_fd()?;
        let receive = receive.into_blocking_fd()?;
        ensure!(
            send.as_raw_fd() > 4 && receive.as_raw_fd() > 4,
            "reserved descriptors unavailable"
        );
        cmd.env("LINNEX_CALL_FD", "3").env("LINNEX_REPLY_FD", "4");
        // SAFETY: both pipe ends are owned by the closure until exec. Only async-signal-safe
        // system calls run here. The originals are close-on-exec.
        unsafe {
            cmd.pre_exec(move || {
                if libc::dup2(send.as_raw_fd(), 3) < 0 || libc::dup2(receive.as_raw_fd(), 4) < 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
        Ok(Self {
            requests: BufReader::new(requests),
            replies,
        })
    }

    // SDK completion is ordered with capability calls on the same descriptor.
    // stdout cannot terminate an SDK request or be mistaken for a tool call.
    async fn serve(
        &mut self,
        channel: &mut Channel,
        sdk_limit: Option<usize>,
    ) -> Result<Option<Vec<u8>>> {
        const RESULT: &[u8] = b"result ";
        while let Some(mut request) = line(&mut self.requests, crate::LIMIT + RESULT.len()).await? {
            if request.starts_with(RESULT) {
                let limit = sdk_limit.context("unexpected SDK result")?;
                request.drain(..RESULT.len());
                ensure!(request.len() <= limit, "guest output limit exceeded");
                return Ok(Some(request));
            }
            ensure!(
                request.len() <= crate::LIMIT,
                "capability request too large"
            );
            let reply = channel.call(&request).await?;
            self.replies.write_all(&reply).await?;
        }
        Ok(None)
    }
}

#[cfg(target_os = "linux")]
fn limit_sdk_cpu(pid: i32, seconds: u64) -> Result<()> {
    if seconds == 0 {
        return Ok(());
    }
    let mut spent = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    let mut clock = 0;
    // SAFETY: the pointers refer to initialized local objects. pid is our live child.
    unsafe {
        let rc = libc::clock_getcpuclockid(pid, &mut clock);
        if rc != 0 {
            return Err(io::Error::from_raw_os_error(rc).into());
        }
        if libc::clock_gettime(clock, &mut spent) != 0 {
            return Err(io::Error::last_os_error().into());
        }
        let limit = spent.tv_sec as u64 + seconds;
        let bounds = libc::rlimit {
            rlim_cur: limit,
            rlim_max: limit + 1,
        };
        if libc::prlimit(pid, libc::RLIMIT_CPU, &bounds, std::ptr::null_mut()) != 0 {
            return Err(io::Error::last_os_error().into());
        }
    }
    Ok(())
}

async fn feed(mut stdin: ChildStdin, mut payload: Vec<u8>) -> Result<()> {
    payload.push(b'\n');
    stdin.write_all(&payload).await?;
    Ok(())
}

async fn invoke(port: u16, body: Value, limit: usize) -> Result<Vec<u8>> {
    let stream = timeout(Duration::from_secs(30), async {
        loop {
            match TcpStream::connect((std::net::Ipv4Addr::LOCALHOST, port)).await {
                Ok(stream) => break Ok::<_, io::Error>(stream),
                Err(error) if error.kind() == io::ErrorKind::ConnectionRefused => {
                    sleep(Duration::from_millis(15)).await
                }
                Err(error) => break Err(error),
            }
        }
    })
    .await
    .context("a2a startup: context deadline exceeded")??;
    let (mut sender, conn) = http1::handshake(TokioIo::new(stream)).await?;
    let request = Request::post("/invoke")
        .header("host", format!("127.0.0.1:{port}"))
        .header("content-type", "application/json")
        .header("connection", "close")
        .body(Full::new(Bytes::from(serde_json::to_vec(&body)?)))?;
    let connection = tokio::spawn(conn);
    let response = sender.send_request(request).await?;
    ensure!(
        response.status() == 200,
        "a2a listen HTTP {}",
        response.status().as_u16()
    );
    let raw = Limited::new(response.into_body(), limit)
        .collect()
        .await
        .map_err(|e| anyhow::anyhow!("invalid or oversized A2A response: {e}"))?;
    connection.abort();
    Ok(raw.to_bytes().to_vec())
}

pub async fn run(
    mut cmd: Command,
    mut assignment: Option<&mut Session>,
    input: InputStream,
    cpu: u64,
    limit: usize,
) -> Result<Vec<u8>> {
    let channel = assignment.as_mut().map(|s| &mut s.channel);
    let mut tools = channel
        .as_ref()
        .map(|_| Tools::attach(&mut cmd))
        .transpose()?;
    let sdk = matches!(input, InputStream::Bootstrap | InputStream::Sdk(_));
    if sdk || matches!(input, InputStream::Json(_)) {
        cmd.stdin(Stdio::piped());
    }
    if cpu != 0 && !matches!(input, InputStream::Bootstrap) {
        // SAFETY: setrlimit is the only child operation and reads a stack-local value.
        unsafe {
            cmd.pre_exec(move || {
                let bounds = libc::rlimit {
                    rlim_cur: cpu,
                    rlim_max: cpu + 1,
                };
                if libc::setrlimit(libc::RLIMIT_CPU, &bounds) != 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
    }
    let mut child = cmd.spawn().context("guest cli failed to start")?;
    drop(cmd);
    let pid = child.id().context("missing process")? as i32;
    let stdin = child.stdin.take();
    let stdout = child.stdout.take().context("missing stdout")?;
    let stderr = child.stderr.take().context("missing stderr")?;
    let server = matches!(input, InputStream::Server(..));
    let session = async {
        let Some(channel) = channel else {
            return Ok(None);
        };
        let tools = tools.as_mut().context("missing capability channel")?;
        match input {
            InputStream::Bootstrap => {
                ensure!(
                    line(&mut tools.requests, 5).await?.as_deref() == Some(b"ready"),
                    "missing SDK readiness"
                );
                let data = Invocation::receive(channel).await?;
                ensure!(
                    data.env.is_empty(),
                    "SDK functions do not accept environment overrides"
                );
                #[cfg(target_os = "linux")]
                limit_sdk_cpu(pid, cpu)?;
                #[cfg(not(target_os = "linux"))]
                ensure!(cpu == 0, "SDK CPU accounting requires Linux");
                feed(
                    stdin.context("missing SDK stdin")?,
                    serde_json::to_vec(&data)?,
                )
                .await?;
            }
            InputStream::Sdk(payload) | InputStream::Json(payload) => {
                feed(stdin.context("missing stdin")?, payload).await?
            }
            InputStream::Server(port, body) => {
                let response = invoke(port, body, limit);
                tokio::pin!(response);
                tokio::select! {
                    result = &mut response => return result.map(Some),
                    done = tools.serve(channel, None) => {
                        done?;
                        return response.await.map(Some)
                    }
                }
            }
            InputStream::Closed => {}
        }
        tools.serve(channel, sdk.then_some(limit)).await
    };
    let work = async {
        let execution = async {
            let status = child.wait().await?;
            Ok::<_, anyhow::Error>(status)
        };
        let collect = async {
            let (status, out, err) =
                tokio::try_join!(execution, bounded(stdout, limit), bounded(stderr, limit))?;
            if !status.success() {
                ensure!(
                    status.signal() != Some(libc::SIGXCPU),
                    "CPU time limit exceeded"
                );
                let detail = String::from_utf8_lossy(if err.is_empty() { &out } else { &err });
                bail!(
                    "guest cli exited {}: {}",
                    status.code().unwrap_or(-1),
                    detail.trim()
                );
            }
            ensure!(!server, "a2a process exited before readiness");
            Ok::<_, anyhow::Error>(out)
        };
        tokio::pin!(session, collect);
        tokio::select! {
            biased;
            result = &mut session => match result? {
                Some(body) => Ok(body),
                None => {
                    let stdout = collect.await?;
                    ensure!(!sdk, "missing SDK result");
                    Ok(stdout)
                }
            },
            result = &mut collect => {
                let stdout = result?;
                let reply = timeout(Duration::from_secs(1),session).await.context("unfinished capability channel")??;
                if sdk { reply.context("missing SDK result") } else { Ok(stdout) }
            }
        }
    };
    let result = timeout(Duration::from_secs(120), work).await;
    // SAFETY: the guest creates a dedicated process group for every command.
    unsafe {
        libc::kill(-pid, libc::SIGKILL);
    }
    if (sdk || server) && matches!(result, Ok(Ok(_))) {
        assignment.context("missing guest session")?.retiring = Some(child);
    } else {
        child.wait().await?;
    }
    result.map_err(|_| anyhow::anyhow!("context deadline exceeded"))?
}
