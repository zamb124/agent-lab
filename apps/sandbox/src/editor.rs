use crate::{
    gateway::field,
    server::{App, Reply},
    store::valid_path,
};
use anyhow::{Context, Result, bail, ensure};
use axum::{
    Json, Router,
    extract::{
        Path, State,
        ws::{Message, WebSocket, WebSocketUpgrade},
    },
    http::StatusCode,
    response::Response,
    routing::{get, post},
};
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    path::PathBuf,
    process::Stdio,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tempfile::TempDir;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    process::{ChildStdout, Command},
    time::timeout,
};

const TTL: Duration = Duration::from_secs(600);
const LIMIT: usize = 8 << 20;
struct Session {
    root: TempDir,
    root_uri: String,
    document_uri: String,
    language: String,
    created: Instant,
    trace: String,
}
impl Session {
    fn log(&self, event: &str, started: Instant) {
        eprintln!(
            "sandbox.lsp.{event} language={} lsp_trace={} elapsed_ms={}",
            self.language,
            self.trace,
            started.elapsed().as_millis()
        );
    }
}
pub struct Sessions {
    cache: PathBuf,
    pending: Arc<Mutex<HashMap<String, Session>>>,
}
impl Sessions {
    pub fn new() -> Result<Self> {
        let cache = PathBuf::from(std::env::var("SANDBOX_EXEC__LSP_CACHE")?).canonicalize()?;
        let pending = Arc::new(Mutex::new(HashMap::<String, Session>::new()));
        let weak = Arc::downgrade(&pending);
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_secs(30)).await;
                let Some(map) = weak.upgrade() else { return };
                // Dropping a TempDir recursively removes its files. Never hold the
                // registry lock or block new connections during this cleanup.
                let expired = map
                    .lock()
                    .unwrap()
                    .extract_if(|_, session| session.created.elapsed() >= TTL)
                    .collect::<Vec<_>>();
                if !expired.is_empty() {
                    let _ = tokio::task::spawn_blocking(move || {
                        for (_, session) in expired {
                            session.log("attach_timeout", session.created);
                        }
                    })
                    .await;
                }
            }
        });
        Ok(Self { cache, pending })
    }
    fn take(&self, language: &str, id: &str) -> Option<Session> {
        let mut map = self.pending.lock().unwrap();
        if map
            .get(id)
            .is_some_and(|s| s.language == language && s.created.elapsed() < TTL)
        {
            map.remove(id)
        } else {
            None
        }
    }
}
pub fn routes() -> Router<App> {
    Router::new()
        .route("/lsp/session", post(create))
        .route("/lsp/{language}/session/{id}", get(exists).delete(remove))
        .route("/lsp/{language}/ws/{id}", get(attach))
        .route("/analyze", post(crate::analysis::analyze))
}
fn command(cache: &std::path::Path, language: &str, root: &std::path::Path) -> Result<Command> {
    let (binary, arg) = match language {
        "python" => (
            "sandbox-python-lsp-venv/bin/basedpyright-langserver",
            "--stdio",
        ),
        "javascript" | "typescript" => (
            "sandbox-node-lsp-modules/node_modules/.bin/typescript-language-server",
            "--stdio",
        ),
        "go" => ("sandbox-go-lsp/bin/gopls", "serve"),
        "csharp" => ("sandbox-csharp-lsp/csharp-ls", ""),
        _ => bail!("unsupported language"),
    };
    let binary = cache.join(binary);
    ensure!(binary.is_file(), "language server unavailable");
    let mut cmd = Command::new(binary);
    if !arg.is_empty() {
        cmd.arg(arg);
    }
    cmd.current_dir(root)
        .env_clear()
        .env("HOME", root)
        .env("PATH", std::env::var_os("PATH").context("missing PATH")?)
        .env("GOPROXY", "off")
        .env("GOTOOLCHAIN", "local")
        .env("DOTNET_CLI_TELEMETRY_OPTOUT", "1")
        .env("DOTNET_NOLOGO", "true")
        .env("LANG", "en_US.UTF-8")
        .kill_on_drop(true)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Some(dotnet) = std::env::var_os("DOTNET_ROOT") {
        cmd.env("DOTNET_ROOT", dotnet);
    }
    Ok(cmd)
}
async fn create(State(app): State<App>, Json(input): Json<Value>) -> Reply {
    Ok(open_session(app, input).await?)
}
async fn open_session(app: App, input: Value) -> Result<Json<Value>> {
    let started = Instant::now();
    let workspace = app.engine.signed_request("sandbox.lsp", &input)?;
    let language = field(&workspace, "language")?;
    let document = field(&workspace, "document_path")?;
    let id = uuid::Uuid::new_v4().to_string();
    let root = tempfile::tempdir()?;
    let cache = &app.sessions.cache;
    let _ = command(cache, language, root.path())?;
    let files = workspace["files"].as_array().context("invalid workspace")?;
    ensure!(
        valid_path(document) && files.len() <= 1024,
        "invalid workspace"
    );
    for file in files {
        let path = field(file, "path")?;
        ensure!(valid_path(path), "invalid workspace path");
        let path = root.path().join(path);
        tokio::fs::create_dir_all(path.parent().context("invalid file")?).await?;
        let mut body = file["content"]
            .as_str()
            .context("invalid source")?
            .to_owned();
        if path == root.path().join(document) {
            body = crate::documents::annotate(language, &body);
        }
        if path == root.path().join("pyrightconfig.json") {
            let mut config: Value = serde_json::from_str(&body)?;
            config["venvPath"] = json!(cache);
            config["venv"] = json!("sandbox-python-lsp-venv");
            config["extraPaths"] = json!([cache.join("sandbox-python-site")]);
            body = config.to_string();
        }
        let mut f = tokio::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)
            .await?;
        f.write_all(body.as_bytes()).await?;
    }
    if matches!(language, "javascript" | "typescript") {
        tokio::fs::symlink(
            cache.join("sandbox-node-modules/node_modules"),
            root.path().join("node_modules"),
        )
        .await?;
    }
    ensure!(root.path().join(document).is_file(), "missing source");
    let uri = reqwest::Url::from_directory_path(root.path().canonicalize()?)
        .map_err(|_| anyhow::anyhow!("invalid root"))?;
    let response = json!({"session_id":id,"language":language,"language_id":workspace["language_id"],"root_uri":uri.as_str().trim_end_matches('/'),
        "document_uri":uri.join(document)?.as_str(),"ws_path":format!("/sandbox/api/v1/lsp/{language}/ws/{id}")});
    let session = Session {
        root,
        root_uri: uri.as_str().trim_end_matches('/').to_owned(),
        document_uri: uri.join(document)?.to_string(),
        language: language.to_owned(),
        created: Instant::now(),
        trace: sandbox_protocol::hash(id.as_bytes()),
    };
    let mut map = app.sessions.pending.lock().unwrap();
    ensure!(map.len() < 128, "too many pending sessions");
    session.log("workspace_ready", started);
    map.insert(id, session);
    Ok(Json(response))
}
type Key = Path<(String, String)>;
async fn exists(State(app): State<App>, Path((language, id)): Key) -> StatusCode {
    if app
        .sessions
        .pending
        .lock()
        .unwrap()
        .get(&id)
        .is_some_and(|s| s.language == language && s.created.elapsed() < TTL)
    {
        StatusCode::NO_CONTENT
    } else {
        StatusCode::NOT_FOUND
    }
}
async fn remove(State(app): State<App>, Path((language, id)): Key) -> StatusCode {
    app.sessions.take(&language, &id);
    StatusCode::NO_CONTENT
}
async fn attach(
    State(app): State<App>,
    Path((language, id)): Key,
    ws: WebSocketUpgrade,
) -> Result<Response, StatusCode> {
    let session = app
        .sessions
        .take(&language, &id)
        .ok_or(StatusCode::NOT_FOUND)?;
    Ok(ws
        .max_message_size(LIMIT)
        .on_upgrade(move |socket| async move {
            let started = Instant::now();
            let outcome = match timeout(
                Duration::from_secs(3600),
                bridge(socket, &session, &app.sessions.cache),
            )
            .await
            {
                Ok(Ok(())) => "closed",
                Ok(Err(_)) => "bridge_error",
                Err(_) => "timeout",
            };
            session.log(outcome, started);
        }))
}
async fn read_frame(reader: &mut BufReader<ChildStdout>) -> Result<String> {
    let mut length = None;
    for _ in 0..16 {
        let mut header = String::new();
        ensure!(
            reader.read_line(&mut header).await? > 0 && header.len() <= 8192,
            "invalid language server header"
        );
        if header.trim().is_empty() {
            let size = length.context("missing length")?;
            ensure!((1..=LIMIT).contains(&size), "invalid frame size");
            let mut data = vec![0; size];
            reader.read_exact(&mut data).await?;
            return Ok(String::from_utf8(data)?);
        }
        if let Some((key, value)) = header.split_once(':')
            && key.eq_ignore_ascii_case("Content-Length")
        {
            length = Some(value.trim().parse::<usize>()?);
        }
    }
    bail!("too many headers")
}
async fn bridge(mut socket: WebSocket, session: &Session, cache: &std::path::Path) -> Result<()> {
    let started = Instant::now();
    let mut opened = false;
    let mut document = crate::documents::Document {
        language: &session.language,
        root: &session.root_uri,
        uri: &session.document_uri,
        snapshot: None,
    };
    // Go ignores go.mod at the root of TMPDIR. Keep scratch files private to this session.
    let scratch = tempfile::tempdir_in(session.root.path())?;
    let mut child = command(cache, &session.language, session.root.path())?
        .env("TMPDIR", scratch.path())
        .spawn()?;
    session.log("spawned", started);
    let mut stdin = child.stdin.take().context("missing stdin")?;
    let mut reader = BufReader::new(child.stdout.take().context("missing stdout")?);
    loop {
        let output = read_frame(&mut reader);
        tokio::pin!(output);
        loop {
            tokio::select! {
                text=&mut output=>{
                    let mut frame:Value=serde_json::from_str(&text?)?;
                    if frame.pointer("/result/capabilities").is_some() {
                        session.log("initialized", started);
                    }
                    if document.server(&mut frame){socket.send(Message::Text(frame.to_string().into())).await?;}
                    break
                },
                input=socket.recv()=>match input.transpose()?{
                    Some(Message::Text(text))=>{
                        let mut payload:Value=serde_json::from_str(&text)?;
                        ensure!(payload["jsonrpc"]=="2.0","invalid JSON-RPC");
                        document.client(&mut payload)?;
                        let text=payload.to_string();
                        stdin.write_all(format!("Content-Length: {}\r\n\r\n",text.len()).as_bytes()).await?;
                        stdin.write_all(text.as_bytes()).await?;
                        stdin.flush().await?;
                        if !opened && payload["method"] == "textDocument/didOpen" {
                            opened = true;
                            session.log("document_opened", started);
                        }
                    }
                    None|Some(Message::Close(_))=>return Ok(()),
                    _=>{}
                }
            }
        }
    }
}
