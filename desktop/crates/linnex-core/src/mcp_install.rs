//! Native registration of a remote URL. The client, never the installer, owns OAuth.
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::process::Stdio;
use std::time::Duration;

use base64::{engine::general_purpose::STANDARD, Engine};
use serde::{Deserialize, Serialize};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, BufReader};
use tokio::process::Command;

use crate::error::{CoreError, CoreResult};
use crate::platform_client::{PlatformApi, PlatformConnection};
use crate::prefs;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum McpClient {
    Codex,
    Cursor,
    Kiro,
    #[serde(rename = "VS Code")]
    VsCode,
    #[serde(rename = "Claude Code")]
    ClaudeCode,
    OpenCode,
    #[serde(rename = "GitHub Copilot")]
    Copilot,
    #[serde(rename = "LM Studio")]
    LmStudio,
}

/// Only an authenticated tools/list recorded by Linnex proves connectivity.
#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum McpNext {
    CatalogRead,
    CheckCatalog,
    ConfirmInEditor,
    ClaudeLogin,
    OpenCodeLogin,
    CopilotLogin,
}

impl McpClient {
    fn is_editor(self) -> bool {
        matches!(
            self,
            Self::Cursor | Self::VsCode | Self::Kiro | Self::LmStudio
        )
    }
}

fn binary(client: McpClient) -> Option<PathBuf> {
    let home = crate::paths::home_dir().ok()?;
    let name = if client.is_editor() {
        editor(client).ok()?.binary
    } else {
        registration(client).ok()?.binary
    };
    let mut candidates = vec![
        home.join(".local/bin"),
        home.join(".opencode/bin"),
        home.join(".bun/bin"),
        home.join(".volta/bin"),
        home.join(".npm-global/bin"),
    ];
    #[cfg(unix)]
    candidates.extend([
        PathBuf::from("/usr/bin"),
        PathBuf::from("/usr/local/bin"),
        PathBuf::from("/opt/homebrew/bin"),
    ]);
    // Cursor can own the global "code" alias. Only the installed app
    // bundle proves the corresponding editor is available on macOS.
    #[cfg(target_os = "macos")]
    if client.is_editor() {
        candidates.clear();
    }
    #[cfg(target_os = "macos")]
    for apps in [PathBuf::from("/Applications"), home.join("Applications")] {
        match client {
            McpClient::Codex => candidates.extend([
                apps.join("Codex.app/Contents/Resources"),
                apps.join("ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS"),
            ]),
            McpClient::LmStudio => {
                let path = apps.join("LM Studio.app/Contents/MacOS/LM Studio");
                if is_executable(&path) {
                    return Some(path);
                }
            }
            // The Kiro bundle calls its bundled launcher "code", like VS Code.
            McpClient::Kiro => {
                let path = apps.join("Kiro.app/Contents/Resources/app/bin/code");
                if is_executable(&path) {
                    return Some(path);
                }
            }
            McpClient::Cursor => {
                candidates.push(apps.join("Cursor.app/Contents/Resources/app/bin"))
            }
            McpClient::VsCode => {
                candidates.push(apps.join("Visual Studio Code.app/Contents/Resources/app/bin"))
            }
            _ => {}
        }
    }
    #[cfg(windows)]
    if let Ok(local) = crate::paths::local_data_dir() {
        if client == McpClient::LmStudio {
            let path = local.join("Programs/LM Studio/LM Studio.exe");
            return is_executable(&path).then_some(path);
        }
        let folder = if client == McpClient::VsCode {
            "Microsoft VS Code"
        } else {
            name
        };
        candidates.push(local.join("Programs").join(folder));
    }
    candidates
        .into_iter()
        .map(|dir| dir.join(format!("{name}{}", std::env::consts::EXE_SUFFIX)))
        .find(|path| is_executable(path))
}

fn is_executable(path: &std::path::Path) -> bool {
    let Ok(metadata) = path.metadata() else {
        return false;
    };
    if !path.is_absolute() || !metadata.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        metadata.permissions().mode() & 0o111 != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

pub fn available() -> Vec<McpClient> {
    [
        McpClient::Codex,
        McpClient::Cursor,
        McpClient::VsCode,
        McpClient::Kiro,
        McpClient::ClaudeCode,
        McpClient::OpenCode,
        McpClient::Copilot,
        McpClient::LmStudio,
    ]
    .into_iter()
    .filter(|client| binary(*client).is_some())
    .collect()
}

fn invalid(detail: &str) -> CoreError {
    CoreError::MalformedResponse {
        operation: "MCP installation".into(),
        detail: detail.into(),
    }
}

fn origin(connection: &PlatformConnection) -> CoreResult<String> {
    let origin =
        reqwest::Url::parse(&connection.host).map_err(|_| invalid("Invalid platform host"))?;
    let local = matches!(origin.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"));
    if (origin.scheme() != "https" && !(local && origin.scheme() == "http"))
        || origin.path() != "/"
        || origin.query().is_some()
        || origin.fragment().is_some()
        || !origin.username().is_empty()
        || origin.password().is_some()
        || origin.host_str().is_none()
    {
        return Err(invalid("Expected a platform origin"));
    }
    Ok(origin.origin().ascii_serialization())
}

fn endpoint(connection: &PlatformConnection) -> CoreResult<String> {
    Ok(format!(
        "{}{}",
        origin(connection)?,
        registry()?.resource_path
    ))
}

pub fn manage(connection: &PlatformConnection) -> CoreResult<()> {
    let url = format!(
        "{}{}/connections",
        origin(connection)?,
        registry()?.oauth_path
    );
    crate::login::open_browser(&url)?;
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Editor<'a> {
    binary: &'a str,
    #[serde(rename = "web_install")]
    _web_install: Option<&'a str>,
    #[serde(default)]
    connect_query: &'a str,
    prefix: &'a str,
    base64: bool,
    fields: BTreeMap<String, String>,
}

fn editor(client: McpClient) -> CoreResult<Editor<'static>> {
    let name = serde_json::to_value(client)?;
    registry()?
        .editors
        .remove(name.as_str().ok_or_else(|| invalid("Invalid editor"))?)
        .ok_or_else(|| invalid("Unsupported editor"))
}

impl Editor<'_> {
    fn link(mut self, url: &str) -> CoreResult<String> {
        self.fields
            .insert("url".to_owned(), format!("{url}{}", self.connect_query));
        let payload = serde_json::to_string(&self.fields)?;
        let config = if self.base64 {
            STANDARD.encode(payload)
        } else {
            payload
        };
        Ok(format!("{}{}", self.prefix, urlencoding::encode(&config)))
    }
}

async fn run(path: &std::path::Path, args: &[&str]) -> CoreResult<std::process::Output> {
    let mut command = Command::new(path);
    command
        .current_dir(crate::paths::home_dir()?)
        .stdin(Stdio::null())
        .args(args)
        .kill_on_drop(true);
    let output = tokio::time::timeout(Duration::from_secs(180), command.output())
        .await
        .map_err(|_| invalid("Client timed out"))??;
    Ok(output)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Registration<'a> {
    binary: &'a str,
    #[serde(borrow)]
    register: Vec<&'a str>,
    #[serde(borrow)]
    login: Vec<&'a str>,
    auto_login: bool,
    #[serde(default)]
    connect_query: &'a str,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Registry<'a> {
    // Hosted callbacks and copy-only snippets belong to the web flow.
    #[serde(rename = "hosted")]
    _hosted: serde::de::IgnoredAny,
    #[serde(rename = "settings")]
    _settings: serde::de::IgnoredAny,
    #[serde(rename = "registry_name")]
    _registry_name: serde::de::IgnoredAny,
    #[serde(rename = "plugin_repository")]
    _plugin_repository: serde::de::IgnoredAny,
    resource_path: &'a str,
    oauth_path: &'a str,
    #[serde(borrow)]
    editors: BTreeMap<&'a str, Editor<'a>>,
    #[serde(borrow)]
    commands: BTreeMap<&'a str, Registration<'a>>,
}

fn registry() -> CoreResult<Registry<'static>> {
    Ok(serde_json::from_str(include_str!(
        "../../../../core/identity/mcp_clients.json"
    ))?)
}

fn registration(client: McpClient) -> CoreResult<Registration<'static>> {
    let mut clients = registry()?.commands;
    let name = serde_json::to_value(client)?;
    let command = clients
        .remove(name.as_str().ok_or_else(|| invalid("Invalid client"))?)
        .ok_or_else(|| invalid("Unsupported client"))?;
    if command.binary.is_empty()
        || !command.binary.bytes().all(|c| c.is_ascii_alphanumeric())
        || command.register.is_empty()
        || command.login.is_empty() != (client == McpClient::Copilot)
        || command.auto_login != (client == McpClient::Codex)
    {
        return Err(invalid("Invalid client command"));
    }
    Ok(command)
}

#[derive(Debug, PartialEq, Eq)]
enum CodexRegistration {
    Missing,
    Login,
    Authorized,
}

async fn codex_registration(path: &std::path::Path, url: &str) -> CoreResult<CodexRegistration> {
    // Inspect a single snapshot. Never log the report, which may include other servers' headers.
    let report = run(path, &["mcp", "list", "--json"]).await?;
    if !report.status.success() {
        return Err(invalid("Cannot verify Codex registration"));
    }
    let rows: Vec<serde_json::Value> = serde_json::from_slice(&report.stdout)
        .map_err(|_| invalid("Cannot read Codex registration"))?;
    let mut entries = rows.iter().filter(|row| row["name"] == "linnex");
    let Some(config) = entries.next() else {
        return Ok(CodexRegistration::Missing);
    };
    let transport = &config["transport"];
    if entries.next().is_some()
        || config["enabled"] != true
        || transport["url"] != url
        || transport["type"] != "streamable_http"
        || [
            "bearer_token_env_var",
            "http_headers",
            "env_http_headers",
            "http_headers_helper",
        ]
        .iter()
        .any(|key| !transport[*key].is_null())
        || transport
            .get("http_headers_helper_env_vars")
            .is_some_and(|value| !value.as_array().is_some_and(Vec::is_empty))
    {
        return Err(invalid("Existing MCP configuration differs"));
    }
    match config["auth_status"].as_str() {
        Some("o_auth") => Ok(CodexRegistration::Authorized),
        Some("unknown" | "not_logged_in") => Ok(CodexRegistration::Login),
        _ => Err(invalid("Unexpected Codex login status")),
    }
}

async fn opencode_registered(path: &std::path::Path, url: &str) -> CoreResult<bool> {
    // "mcp add" overwrites existing entries silently. Inspect the effective config,
    // without loading plugins, and never log the output (it may include secrets).
    let output = run(path, &["debug", "config", "--pure"]).await?;
    let config: serde_json::Value = serde_json::from_slice(&output.stdout)
        .map_err(|_| invalid("Cannot verify OpenCode configuration"))?;
    if !output.status.success() || !config.is_object() {
        return Err(invalid("Cannot verify OpenCode configuration"));
    }
    let Some(servers) = config.get("mcp") else {
        return Ok(false);
    };
    let servers = servers
        .as_object()
        .ok_or_else(|| invalid("Invalid MCP configuration"))?;
    let Some(current) = servers.get("linnex") else {
        return Ok(false);
    };
    if current["type"] != "remote"
        || current["url"] != url
        || current["enabled"] == false
        || current["oauth"] == false
        || !current["headers"].is_null()
    {
        return Err(invalid("Existing MCP configuration differs"));
    }
    Ok(true)
}

#[derive(Debug, PartialEq, Eq)]
enum Login {
    Reused,
    Required,
    Started,
}

async fn claude_ready(path: &std::path::Path, url: &str) -> CoreResult<bool> {
    let output = run(path, &["mcp", "get", "linnex"]).await?;
    let details = String::from_utf8_lossy(&output.stdout);
    let field = |key: &str| {
        details
            .lines()
            .find_map(|line| line.trim().strip_prefix(key))
    };
    if !(output.status.success()
        && field("URL: ") == Some(url)
        && field("Type: ") == Some("http")
        && field("Headers:").is_none()
        && field("Scope: ").is_some_and(|scope| scope.starts_with("User config")))
    {
        return Err(invalid("Existing MCP configuration differs"));
    }
    Ok(
        field("Status: ")
            .is_some_and(|value| value == "Connected" || value.ends_with(" Connected")),
    )
}

async fn register(
    client: McpClient,
    path: &std::path::Path,
    url: &str,
    reconnect: bool,
) -> CoreResult<Login> {
    let args = match client {
        McpClient::Cursor | McpClient::VsCode | McpClient::Kiro | McpClient::LmStudio => {
            let uri = editor(client)?.link(url)?;
            #[cfg(target_os = "macos")]
            {
                if !run(std::path::Path::new("/usr/bin/open"), &[&uri])
                    .await?
                    .status
                    .success()
                {
                    return Err(invalid("Cannot open editor"));
                }
            }
            #[cfg(not(target_os = "macos"))]
            crate::login::open_browser(&uri)?;
            return Ok(Login::Started);
        }
        McpClient::Codex => match codex_registration(path, url).await? {
            CodexRegistration::Authorized if !reconnect => return Ok(Login::Reused),
            CodexRegistration::Authorized | CodexRegistration::Login => registration(client)?.login,
            CodexRegistration::Missing => {
                let mut args = registration(client)?.register;
                args.push(url);
                args
            }
        },
        McpClient::ClaudeCode | McpClient::OpenCode | McpClient::Copilot => {
            let mut args = registration(client)?.register;
            if client == McpClient::OpenCode {
                if opencode_registered(path, url).await? {
                    return Ok(if !reconnect && opencode_ready(path).await? {
                        Login::Reused
                    } else {
                        Login::Required
                    });
                }
                let help = run(path, &["mcp", "add", "--help"]).await?;
                if !help.status.success() {
                    return Err(invalid("Cannot inspect OpenCode installation"));
                }
                if String::from_utf8_lossy(&help.stdout)
                    .split_whitespace()
                    .any(|word| word == "--global")
                {
                    args.insert(args.len() - 1, "--global");
                }
            }
            args.push(url);
            args
        }
    };
    let output = run(path, &args).await?;
    if output.status.success() {
        return Ok(if client == McpClient::Codex {
            Login::Started
        } else {
            Login::Required
        });
    }
    if client == McpClient::Copilot {
        // Copilot refuses to replace a registration. Reuse only the exact entry
        // we would create, never a disabled, workspace or header-bearing server.
        let existing = run(path, &["mcp", "get", "linnex", "--json"]).await?;
        if existing.status.success() {
            let config: serde_json::Value = serde_json::from_slice(&existing.stdout)
                .map_err(|_| invalid("Cannot verify Copilot registration"))?;
            if config["linnex"]
                == serde_json::json!({
                    "url": url, "type": "http", "source": "user", "enabled": true, "tools": ["*"]
                })
            {
                return Ok(Login::Required);
            }
        }
        return Err(invalid("Cannot reuse Copilot registration"));
    }
    if client == McpClient::ClaudeCode
        && [&output.stdout, &output.stderr].iter().any(|stream| {
            String::from_utf8_lossy(stream).contains("linnex already exists in user config")
        })
    {
        // One targeted query verifies both the transport and the local session.
        return Ok(if claude_ready(path, url).await? && !reconnect {
            Login::Reused
        } else {
            Login::Required
        });
    }
    Err(invalid("MCP registration failed"))
}

async fn claude_login(
    path: &std::path::Path,
    args: &[&str],
    connection: &PlatformConnection,
) -> CoreResult<bool> {
    // Claude prints a browser URL in a non-interactive desktop process.
    // Only open a URL on our configured issuer, once, without logging its query.
    let prefix = format!(
        "{}{}/authorize?",
        origin(connection)?,
        registry()?.oauth_path
    );
    let mut command = Command::new(path);
    command
        .current_dir(crate::paths::home_dir()?)
        .args(args)
        .arg("--no-browser")
        .env("NO_COLOR", "1")
        .env("TERM", "dumb")
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    // Claude requires a terminal even though the browser handles the loopback callback.
    #[cfg(unix)]
    let _terminal = {
        let pair = nix::pty::openpty(None, None).map_err(std::io::Error::from)?;
        command.stdin(Stdio::from(pair.slave));
        pair.master
    };
    #[cfg(not(unix))]
    command.stdin(Stdio::null());
    let mut child = command.spawn()?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| invalid("No authorization URL"))?;
    let mut lines = BufReader::new(stdout.take(16_384)).lines();
    let mut launched = false;
    while let Some(line) = lines.next_line().await? {
        let address = line.trim();
        if !launched && address.starts_with(&prefix) && !address.contains(char::is_whitespace) {
            let target = reqwest::Url::parse(address).map_err(|_| invalid("Invalid login URL"))?;
            if target.fragment().is_some() || target.query().is_none_or(str::is_empty) {
                return Err(invalid("Invalid login URL"));
            }
            crate::login::open_browser(target.as_str())?;
            launched = true;
        }
    }
    Ok(child.wait().await?.success() && launched)
}

async fn authenticate(
    path: &std::path::Path,
    client: McpClient,
    connection: &PlatformConnection,
) -> CoreResult<bool> {
    let args = registration(client)?.login;
    let completed = match client {
        McpClient::ClaudeCode => tokio::time::timeout(
            Duration::from_secs(180),
            claude_login(path, &args, connection),
        )
        .await
        .map_err(|_| invalid("Login timed out"))??,
        McpClient::OpenCode => run(path, &args).await?.status.success(),
        _ => return Err(invalid("Unexpected login client")),
    };
    if !completed {
        return Ok(false);
    }
    if client == McpClient::ClaudeCode {
        claude_ready(path, &endpoint(connection)?).await
    } else {
        opencode_ready(path).await
    }
}

async fn opencode_ready(path: &std::path::Path) -> CoreResult<bool> {
    let report = run(path, &["mcp", "auth", "list", "--pure"]).await?;
    Ok(report.status.success()
        && String::from_utf8_lossy(&report.stdout).lines().any(|line| {
            let line = line.trim();
            line.contains("✓ linnex ")
                && line.ends_with("authenticated")
                && !line.ends_with("not authenticated")
        }))
}

pub async fn install(client: McpClient, connection: &PlatformConnection) -> CoreResult<McpNext> {
    let mut url = endpoint(connection)?;
    let path = binary(client).ok_or_else(|| invalid("Client is not installed"))?;
    if client.is_editor() {
        register(client, &path, &url, false).await?;
        return Ok(McpNext::ConfirmInEditor);
    }
    url.push_str(registration(client)?.connect_query);
    if client == McpClient::Copilot {
        register(client, &path, &url, false).await?;
        return Ok(McpNext::CopilotLogin);
    }
    let api = PlatformApi::new(connection.clone())?;
    let status = format!("{}/connections?view=status", registry()?.oauth_path);
    let key = registration(client)?.binary;
    let references = prefs::load()?.mcp_references;
    let before: BTreeMap<String, bool> = api.rest_get(&status).await?;
    let reconnect = references
        .get(key)
        .is_some_and(|id| !before.contains_key(id))
        || before.is_empty();
    let login = register(client, &path, &url, reconnect).await?;
    if login == Login::Required && !authenticate(&path, client, connection).await? {
        return Ok(if client == McpClient::ClaudeCode {
            McpNext::ClaudeLogin
        } else {
            McpNext::OpenCodeLogin
        });
    }
    let after: BTreeMap<String, bool> = api.rest_get(&status).await?;
    // Never infer a connection from a self-reported display name. A concurrent
    // sign-in is ambiguous and cannot replace the last known receipt.
    let mut issued = after.keys().filter(|id| !before.contains_key(*id));
    let known = if login == Login::Reused {
        references.get(key)
    } else if let (Some(id), None) = (issued.next(), issued.next()) {
        prefs::update(|prefs| {
            prefs.mcp_references.insert(key.to_owned(), id.clone());
        })?;
        Some(id)
    } else {
        return Err(invalid("Cannot identify the new grant"));
    };
    match known {
        Some(id) if after.get(id) == Some(&true) => Ok(McpNext::CatalogRead),
        Some(id) if !after.contains_key(id) => Err(invalid("Connection was revoked")),
        _ => Ok(McpNext::CheckCatalog),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_the_remote_url_leaves_desktop() -> CoreResult<()> {
        for client in [McpClient::Codex, McpClient::ClaudeCode, McpClient::OpenCode] {
            let args = registration(client)?.register;
            assert!(args.starts_with(&["mcp", "add"]));
            assert!(args.contains(&"linnex"));
        }
        let endpoint = endpoint(&PlatformConnection::new("https://example.org/", "secret"))?;
        assert_eq!(endpoint, "https://example.org/mcp");
        let link = editor(McpClient::VsCode)?.link(&endpoint)?;
        let config = link
            .strip_prefix("vscode:mcp/install?")
            .ok_or_else(|| invalid("Missing VS Code link"))?;
        let json = urlencoding::decode(config).map_err(|_| invalid("Invalid VS Code config"))?;
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&json)?,
            serde_json::json!({"name":"linnex", "type":"http", "url":endpoint})
        );
        let kiro = editor(McpClient::Kiro)?.link(&endpoint)?;
        let raw = kiro
            .strip_prefix("kiro://kiro.mcp/add?name=linnex&config=")
            .ok_or_else(|| invalid("Missing Kiro link"))?;
        let json = urlencoding::decode(raw).map_err(|_| invalid("Invalid Kiro config"))?;
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&json)?,
            serde_json::json!({"url":endpoint})
        );
        for (client, prefix) in [
            (
                McpClient::Cursor,
                "cursor://anysphere.cursor-deeplink/mcp/install?",
            ),
            (McpClient::LmStudio, "lmstudio://add_mcp?"),
        ] {
            let uri = editor(client)?.link(&endpoint)?;
            assert!(uri.starts_with(prefix));
            let link = reqwest::Url::parse(&uri).map_err(|_| invalid("Invalid URI"))?;
            let values: BTreeMap<_, _> = link.query_pairs().collect();
            assert_eq!(values.len(), 2);
            assert_eq!(values["name"], "linnex");
            let bytes = STANDARD
                .decode(values["config"].as_bytes())
                .map_err(|_| invalid("Invalid config"))?;
            assert_eq!(
                serde_json::from_slice::<serde_json::Value>(&bytes)?,
                serde_json::json!({"url":if client == McpClient::Cursor {
                    format!("{endpoint}?connect=1")
                } else {
                    endpoint.clone()
                }})
            );
        }
        Ok(())
    }
    #[cfg(unix)]
    #[test]
    fn discovery_ignores_non_executables_and_relative_paths() -> CoreResult<()> {
        use std::os::unix::fs::PermissionsExt;
        let file = tempfile::NamedTempFile::new()?;
        assert!(!is_executable(file.path()));
        file.as_file()
            .set_permissions(std::fs::Permissions::from_mode(0o700))?;
        assert!(is_executable(file.path()));
        assert!(!is_executable(std::path::Path::new("codex")));
        Ok(())
    }

    #[cfg(unix)]
    #[tokio::test]
    #[ignore = "Run with installed Codex, Claude Code, Copilot and OpenCode CLIs in a disposable profile"]
    async fn native_registration_round_trip() -> CoreResult<()> {
        // Run the real installer only inside a fresh child process. No process-global
        // changes to HOME and no access to the developer's configured clients.
        const CHILD: &str = "LINNEX_MCP_PILOT_HOME";
        if let Some(isolated) = std::env::var_os(CHILD) {
            let home = crate::paths::home_dir()?;
            assert_eq!(home, PathBuf::from(isolated));
            assert!(home.starts_with(std::env::temp_dir()));
            let original = PlatformConnection::new("http://127.0.0.1:39171", "");
            let other = PlatformConnection::new("http://127.0.0.1:39172", "");
            let url = endpoint(&original)?;
            let other_url = endpoint(&other)?;
            // Each CLI owns a separate config. Keep mutations within a client ordered.
            let codex = async {
                let codex = binary(McpClient::Codex).ok_or_else(|| invalid("Missing Codex"))?;
                let config = home.join(".codex");
                std::fs::create_dir_all(&config)?;
                std::fs::write(
                    config.join("config.toml"),
                    "mcp_oauth_credentials_store = \"file\"\n",
                )?;
                register(McpClient::Codex, &codex, &url, false).await?;
                assert_eq!(
                    codex_registration(&codex, &url).await?,
                    CodexRegistration::Login
                );
                assert!(register(McpClient::Codex, &codex, &other_url, false)
                    .await
                    .is_err());
                let mut args = registration(McpClient::Codex)?.register;
                args.extend([
                    url.as_str(),
                    "--bearer-token-env-var",
                    "LINNEX_UNUSED_TEST_TOKEN",
                ]);
                assert!(run(&codex, &args).await?.status.success());
                assert!(register(McpClient::Codex, &codex, &url, false)
                    .await
                    .is_err());
                let preserved = run(&codex, &["mcp", "get", "linnex", "--json"]).await?;
                assert!(
                    String::from_utf8_lossy(&preserved.stdout).contains("LINNEX_UNUSED_TEST_TOKEN")
                );
                let config_file = config.join("config.toml");
                let entry = format!("[mcp_servers.linnex]\nurl = \"{url}\"\n");
                for contents in [
                    String::from("[mcp_servers.linnex"),
                    format!("{entry}enabled = false\n"),
                    format!("{entry}http_headers = {{ X-Test = \"preserve\" }}\n"),
                ] {
                    std::fs::write(&config_file, &contents)?;
                    assert!(register(McpClient::Codex, &codex, &url, false)
                        .await
                        .is_err());
                    assert_eq!(std::fs::read_to_string(&config_file)?, contents);
                }
                Ok::<(), CoreError>(())
            };
            let check = async |client| -> CoreResult<()> {
                let path = binary(client).ok_or_else(|| invalid("Missing client"))?;
                for _ in 0..2 {
                    assert_eq!(register(client, &path, &url, false).await?, Login::Required);
                }
                assert!(register(client, &path, &other_url, false).await.is_err());
                register(client, &path, &url, false).await?;
                Ok(())
            };
            let results = tokio::join!(
                codex,
                check(McpClient::ClaudeCode),
                check(McpClient::OpenCode),
                check(McpClient::Copilot),
            );
            results.0?;
            results.1?;
            results.2?;
            results.3?;
            return Ok(());
        }
        let temp = tempfile::Builder::new()
            .prefix("Linnex profile ")
            .tempdir()?;
        let home = temp.path();
        let bin = home.join(".local/bin");
        std::fs::create_dir_all(&bin)?;
        for cli in ["codex", "claude", "opencode", "copilot"] {
            let path = std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default())
                .map(|folder| folder.join(cli))
                .find(|file| is_executable(file))
                .ok_or_else(|| invalid("Install all native clients for this test"))?;
            std::os::unix::fs::symlink(path, bin.join(cli))?;
        }
        let status = Command::from(crate::test_env::isolated_case(
            "mcp_install::tests::native_registration_round_trip",
        ))
        .env_clear()
        .env("HOME", home)
        .env(CHILD, home)
        .env("TMPDIR", std::env::temp_dir())
        .env("PATH", std::env::var_os("PATH").unwrap_or_default())
        .env("NO_PROXY", "*")
        .env("NO_COLOR", "1")
        .env("TERM", "dumb")
        .env("CODEX_HOME", home.join(".codex"))
        .env("CLAUDE_CONFIG_DIR", home.join(".claude"))
        .env("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
        .env("OPENCODE_DISABLE_AUTOUPDATE", "1")
        .env("OPENCODE_DISABLE_MODELS_FETCH", "1")
        .env("XDG_CONFIG_HOME", home.join(".config"))
        .env("XDG_DATA_HOME", home.join(".data"))
        .env("XDG_CACHE_HOME", home.join(".cache"))
        .env("XDG_STATE_HOME", home.join(".state"))
        .current_dir(home)
        .status()
        .await?;
        assert!(
            home.join(".codex/config.toml").is_file(),
            "isolated test did not run"
        );
        assert!(status.success());
        Ok(())
    }

    #[test]
    fn rejects_untrusted_origins() {
        for host in [
            "http://example.org",
            "https://key@example.org",
            "https://example.org/?token=x",
            "file:///tmp",
            "https://example.org/subpath",
        ] {
            assert!(endpoint(&PlatformConnection::new(host, "key")).is_err());
        }
    }
}
