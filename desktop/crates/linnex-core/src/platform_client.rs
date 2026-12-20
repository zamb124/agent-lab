//! Клиент платформы: A2A JSON-RPC + SSE и REST-зеркала команд (агенты, модели, client-tools,
//! задачи, документы). Окно и IDE-агент ходят в платформу только через него.
//! Форма тел зеркалит `core/frontend/static/lib/a2a/a2a-codec.ts`.

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};

use crate::auth_store::Credentials;
use crate::cancellation::CancelFlag;
use crate::contract::{
    ClientToolClaimResponse, ClientToolHeartbeatPayload, ClientToolHeartbeatResponse,
    ClientToolLeasePayload, ClientToolPendingItemList, ClientToolRefreshResponse,
    ClientToolReleaseResponse, ClientToolResultItem, ClientToolResultsMessage, LLMSelection,
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
};
use crate::error::{CoreError, CoreResult};
use crate::http;

const FLOWS_API: &str = "flows/api/v1";

pub const FILES_API: &str = "flows/api/v1/files";

/// Адрес платформы и ключ устройства.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlatformConnection {
    pub host: String,
    pub api_key: String,
}

impl PlatformConnection {
    pub fn new(host: impl Into<String>, api_key: impl Into<String>) -> Self {
        Self {
            host: host.into().trim_end_matches('/').to_string(),
            api_key: api_key.into(),
        }
    }

    pub fn from_credentials(credentials: &Credentials) -> Self {
        Self::new(
            credentials.host.clone(),
            credentials.account.api_key.clone(),
        )
    }

    /// Подключение из сохранённого входа устройства.
    pub fn stored() -> CoreResult<Self> {
        let credentials = crate::auth_store::load()?.ok_or(CoreError::NotSignedIn)?;
        Ok(Self::from_credentials(&credentials))
    }

    pub fn url(&self, path: &str) -> String {
        format!("{}/{}", self.host, path.trim_start_matches('/'))
    }
}

/// Агент компании для выбора в окне и IDE (поля `FlowResponse` платформы).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct FlowSummary {
    pub flow_id: String,
    pub name: String,
    pub description: Option<String>,
    #[serde(default)]
    pub store_card_image_url: Option<String>,
    #[serde(default)]
    pub hidden: bool,
}

#[derive(Debug, Deserialize)]
struct FlowPage {
    items: Vec<FlowSummary>,
    total: usize,
    limit: usize,
    offset: usize,
}

impl FlowPage {
    fn append_to(self, flows: &mut Vec<FlowSummary>) -> CoreResult<bool> {
        if self.offset != flows.len() || self.limit == 0 || self.items.len() > self.limit {
            return Err(CoreError::MalformedResponse {
                operation: format!("GET {FLOWS_API}/flows"),
                detail: format!(
                    "invalid page at offset {} (expected {})",
                    self.offset,
                    flows.len()
                ),
            });
        }
        // total counts the company catalog, while items include only visible agents.
        let full_page = self.items.len() == self.limit;
        flows.extend(self.items);
        Ok(full_page && flows.len() < self.total)
    }
}

/// Метаданные хода: выбор модели пользователем и устройство, которое само исполняет `local_*`.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct TurnMetadata {
    pub llm_selection: Option<LLMSelection>,
    pub device_name: Option<String>,
}

// ---------- A2A-кадры ----------

#[derive(Debug, Clone, PartialEq)]
pub enum A2aFrame {
    Task {
        task_id: String,
        context_id: Option<String>,
        state: Option<String>,
    },
    StatusUpdate {
        task_id: String,
        context_id: Option<String>,
        state: Option<String>,
        text: Option<String>,
        is_final: bool,
    },
    /// Артефакт: текст ответа или data-part жизненного цикла серверных инструментов
    /// (`tool_call:{id}` / `tool_result:{id}`).
    ArtifactUpdate {
        task_id: String,
        context_id: Option<String>,
        text: Option<String>,
        name: Option<String>,
        data: Option<serde_json::Value>,
    },
    Message {
        context_id: Option<String>,
        text: Option<String>,
    },
}

impl A2aFrame {
    pub fn context_id(&self) -> Option<&str> {
        match self {
            Self::Task { context_id, .. }
            | Self::StatusUpdate { context_id, .. }
            | Self::ArtifactUpdate { context_id, .. }
            | Self::Message { context_id, .. } => context_id.as_deref(),
        }
    }

    pub fn task_id(&self) -> Option<&str> {
        match self {
            Self::Task { task_id, .. }
            | Self::StatusUpdate { task_id, .. }
            | Self::ArtifactUpdate { task_id, .. } => Some(task_id),
            Self::Message { .. } => None,
        }
    }
}

/// Терминальные и прерванные состояния — зеркало `constants.ts` веб-клиента.
pub fn is_terminal_state(state: &str) -> bool {
    matches!(state, "completed" | "failed" | "canceled" | "rejected")
}

pub fn is_interrupted_state(state: &str) -> bool {
    matches!(state, "input-required" | "auth-required")
}

fn protocol_id(prefix: &str) -> String {
    format!("{prefix}-{}", uuid::Uuid::new_v4())
}

fn rpc_body(method: &str, params: serde_json::Value) -> serde_json::Value {
    serde_json::json!({
        "jsonrpc": "2.0",
        "id": protocol_id("rpc"),
        "method": method,
        "params": params,
    })
}

fn bind_message(message: &mut serde_json::Value, context_id: Option<&str>, task_id: Option<&str>) {
    if let Some(context) = context_id.filter(|id| !id.is_empty()) {
        message["contextId"] = serde_json::Value::String(context.to_string());
    }
    if let Some(task) = task_id.filter(|id| !id.is_empty()) {
        message["taskId"] = serde_json::Value::String(task.to_string());
    }
}

/// SendStreamingMessage с текстом пользователя.
pub fn build_send_text_body(
    text: &str,
    context_id: Option<&str>,
    task_id: Option<&str>,
    metadata: &TurnMetadata,
) -> CoreResult<serde_json::Value> {
    let mut message = serde_json::json!({
        "messageId": protocol_id("message"),
        "role": "ROLE_USER",
        "parts": [{ "text": text }],
    });
    bind_message(&mut message, context_id, task_id);
    streaming_message(message, metadata)
}

fn streaming_message(
    message: serde_json::Value,
    metadata: &TurnMetadata,
) -> CoreResult<serde_json::Value> {
    let mut params = serde_json::json!({ "message": message });
    let mut turn = serde_json::Map::new();
    if let Some(selection) = &metadata.llm_selection {
        turn.insert("llm_selection".into(), serde_json::to_value(selection)?);
    }
    if let Some(device) = &metadata.device_name {
        turn.insert(
            "device_name".into(),
            serde_json::Value::String(device.clone()),
        );
    }
    if !turn.is_empty() {
        params["metadata"] = serde_json::Value::Object(turn);
    }
    Ok(rpc_body("SendStreamingMessage", params))
}

/// SendStreamingMessage с единственным data Part результатов волны.
pub fn build_client_tool_results_body(
    context_id: &str,
    lease: &ClientToolLeasePayload,
    results: &[ClientToolResultItem],
    metadata: &TurnMetadata,
) -> CoreResult<serde_json::Value> {
    let data = serde_json::to_value(ClientToolResultsMessage {
        lease: Some(lease.clone()),
        results: results.to_vec(),
    })?;
    let mut message = serde_json::json!({
        "messageId": protocol_id("message"),
        "role": "ROLE_USER",
        "parts": [{ "data": data, "mediaType": CLIENT_TOOL_RESULTS_MEDIA_TYPE }],
    });
    bind_message(&mut message, Some(context_id), Some(&lease.task_id));
    streaming_message(message, metadata)
}

// ---------- Разбор кадров ----------

fn extract_text(parts: Option<&serde_json::Value>) -> Option<String> {
    let text: String = parts?
        .as_array()?
        .iter()
        .filter_map(|part| part.get("text").and_then(serde_json::Value::as_str))
        .collect();
    (!text.is_empty()).then_some(text)
}

fn optional_str(value: &serde_json::Value, key: &str) -> Option<String> {
    value
        .get(key)
        .and_then(serde_json::Value::as_str)
        .map(str::to_string)
}

fn required_str(value: &serde_json::Value, key: &str, frame: &str) -> CoreResult<String> {
    optional_str(value, key).ok_or_else(|| CoreError::MalformedResponse {
        operation: "A2A".into(),
        detail: format!("{frame} frame without {key}"),
    })
}

fn status_state(value: &serde_json::Value) -> Option<String> {
    value
        .get("status")
        .and_then(|status| status.get("state"))
        .and_then(serde_json::Value::as_str)
        .map(|wire| {
            wire.strip_prefix("TASK_STATE_")
                .unwrap_or(wire)
                .to_ascii_lowercase()
                .replace('_', "-")
        })
}

/// `result` JSON-RPC кадра → `A2aFrame`; неизвестная форма — `None`, кадр без обязательного id — ошибка.
pub fn unwrap_frame(result: &serde_json::Value) -> CoreResult<Option<A2aFrame>> {
    if let Some(task) = result.get("task") {
        return Ok(Some(A2aFrame::Task {
            task_id: required_str(task, "id", "task")?,
            context_id: optional_str(task, "contextId"),
            state: status_state(task),
        }));
    }
    if let Some(update) = result.get("statusUpdate") {
        return Ok(Some(A2aFrame::StatusUpdate {
            task_id: required_str(update, "taskId", "statusUpdate")?,
            context_id: optional_str(update, "contextId"),
            state: status_state(update),
            text: extract_text(
                update
                    .get("status")
                    .and_then(|status| status.get("message"))
                    .and_then(|message| message.get("parts")),
            ),
            is_final: update.get("final").and_then(serde_json::Value::as_bool) == Some(true),
        }));
    }
    if let Some(update) = result.get("artifactUpdate") {
        let artifact = update.get("artifact");
        let parts = artifact.and_then(|artifact| artifact.get("parts"));
        return Ok(Some(A2aFrame::ArtifactUpdate {
            task_id: required_str(update, "taskId", "artifactUpdate")?,
            context_id: optional_str(update, "contextId"),
            text: extract_text(parts),
            name: artifact.and_then(|artifact| optional_str(artifact, "name")),
            data: parts
                .and_then(serde_json::Value::as_array)
                .and_then(|parts| parts.iter().find_map(|part| part.get("data").cloned())),
        }));
    }
    if let Some(message) = result.get("message") {
        return Ok(Some(A2aFrame::Message {
            context_id: optional_str(message, "contextId"),
            text: extract_text(message.get("parts")),
        }));
    }
    if result.get("id").is_some() && result.get("status").is_some() {
        return Ok(Some(A2aFrame::Task {
            task_id: required_str(result, "id", "task")?,
            context_id: optional_str(result, "contextId"),
            state: status_state(result),
        }));
    }
    Ok(None)
}

/// Инкрементальный разбор SSE: data-строки склеиваются, кадр закрывает пустая строка.
#[derive(Default)]
pub struct SseParser {
    buffer: String,
    data_lines: Vec<String>,
}

impl SseParser {
    pub fn new() -> Self {
        Self::default()
    }

    fn push_data_line(&mut self, line: &str) {
        if let Some(data) = line.strip_prefix("data:") {
            self.data_lines
                .push(data.strip_prefix(' ').unwrap_or(data).to_string());
        }
    }

    pub fn feed(&mut self, chunk: &str) -> Vec<String> {
        self.buffer.push_str(chunk);
        let mut frames = Vec::new();
        while let Some(position) = self.buffer.find('\n') {
            let line = self.buffer[..position].trim_end_matches('\r').to_string();
            self.buffer.drain(..=position);
            if line.is_empty() {
                if !self.data_lines.is_empty() {
                    frames.push(self.data_lines.join("\n"));
                    self.data_lines.clear();
                }
            } else if !line.starts_with(':') {
                self.push_data_line(&line);
            }
        }
        frames
    }

    /// Хвост потока без финальной пустой строки.
    pub fn flush(&mut self) -> Vec<String> {
        let tail = std::mem::take(&mut self.buffer);
        let tail = tail.trim_end_matches('\r');
        if !tail.trim().is_empty() {
            self.push_data_line(tail);
        }
        if self.data_lines.is_empty() {
            return Vec::new();
        }
        let frame = self.data_lines.join("\n");
        self.data_lines.clear();
        vec![frame]
    }
}

pub fn parse_sse_frame(data: &str) -> CoreResult<Option<A2aFrame>> {
    let frame: serde_json::Value =
        serde_json::from_str(data).map_err(|err| CoreError::MalformedResponse {
            operation: "A2A".into(),
            detail: format!("invalid JSON-RPC frame: {err}"),
        })?;
    if let Some(error) = frame.get("error") {
        return Err(CoreError::RpcError {
            operation: "A2A".into(),
            detail: error.to_string(),
        });
    }
    match frame.get("result") {
        Some(result) => unwrap_frame(result),
        None => Ok(None),
    }
}

// ---------- События хода ----------

/// Событие живого хода для поверхности.
#[derive(Debug, Clone, PartialEq)]
pub enum PromptEvent {
    Text(String),
    ServerToolCall {
        tool_call_id: String,
        name: String,
        arguments: serde_json::Value,
    },
    ServerToolResult {
        tool_call_id: String,
        name: String,
        result: serde_json::Value,
    },
    ContextBound {
        context_id: String,
        task_id: String,
    },
    StateChanged(String),
    Finished(String),
    /// Кадр потока не разобран: поверхность показывает ошибку, поток продолжается.
    StreamError(String),
}

fn tool_artifact_event(name: &str, data: &serde_json::Value) -> CoreResult<Option<PromptEvent>> {
    let missing = |what: &str| CoreError::MalformedResponse {
        operation: "A2A".into(),
        detail: format!("tool artifact {name} without {what}"),
    };
    let tool = |key: &str| -> CoreResult<serde_json::Value> {
        data.get(key).cloned().ok_or_else(|| missing(key))
    };
    let tool_name = || -> CoreResult<String> {
        data.get("tool")
            .and_then(serde_json::Value::as_str)
            .map(str::to_string)
            .ok_or_else(|| missing("tool"))
    };
    if let Some(id) = name.strip_prefix("tool_call:") {
        return Ok(Some(PromptEvent::ServerToolCall {
            tool_call_id: id.to_string(),
            name: tool_name()?,
            arguments: tool("args")?,
        }));
    }
    if let Some(id) = name.strip_prefix("tool_result:") {
        return Ok(Some(PromptEvent::ServerToolResult {
            tool_call_id: id.to_string(),
            name: tool_name()?,
            result: tool("result")?,
        }));
    }
    Ok(None)
}

/// Кадр → события хода: одно отображение для текста пользователя и для результатов волны.
fn frame_events(frame: CoreResult<A2aFrame>, on_event: &mut impl FnMut(PromptEvent)) {
    let frame = match frame {
        Ok(frame) => frame,
        Err(err) => return on_event(PromptEvent::StreamError(err.to_string())),
    };
    if let (Some(context_id), Some(task_id)) = (frame.context_id(), frame.task_id()) {
        on_event(PromptEvent::ContextBound {
            context_id: context_id.to_string(),
            task_id: task_id.to_string(),
        });
    }
    match frame {
        A2aFrame::ArtifactUpdate {
            text, name, data, ..
        } => {
            if let (Some(name), Some(data)) = (name, data) {
                match tool_artifact_event(&name, &data) {
                    Ok(Some(event)) => on_event(event),
                    Ok(None) => {}
                    Err(err) => on_event(PromptEvent::StreamError(err.to_string())),
                }
            }
            if let Some(text) = text {
                on_event(PromptEvent::Text(text));
            }
        }
        A2aFrame::Message {
            text: Some(text), ..
        } => on_event(PromptEvent::Text(text)),
        A2aFrame::StatusUpdate {
            state: Some(state),
            text,
            ..
        } => {
            if let Some(text) = text {
                on_event(PromptEvent::Text(text));
            }
            if is_terminal_state(&state) {
                on_event(PromptEvent::Finished(state));
            } else {
                on_event(PromptEvent::StateChanged(state));
            }
        }
        A2aFrame::Task {
            state: Some(state), ..
        } => on_event(PromptEvent::StateChanged(state)),
        _ => {}
    }
}

// ---------- REST-зеркала команд ----------

/// REST-зеркала команд платформы: агенты, модели, client-tools, задачи, документы.
#[derive(Debug, Clone)]
pub struct PlatformApi {
    conn: PlatformConnection,
    http: reqwest::Client,
}

impl PlatformApi {
    pub fn new(conn: PlatformConnection) -> CoreResult<Self> {
        Ok(Self::with_http_client(conn, http::client()?))
    }

    /// Свой HTTP-клиент: тесты ходят на loopback без системного прокси.
    pub fn with_http_client(conn: PlatformConnection, http: reqwest::Client) -> Self {
        Self { conn, http }
    }

    pub(crate) fn http(&self) -> &reqwest::Client {
        &self.http
    }

    pub fn connection(&self) -> &PlatformConnection {
        &self.conn
    }

    /// A2A-клиент агента поверх того же подключения.
    pub fn a2a(&self, flow_id: impl Into<String>) -> A2aClient {
        A2aClient {
            api: self.clone(),
            flow_id: flow_id.into(),
        }
    }

    fn authed(&self, request: reqwest::RequestBuilder) -> reqwest::RequestBuilder {
        request.header("Authorization", format!("Bearer {}", self.conn.api_key))
    }

    pub(crate) async fn rest_get<T: DeserializeOwned>(&self, path: &str) -> CoreResult<T> {
        let response = self
            .authed(self.http.get(self.conn.url(path)))
            .send()
            .await
            .map_err(|err| http::transport(err, format!("GET {path}")))?;
        http::ensure_success(response, &format!("GET {path}"))
            .await?
            .json()
            .await
            .map_err(|err| CoreError::MalformedResponse {
                operation: format!("GET {path}"),
                detail: err.to_string(),
            })
    }

    async fn rest_post<B: Serialize, T: DeserializeOwned>(
        &self,
        path: &str,
        body: &B,
    ) -> CoreResult<T> {
        let response = self
            .authed(self.http.post(self.conn.url(path)))
            .json(body)
            .send()
            .await
            .map_err(|err| http::transport(err, format!("POST {path}")))?;
        http::ensure_success(response, &format!("POST {path}"))
            .await?
            .json()
            .await
            .map_err(|err| CoreError::MalformedResponse {
                operation: format!("POST {path}"),
                detail: err.to_string(),
            })
    }

    /// Открытые задачи пользователя (worktracker REST-зеркало).
    pub async fn list_work_items(&self, limit: usize) -> CoreResult<Vec<serde_json::Value>> {
        let page: serde_json::Value = self
            .rest_get(&format!(
                "worktracker/api/v1/work-items?limit={limit}&exclude_terminal=true"
            ))
            .await?;
        items_of(&page, "work items")
    }

    pub async fn create_work_item(&self, title: &str) -> CoreResult<serde_json::Value> {
        self.rest_post(
            "worktracker/api/v1/work-items",
            &serde_json::json!({ "title": title }),
        )
        .await
    }

    pub async fn list_documents(&self) -> CoreResult<Vec<serde_json::Value>> {
        let page: serde_json::Value = self.rest_get("office/api/v1/documents").await?;
        items_of(&page, "documents")
    }

    pub async fn list_flows(&self) -> CoreResult<Vec<FlowSummary>> {
        let mut flows = Vec::new();
        loop {
            let page: FlowPage = self
                .rest_get(&format!(
                    "{FLOWS_API}/flows?limit=200&offset={}",
                    flows.len()
                ))
                .await?;
            if !page.append_to(&mut flows)? {
                return Ok(flows);
            }
        }
    }

    /// Модели чата, доступные компании (`flows/registry/models_list_requested`).
    pub async fn list_chat_models(&self, provider: &str) -> CoreResult<Vec<serde_json::Value>> {
        let page: serde_json::Value = self
            .rest_get(&format!(
                "{FLOWS_API}/registry/models/values?capability=llm_chat&provider={}",
                urlencoding::encode(provider)
            ))
            .await?;
        items_of(&page, "models")
    }

    /// Провайдеры чата компании (`flows/registry/providers_list_requested`).
    pub async fn list_chat_providers(&self) -> CoreResult<Vec<serde_json::Value>> {
        let page: serde_json::Value = self
            .rest_get(&format!(
                "{FLOWS_API}/registry/providers/values?capability=llm_chat"
            ))
            .await?;
        items_of(&page, "providers")
    }

    pub async fn heartbeat(&self, device: &str) -> CoreResult<()> {
        let reply: ClientToolHeartbeatResponse = self
            .rest_post(
                &format!("{FLOWS_API}/client-tools/heartbeat"),
                &ClientToolHeartbeatPayload {
                    device_name: device.into(),
                },
            )
            .await?;
        if !reply.ok {
            return Err(std::io::Error::other("device is offline").into());
        }
        Ok(())
    }

    pub(crate) async fn client_tools_pending(
        &self,
        device: Option<&str>,
    ) -> CoreResult<ClientToolPendingItemList> {
        let mut path = format!("{FLOWS_API}/client-tools/pending");
        if let Some(name) = device {
            path.push_str("?device_name=");
            path.push_str(&urlencoding::encode(name));
        }
        self.rest_get(&path).await
    }

    pub async fn client_tools_claim(
        &self,
        lease: &ClientToolLeasePayload,
    ) -> CoreResult<ClientToolClaimResponse> {
        let body = self
            .rest_post(&format!("{FLOWS_API}/client-tools/claim"), lease)
            .await?;
        let claim = parse_claim(body);
        if claim.is_err() {
            self.client_tools_release(lease).await?;
        }
        claim
    }

    pub async fn client_tools_refresh(
        &self,
        lease: &ClientToolLeasePayload,
    ) -> CoreResult<ClientToolRefreshResponse> {
        self.rest_post(&format!("{FLOWS_API}/client-tools/refresh"), lease)
            .await
    }

    pub async fn client_tools_release(
        &self,
        lease: &ClientToolLeasePayload,
    ) -> CoreResult<ClientToolReleaseResponse> {
        self.rest_post(&format!("{FLOWS_API}/client-tools/release"), lease)
            .await
    }
}

impl ClientToolLeasePayload {
    pub fn new(task_id: &str, device_name: &str) -> Self {
        Self {
            task_id: task_id.to_owned(),
            device_name: device_name.to_owned(),
            lease_id: protocol_id("lease"),
        }
    }
}

/// Только явный null разрешает использовать папку диалогов без проекта.
fn parse_claim(body: serde_json::Value) -> CoreResult<ClientToolClaimResponse> {
    let missing = body.get("project_id").is_none();
    let invalid = |detail: String| CoreError::MalformedResponse {
        operation: "client-tools/claim".into(),
        detail,
    };
    let claim: ClientToolClaimResponse =
        serde_json::from_value(body).map_err(|e| invalid(e.to_string()))?;
    if claim.granted
        && (missing
            || claim
                .project_id
                .as_ref()
                .is_some_and(|id| id.trim().is_empty()))
    {
        return Err(invalid("missing or empty project_id".into()));
    }
    Ok(claim)
}

fn items_of(page: &serde_json::Value, what: &str) -> CoreResult<Vec<serde_json::Value>> {
    page.get("items")
        .and_then(serde_json::Value::as_array)
        .cloned()
        .ok_or_else(|| CoreError::MalformedResponse {
            operation: what.to_string(),
            detail: "response without items".to_string(),
        })
}

// ---------- A2A ----------

pub struct ContextHistory {
    pub task_id: Option<String>,
    pub input_required: bool,
    pub messages: Vec<(String, String)>,
}

/// A2A-протокол одного агента платформы.
#[derive(Debug, Clone)]
pub struct A2aClient {
    api: PlatformApi,
    flow_id: String,
}

impl A2aClient {
    pub fn api(&self) -> &PlatformApi {
        &self.api
    }

    pub fn flow_id(&self) -> &str {
        &self.flow_id
    }

    fn a2a_url(&self) -> String {
        self.api.conn.url(&format!("{FLOWS_API}/{}", self.flow_id))
    }

    fn authed(&self, request: reqwest::RequestBuilder) -> reqwest::RequestBuilder {
        self.api.authed(request)
    }

    /// Обычный (не потоковый) JSON-RPC вызов: `result` ответа или ошибка RPC.
    async fn rpc(&self, method: &str, params: serde_json::Value) -> CoreResult<serde_json::Value> {
        let response = self
            .authed(self.api.http.post(self.a2a_url()))
            .json(&rpc_body(method, params))
            .send()
            .await
            .map_err(|err| http::transport(err, method.to_string()))?;
        let body: serde_json::Value = http::ensure_success(response, method)
            .await?
            .json()
            .await
            .map_err(|err| CoreError::MalformedResponse {
                operation: method.to_string(),
                detail: err.to_string(),
            })?;
        if let Some(error) = body.get("error") {
            return Err(CoreError::RpcError {
                operation: method.to_string(),
                detail: error.to_string(),
            });
        }
        body.get("result")
            .cloned()
            .ok_or_else(|| CoreError::MalformedResponse {
                operation: method.to_string(),
                detail: "response without result".to_string(),
            })
    }

    /// Серверная отмена задачи: останавливает исполнение, а не только отображение.
    pub async fn cancel_task(&self, task_id: &str) -> CoreResult<()> {
        self.rpc("CancelTask", serde_json::json!({ "id": task_id }))
            .await
            .map(|_| ())
    }

    /// POST с SSE: кадры приходят в `on_frame` по мере чтения. Отправка завершается всегда —
    /// после неё ход сохранён на платформе; отмена прерывает только чтение потока.
    pub async fn post_streaming(
        &self,
        body: &serde_json::Value,
        mut on_frame: impl FnMut(CoreResult<A2aFrame>),
        cancel: Option<CancelFlag>,
    ) -> CoreResult<()> {
        use futures_util::StreamExt;
        let response = self
            .authed(self.api.http.post(self.a2a_url()))
            .header("Accept", "text/event-stream")
            .json(body)
            .send()
            .await
            .map_err(|err| http::transport(err, "A2A request"))?;
        let response = http::ensure_success(response, "A2A").await?;
        let mut parser = SseParser::new();
        let mut stream = response.bytes_stream();
        loop {
            let next = stream.next();
            tokio::pin!(next);
            let chunk = match &cancel {
                Some(flag) => tokio::select! {
                    chunk = &mut next => chunk,
                    _ = flag.wait() => return Ok(()),
                },
                None => next.await,
            };
            let Some(chunk) = chunk else { break };
            let bytes = chunk.map_err(|err| http::transport(err, "SSE stream"))?;
            for data in parser.feed(&String::from_utf8_lossy(&bytes)) {
                if let Some(frame) = parse_sse_frame(&data).transpose() {
                    on_frame(frame);
                }
            }
        }
        for data in parser.flush() {
            if let Some(frame) = parse_sse_frame(&data).transpose() {
                on_frame(frame);
            }
        }
        Ok(())
    }

    pub async fn send_text(
        &self,
        text: &str,
        context_id: Option<&str>,
        task_id: Option<&str>,
        metadata: &TurnMetadata,
        mut on_event: impl FnMut(PromptEvent),
        cancel: Option<CancelFlag>,
    ) -> CoreResult<()> {
        let body = build_send_text_body(text, context_id, task_id, metadata)?;
        self.post_streaming(&body, |frame| frame_events(frame, &mut on_event), cancel)
            .await
    }

    /// Коммит результатов волны: продолжение хода стримится в `on_event`.
    pub async fn send_tool_results(
        &self,
        context_id: &str,
        lease: &ClientToolLeasePayload,
        results: &[ClientToolResultItem],
        metadata: &TurnMetadata,
        mut on_event: impl FnMut(PromptEvent),
        cancel: Option<CancelFlag>,
    ) -> CoreResult<()> {
        let body = build_client_tool_results_body(context_id, lease, results, metadata)?;
        self.post_streaming(&body, |frame| frame_events(frame, &mut on_event), cancel)
            .await
    }

    /// Разговоры пользователя у этого агента: (task_id, context_id, state, timestamp).
    pub async fn list_tasks(
        &self,
        page_size: u32,
        page_token: Option<&str>,
    ) -> CoreResult<Vec<(String, String, String, Option<String>)>> {
        let mut params = serde_json::json!({ "pageSize": page_size });
        if let Some(token) = page_token {
            params["pageToken"] = serde_json::Value::String(token.to_string());
        }
        let result = self.rpc("ListTasks", params).await?;
        let tasks = result
            .get("tasks")
            .and_then(serde_json::Value::as_array)
            .ok_or_else(|| CoreError::MalformedResponse {
                operation: "ListTasks".into(),
                detail: "result without tasks".into(),
            })?;
        tasks
            .iter()
            .map(|task| {
                Ok((
                    required_str(task, "id", "ListTasks task")?,
                    required_str(task, "contextId", "ListTasks task")?,
                    status_state(task).ok_or_else(|| CoreError::MalformedResponse {
                        operation: "ListTasks".into(),
                        detail: "task without status.state".into(),
                    })?,
                    task.get("status")
                        .and_then(|status| optional_str(status, "timestamp")),
                ))
            })
            .collect()
    }

    /// Сообщения всех ходов контекста в хронологическом порядке и ID последней задачи.
    pub async fn context_history(&self, context_id: &str) -> CoreResult<ContextHistory> {
        const HISTORY_PER_TASK: u32 = 200;
        const PAGE_SIZE: u32 = 100;
        let mut stitched: Vec<(String, String)> = Vec::new();
        let mut last_task_id: Option<String> = None;
        let mut input_required = false;
        let mut seen_tokens = std::collections::HashSet::new();
        let mut page_token: Option<String> = None;
        loop {
            let mut params = serde_json::json!({
                "contextId": context_id,
                "pageSize": PAGE_SIZE,
                "historyLength": HISTORY_PER_TASK,
            });
            if let Some(token) = page_token.as_deref() {
                params["pageToken"] = serde_json::Value::String(token.to_string());
            }
            let result = self.rpc("ListTasks", params).await?;
            let tasks = result
                .get("tasks")
                .and_then(serde_json::Value::as_array)
                .ok_or_else(|| CoreError::MalformedResponse {
                    operation: "ListTasks".into(),
                    detail: "result without tasks".into(),
                })?;
            for task in tasks {
                last_task_id = Some(required_str(task, "id", "ListTasks task")?);
                input_required = status_state(task).as_deref() == Some("input-required");
                if required_str(task, "contextId", "ListTasks task")? != context_id {
                    return Err(CoreError::MalformedResponse {
                        operation: "ListTasks".into(),
                        detail: "task belongs to another context".into(),
                    });
                }
                if let Some(messages) = task.get("history").and_then(serde_json::Value::as_array) {
                    for message in messages {
                        if let Some(text) = extract_text(message.get("parts")) {
                            stitched
                                .push((required_str(message, "role", "ListTasks message")?, text));
                        }
                    }
                }
            }
            let next = result
                .get("nextPageToken")
                .and_then(serde_json::Value::as_str)
                .unwrap_or("");
            if next.is_empty() {
                break;
            }
            if !seen_tokens.insert(next.to_string()) {
                return Err(CoreError::MalformedResponse {
                    operation: "ListTasks".into(),
                    detail: "repeated nextPageToken".into(),
                });
            }
            page_token = Some(next.to_string());
        }
        Ok(ContextHistory {
            task_id: last_task_id,
            input_required,
            messages: stitched,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::contract::ClientToolOutcome;

    #[test]
    fn flow_pages_follow_visible_offsets_and_stop_on_short_page() {
        let page = |offset, ids: &[&str]| {
            serde_json::from_value::<FlowPage>(serde_json::json!({
                "items": ids.iter().map(|id| serde_json::json!({"flow_id": id, "name": id})).collect::<Vec<_>>(),
                "offset": offset, "limit": 2, "total": 8
            })).unwrap()
        };
        let mut flows = Vec::new();
        assert!(page(0, &["a", "b"]).append_to(&mut flows).unwrap());
        assert!(page(0, &["a", "b"]).append_to(&mut flows).is_err());
        assert!(!page(2, &["c"]).append_to(&mut flows).unwrap());
        assert_eq!(
            flows
                .iter()
                .map(|flow| flow.flow_id.as_str())
                .collect::<Vec<_>>(),
            ["a", "b", "c"]
        );
    }

    #[test]
    fn project_scope_requires_explicit_null() {
        use serde_json::json;
        assert!(parse_claim(json!({"granted":true})).is_err());
        assert!(parse_claim(json!({"granted":true, "project_id":" "})).is_err());
        assert!(parse_claim(json!({"granted":false})).is_ok());
        assert_eq!(
            parse_claim(json!({"granted":true, "project_id":null}))
                .unwrap()
                .project_id,
            None
        );
        assert_eq!(
            parse_claim(json!({"granted":true, "project_id":"garden"}))
                .unwrap()
                .project_id
                .as_deref(),
            Some("garden")
        );
    }

    fn test_client(conn: PlatformConnection, flow_id: &str) -> A2aClient {
        let http = reqwest::Client::builder().no_proxy().build().unwrap();
        PlatformApi::with_http_client(conn, http).a2a(flow_id)
    }

    async fn send(
        client: &A2aClient,
        text: &str,
        on_event: impl FnMut(PromptEvent),
    ) -> CoreResult<()> {
        client
            .send_text(text, None, None, &TurnMetadata::default(), on_event, None)
            .await
    }

    #[test]
    fn sse_parser_frames_chunks_comments_and_tail() {
        let mut parser = SseParser::new();
        assert!(parser.feed("data: {\"a\"").is_empty());
        assert_eq!(parser.feed(":1}\n\n"), vec!["{\"a\":1}".to_string()]);
        assert_eq!(
            parser.feed(": keep-alive\r\ndata: line1\r\ndata: line2\r\n\r\ndata: two\n\n"),
            vec!["line1\nline2".to_string(), "two".to_string()]
        );
        assert!(parser.feed("data: tail").is_empty());
        assert_eq!(parser.flush(), vec!["tail".to_string()]);
        assert!(parser.flush().is_empty());
    }

    #[test]
    fn unwrap_frames_by_kind() {
        let task = serde_json::json!({"task": {"id": "t-1", "contextId": "ctx-1", "status": {"state": "working"}}});
        assert_eq!(
            unwrap_frame(&task).unwrap(),
            Some(A2aFrame::Task {
                task_id: "t-1".into(),
                context_id: Some("ctx-1".into()),
                state: Some("working".into()),
            })
        );
        let status = serde_json::json!({"statusUpdate": {"taskId": "t-1", "final": true,
            "status": {"state": "completed", "message": {"parts": [{"text": "done"}]}}}});
        match unwrap_frame(&status).unwrap() {
            Some(A2aFrame::StatusUpdate { text, is_final, .. }) => {
                assert_eq!(text.as_deref(), Some("done"));
                assert!(is_final);
            }
            other => panic!("unexpected {other:?}"),
        }
        let artifact = serde_json::json!({"artifactUpdate": {"taskId": "t-1",
            "artifact": {"parts": [{"text": "A"}, {"text": "B"}]}}});
        match unwrap_frame(&artifact).unwrap() {
            Some(A2aFrame::ArtifactUpdate { text, .. }) => assert_eq!(text.as_deref(), Some("AB")),
            other => panic!("unexpected {other:?}"),
        }
        assert_eq!(
            unwrap_frame(&serde_json::json!({"unrelated": true})).unwrap(),
            None
        );
        assert!(unwrap_frame(&serde_json::json!({"statusUpdate": {"status": {}}})).is_err());
    }

    #[test]
    fn rpc_errors_and_states() {
        let err =
            parse_sse_frame("{\"jsonrpc\":\"2.0\",\"error\":{\"message\":\"boom\"}}").unwrap_err();
        assert!(
            matches!(&err, CoreError::RpcError { detail, .. } if detail.contains("boom")),
            "{err}"
        );
        assert!(parse_sse_frame("{not json").is_err());
        assert!(is_terminal_state("completed") && !is_terminal_state("working"));
        assert!(is_interrupted_state("input-required"));
    }

    #[test]
    fn send_text_body_carries_turn_metadata() {
        let metadata = TurnMetadata {
            llm_selection: Some(LLMSelection {
                provider: "linnex_llm".into(),
                model: "auto".into(),
            }),
            device_name: Some("Linnex Agent · macos · box".into()),
        };
        let body = build_send_text_body("hello", Some("ctx-1"), Some(""), &metadata).unwrap();
        assert_eq!(body["method"], "SendStreamingMessage");
        let message = &body["params"]["message"];
        assert_eq!(message["parts"][0]["text"], "hello");
        assert_eq!(message["contextId"], "ctx-1");
        assert!(message.get("taskId").is_none());
        assert_eq!(body["params"]["metadata"]["llm_selection"]["model"], "auto");
        assert_eq!(
            body["params"]["metadata"]["device_name"],
            "Linnex Agent · macos · box"
        );
        let plain = build_send_text_body("hi", None, None, &TurnMetadata::default()).unwrap();
        assert!(plain["params"].get("metadata").is_none());
    }

    #[test]
    fn tool_results_body_uses_contract() {
        let results = vec![ClientToolResultItem {
            tool_call_id: "tc-1".into(),
            outcome: ClientToolOutcome::Rejected,
            output: String::new(),
            files: vec![],
        }];
        let lease = ClientToolLeasePayload::new("t-1", "laptop");
        let body =
            build_client_tool_results_body("ctx-1", &lease, &results, &TurnMetadata::default())
                .unwrap();
        // Подхват Web не превращает следующую волну в задачу IDE.
        assert!(body["params"].get("metadata").is_none());
        assert_eq!(
            body["params"]["message"]["parts"][0]["data"]["lease"],
            serde_json::to_value(&lease).unwrap()
        );
        let part = &body["params"]["message"]["parts"][0];
        assert_eq!(part["mediaType"], CLIENT_TOOL_RESULTS_MEDIA_TYPE);
        assert_eq!(part["data"]["results"][0]["outcome"], "rejected");
        assert_eq!(body["params"]["message"]["taskId"], "t-1");
    }

    #[test]
    fn url_joining_normalizes_slashes() {
        let conn = PlatformConnection::new("https://example.com/", "key");
        assert_eq!(conn.url("/api/flows"), "https://example.com/api/flows");
    }

    fn mock_sse_body() -> String {
        [
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"t-1","contextId":"ctx-1","status":{"state":"working"}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"t-1","contextId":"ctx-1","artifact":{"parts":[{"text":"Привет, "}]}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"t-1","contextId":"ctx-1","artifact":{"parts":[{"text":"мир!"}]}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"t-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
        ]
        .iter()
        .map(|frame| format!("data: {frame}\n\n"))
        .collect()
    }

    /// Mock-платформа: одно соединение, ответ отдаётся кусками по 7 байт (худшая фрагментация TCP).
    async fn spawn_mock(
        status: &'static str,
        body: String,
    ) -> (u16, tokio::task::JoinHandle<String>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let task = tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut request = vec![0u8; 65536];
            let read = socket.read(&mut request).await.unwrap();
            let head = format!(
                "HTTP/1.1 {status}\r\ncontent-type: text/event-stream\r\ncontent-length: {}\r\nconnection: close\r\n\r\n",
                body.len()
            );
            socket.write_all(head.as_bytes()).await.unwrap();
            for chunk in body.as_bytes().chunks(7) {
                socket.write_all(chunk).await.unwrap();
            }
            socket.shutdown().await.unwrap();
            String::from_utf8_lossy(&request[..read]).to_string()
        });
        (port, task)
    }

    #[tokio::test]
    async fn streaming_roundtrip_against_mock_platform() {
        let (port, server) = spawn_mock("200 OK", mock_sse_body()).await;
        let client = test_client(
            PlatformConnection::new(format!("http://127.0.0.1:{port}"), "k"),
            "flow-1",
        );
        let mut events = Vec::new();
        send(&client, "ping", |event| events.push(event))
            .await
            .unwrap();
        let request = server.await.unwrap();
        assert!(request.contains("SendStreamingMessage") && request.contains("ping"));
        assert!(events.contains(&PromptEvent::Text("Привет, ".into())));
        assert!(events.contains(&PromptEvent::Text("мир!".into())));
        assert!(events.contains(&PromptEvent::Finished("completed".into())));
        assert!(events
            .iter()
            .any(|event| matches!(event, PromptEvent::ContextBound { .. })));
    }

    #[tokio::test]
    async fn http_error_surfaces_status_and_body() {
        let (port, server) = spawn_mock("403 Forbidden", "forbidden".into()).await;
        let client = test_client(
            PlatformConnection::new(format!("http://127.0.0.1:{port}"), "k"),
            "flow-1",
        );
        let err = send(&client, "ping", |_| {}).await.unwrap_err();
        assert!(
            matches!(&err, CoreError::HttpStatus { status: 403, body, .. } if body.contains("forbidden")),
            "{err}"
        );
        server.await.unwrap();
    }

    #[tokio::test]
    async fn unreachable_host_is_err_not_panic() {
        let client = test_client(PlatformConnection::new("http://127.0.0.1:1", "k"), "flow-1");
        assert!(send(&client, "x", |_| {}).await.is_err());
    }
}
