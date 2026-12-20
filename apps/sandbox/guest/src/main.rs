mod build;
mod channel;
mod process;

use anyhow::{Context, Result, ensure};
use channel::{Channel, LIMIT};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::{collections::BTreeMap, io::Read, path::Path, time::Duration};

/// One assignment. A terminal SDK or HTTP frame commits the answer before reaping.
struct Session {
    channel: Channel,
    retiring: Option<tokio::process::Child>,
}

impl Session {
    async fn finish(self, result: Result<Value>) -> Result<()> {
        let mut channel = self.channel;
        let sent = channel.finish(result).await;
        if let Some(mut child) = self.retiring {
            child.wait().await?;
        }
        sent
    }
}

const MANIFEST: &str = ".linnex-task.json";

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Task {
    Build {
        inputs: Vec<String>,
        steps: Vec<Vec<String>>,
        outputs: Vec<String>,
    },
    Cli {
        argv: Vec<String>,
        input: Input,
        output: Output,
        bootstrap: bool,
        cpu_seconds: u64,
        output_bytes: usize,
    },
    A2a {
        argv: Vec<String>,
        listen_port: std::num::NonZeroU16,
    },
}

#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Input {
    ArgvText,
    StdinJson,
}

#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
enum Output {
    Sdk,
    Json,
    Text,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Invocation {
    args: Map<String, Value>,
    state: Map<String, Value>,
    metadata: Map<String, Value>,
    #[serde(default, skip_serializing)]
    env: BTreeMap<String, String>,
}

impl Invocation {
    async fn receive(channel: &mut Channel) -> Result<Self> {
        let raw = channel.begin("program").await?;
        let data: Self = serde_json::from_slice(&raw)?;
        ensure!(
            data.env
                .keys()
                .all(|k| !k.trim().is_empty() && !k.contains(['=', '\0'])),
            "invalid environment key"
        );
        Ok(data)
    }

    fn text(&self) -> Result<&str> {
        self.args
            .get("text")
            .and_then(Value::as_str)
            .context("args.text must be a string")
    }
}

impl Task {
    fn read(root: &Path) -> Result<Self> {
        let mut data = Vec::new();
        std::fs::File::open(root.join(MANIFEST))?
            .take(LIMIT as u64 + 1)
            .read_to_end(&mut data)?;
        ensure!(data.len() <= LIMIT, "task input limit exceeded");
        Ok(serde_json::from_slice(&data)?)
    }

    async fn run(self, root: &Path, session: &mut Session) -> Result<Value> {
        let channel = &mut session.channel;
        match self {
            Self::Build {
                inputs,
                steps,
                outputs,
            } => {
                ensure!(
                    channel.begin("build").await? == b"{}",
                    "build requires an empty start frame"
                );
                build::run(root, inputs, steps, outputs).await
            }
            Self::Cli {
                argv,
                input,
                output,
                bootstrap,
                cpu_seconds,
                output_bytes,
            } => {
                let mut cmd = process::command(&argv)?;
                let stdin = if bootstrap {
                    ensure!(
                        input == Input::StdinJson && output == Output::Sdk,
                        "invalid SDK bootstrap"
                    );
                    process::InputStream::Bootstrap
                } else {
                    if let Some(name) = argv[0].strip_prefix("./") {
                        build::prefetch(root, name)?;
                    }
                    let data = Invocation::receive(channel).await?;
                    cmd.envs(&data.env);
                    match input {
                        Input::StdinJson if output == Output::Sdk => {
                            ensure!(
                                data.env.is_empty(),
                                "SDK functions do not accept environment overrides"
                            );
                            process::InputStream::Sdk(serde_json::to_vec(&data)?)
                        }
                        Input::StdinJson => process::InputStream::Json(serde_json::to_vec(&data)?),
                        Input::ArgvText => {
                            ensure!(output != Output::Sdk, "invalid SDK input");
                            cmd.arg(data.text()?).env(
                                "PLATFORM_A2A_METADATA",
                                serde_json::to_string(&data.metadata)?,
                            );
                            process::InputStream::Closed
                        }
                    }
                };
                let limit = if output_bytes == 0 {
                    LIMIT
                } else {
                    output_bytes.min(LIMIT)
                };
                let raw =
                    process::run(cmd, Some(session), stdin, cpu_seconds.min(120), limit).await?;
                match output {
                    Output::Text => Ok(serde_json::json!({"text": String::from_utf8_lossy(&raw)})),
                    Output::Sdk => process::object(&raw, "SDK"),
                    Output::Json => process::object(&raw, "guest CLI"),
                }
            }
            Self::A2a { argv, listen_port } => {
                let mut cmd = process::command(&argv)?;
                let data = Invocation::receive(channel).await?;
                cmd.envs(&data.env)
                    .env("GUEST_LISTEN_PORT", listen_port.to_string());
                let payload = serde_json::json!({"text": data.text()?, "metadata": data.metadata});
                process::run(
                    cmd,
                    Some(session),
                    process::InputStream::Server(listen_port.get(), payload),
                    0,
                    LIMIT,
                )
                .await
                .and_then(|raw| process::object(&raw, "a2a listen"))
            }
        }
    }
}

fn main() -> Result<()> {
    ensure!(
        std::env::args_os().skip(1).eq(["--task"]),
        "expected --task"
    );
    let root = std::env::current_dir()?;
    let task = Task::read(&root)?;
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    let result = runtime.block_on(async {
        let mut session = Session {
            channel: Channel::new(),
            retiring: None,
        };
        let result = task.run(&root, &mut session).await;
        session.finish(result).await
    });
    runtime.shutdown_timeout(Duration::from_millis(100));
    result
}
