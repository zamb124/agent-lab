//! Клиент платформы: A2A JSON-RPC + SSE-стриминг, client-tools dispatch, discovery агентов.
//!
//! Контракт единый для всех поверхностей (компаньон/CLI) — поверхности не ходят
//! в платформу напрямую. Wire-формат зеркалит lib/a2a/a2a-codec.ts веб-клиента:
//! SendStreamingMessage → SSE-кадры statusUpdate/artifactUpdate/task/message.

use serde::{Deserialize, Serialize};

use crate::dispatch::LocalToolResultWire;

/// Media-type data-парта с результатами клиентских инструментов (core/a2a/client_tools.py).
pub const CLIENT_TOOL_RESULTS_MEDIA_TYPE: &str = "application/vnd.platform.client-tool-results+json";

/// Базовая конфигурация подключения к платформе.
#[derive(Debug, Clone, Serialize, Deserialize)]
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

    /// URL endpoint'а относительно хоста платформы.
    pub fn url(&self, path: &str) -> String {
        format!("{}/{}", self.host, path.trim_start_matches('/'))
    }
}

// ---------- Wire-модели ----------

/// Агент (flow), доступный пользователю — для выбора в IDE (Lara по умолчанию).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FlowInfo {
    pub flow_id: String,
    pub name: String,
}

/// Один вызов клиентского инструмента из припаркованной волны.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClientToolPendingCall {
    pub tool_call_id: String,
    pub name: String,
    pub arguments: serde_json::Value,
}

/// Припаркованная client-tools волна — зеркало ClientToolPendingRecord сервера.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClientToolPendingRecord {
    pub task_id: String,
    pub context_id: String,
    pub session_id: String,
    pub flow_id: String,
    #[serde(default)]
    pub user_id: String,
    #[serde(default)]
    pub company_id: String,
    #[serde(default)]
    pub question: String,
    pub calls: Vec<ClientToolPendingCall>,
    #[serde(default)]
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClientToolPendingItem {
    pub record: ClientToolPendingRecord,
    #[serde(default)]
    pub claimed_by: Option<String>,
}

// ---------- A2A-кадры ----------

/// Разобранный кадр SSE-потока — поверхности реагируют по типу.
#[derive(Debug, Clone)]
pub enum A2aFrame {
    /// Снапшот задачи (первый кадр стрима обычно).
    Task {
        task_id: String,
        context_id: Option<String>,
        state: Option<String>,
    },
    /// Дельта статуса: state (working/input-required/completed/...) + текст сообщения.
    StatusUpdate {
        task_id: String,
        context_id: Option<String>,
        state: Option<String>,
        text: Option<String>,
        is_final: bool,
    },
    /// Артефакт с текстовыми чанками (основной носитель ответа LLM).
    /// name — имя артефакта (response/reasoning/tool_call:id/tool_result:id),
    /// data — data-part структурированных артефактов: носитель честного lifecycle
    /// серверных инструментов (вызов+результат) для видимости в IDE.
    ArtifactUpdate {
        task_id: String,
        context_id: Option<String>,
        text: Option<String>,
        name: Option<String>,
        data: Option<serde_json::Value>,
    },
    /// Сообщение агента (обычно финальное).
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

/// Терминальные и прерывные состояния задачи — зеркало constants.ts веб-клиента.
pub fn is_terminal_state(state: &str) -> bool {
    matches!(state, "completed" | "failed" | "canceled" | "rejected")
}

pub fn is_interrupted_state(state: &str) -> bool {
    matches!(state, "input-required" | "auth-required")
}

// ---------- Построение JSON-RPC тел ----------

fn protocol_id(prefix: &str) -> String {
    format!("{prefix}-{}", uuid::Uuid::new_v4())
}

/// Тело SendStreamingMessage с пользовательским текстом — зеркало buildSendMessageBody.
pub fn build_send_text_body(text: &str, context_id: Option<&str>, task_id: Option<&str>) -> serde_json::Value {
    let mut message = serde_json::json!({
        "messageId": protocol_id("message"),
        "role": "ROLE_USER",
        "parts": [{ "kind": "text", "text": text }],
    });
    if let Some(ctx) = context_id {
        if !ctx.is_empty() {
            message["contextId"] = serde_json::Value::String(ctx.to_string());
        }
    }
    if let Some(task) = task_id {
        if !task.is_empty() {
            message["taskId"] = serde_json::Value::String(task.to_string());
        }
    }
    serde_json::json!({
        "jsonrpc": "2.0",
        "id": protocol_id("rpc"),
        "method": "SendStreamingMessage",
        "params": { "message": message },
    })
}

/// Тело с результатами клиентских инструментов — зеркало buildClientToolResultsMessage.
pub fn build_client_tool_results_body(
    context_id: &str,
    task_id: &str,
    results: &[LocalToolResultWire],
) -> serde_json::Value {
    let items: Vec<serde_json::Value> = results
        .iter()
        .map(|r| {
            serde_json::json!({
                "tool_call_id": r.tool_call_id,
                "content": r.content,
                "is_error": r.is_error,
                "files": r.files,
            })
        })
        .collect();
    serde_json::json!({
        "jsonrpc": "2.0",
        "id": protocol_id("rpc"),
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "messageId": protocol_id("message"),
                "role": "ROLE_USER",
                "parts": [{
                    "data": { "results": items },
                    "mediaType": CLIENT_TOOL_RESULTS_MEDIA_TYPE,
                }],
                "contextId": context_id,
                "taskId": task_id,
            }
        },
    })
}

// ---------- Разбор кадров ----------

/// Извлечение текста из parts сообщения/артефакта: kind:text конкатенируется.
fn extract_text(parts: Option<&serde_json::Value>) -> Option<String> {
    let parts = parts?.as_array()?;
    let mut out = String::new();
    for part in parts {
        // text-парт: либо {kind:'text',text}, либо {text} без kind
        if let Some(text) = part.get("text").and_then(|v| v.as_str()) {
            out.push_str(text);
        }
    }
    if out.is_empty() {
        None
    } else {
        Some(out)
    }
}

/// Разбор result-поля JSON-RPC кадра в типизированный A2aFrame.
/// Зеркалит unwrapA2aStreamResult веб-клиента.
pub fn unwrap_frame(result: &serde_json::Value) -> Option<A2aFrame> {
    if let Some(task) = result.get("task") {
        return Some(A2aFrame::Task {
            task_id: task.get("id").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
            context_id: task
                .get("contextId")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            state: task
                .get("status")
                .and_then(|s| s.get("state"))
                .and_then(|v| v.as_str())
                .map(str::to_string),
        });
    }
    if let Some(su) = result.get("statusUpdate") {
        let message_text = su
            .get("status")
            .and_then(|s| s.get("message"))
            .and_then(|m| m.get("parts"))
            .pipe(|p| extract_text(p));
        return Some(A2aFrame::StatusUpdate {
            task_id: su.get("taskId").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
            context_id: su
                .get("contextId")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            state: su
                .get("status")
                .and_then(|s| s.get("state"))
                .and_then(|v| v.as_str())
                .map(str::to_string),
            text: message_text,
            is_final: su.get("final").and_then(|v| v.as_bool()).unwrap_or(false),
        });
    }
    if let Some(au) = result.get("artifactUpdate") {
        let text = au
            .get("artifact")
            .and_then(|a| a.get("parts"))
            .pipe(|p| extract_text(p));
        // data-part структурированных артефактов: tool_call/tool_result несут
        // {tool, args|result, tool_call_id} — канон emit_tool_call/emit_tool_result сервера.
        let data = au
            .get("artifact")
            .and_then(|a| a.get("parts"))
            .and_then(|p| p.as_array())
            .and_then(|arr| arr.iter().find_map(|part| part.get("data").cloned()));
        return Some(A2aFrame::ArtifactUpdate {
            task_id: au.get("taskId").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
            context_id: au
                .get("contextId")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            text,
            name: au
                .get("artifact")
                .and_then(|a| a.get("name"))
                .and_then(|v| v.as_str())
                .map(str::to_string),
            data,
        });
    }
    if let Some(msg) = result.get("message") {
        let text = msg.get("parts").pipe(|p| extract_text(p));
        return Some(A2aFrame::Message {
            context_id: msg
                .get("contextId")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            text,
        });
    }
    // Голый task-снапшот без обёртки (id + status на верхнем уровне).
    if result.get("id").and_then(|v| v.as_str()).is_some() && result.get("status").is_some() {
        return Some(A2aFrame::Task {
            task_id: result.get("id").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
            context_id: result
                .get("contextId")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            state: result
                .get("status")
                .and_then(|s| s.get("state"))
                .and_then(|v| v.as_str())
                .map(str::to_string),
        });
    }
    None
}

// маленький pipe-хелпер для читаемости цепочек Option
trait Pipe: Sized {
    fn pipe<R>(self, f: impl FnOnce(Self) -> R) -> R {
        f(self)
    }
}
impl<T> Pipe for T {}

// ---------- SSE-парсер ----------

/// Инкрементальный разбор SSE-потока: data-строки склеиваются, кадр закрывает пустая строка.
/// Комментарии (`:`) и поля event/id/retry игнорируются по спеке SSE.
#[derive(Default)]
pub struct SseParser {
    buffer: String,
    data_lines: Vec<String>,
}

impl SseParser {
    pub fn new() -> Self {
        Self::default()
    }

    /// Скармливает байты; возвращает завершённые data-кадры.
    pub fn feed(&mut self, chunk: &str) -> Vec<String> {
        self.buffer.push_str(chunk);
        let mut frames = Vec::new();
        while let Some(pos) = self.buffer.find('\n') {
            let line = self.buffer[..pos].trim_end_matches('\r').to_string();
            self.buffer.drain(..=pos);
            if line.is_empty() {
                if !self.data_lines.is_empty() {
                    frames.push(self.data_lines.join("\n"));
                    self.data_lines.clear();
                }
                continue;
            }
            if line.starts_with(':') {
                continue;
            }
            if let Some(data) = line.strip_prefix("data:") {
                self.data_lines.push(data.strip_prefix(' ').unwrap_or(data).to_string());
            }
        }
        frames
    }

    /// Хвост потока без финальной пустой строки — флушим на EOF.
    pub fn flush(&mut self) -> Vec<String> {
        let mut frames = Vec::new();
        if !self.buffer.trim().is_empty() {
            let line = self.buffer.trim_end_matches('\r').to_string();
            if let Some(data) = line.strip_prefix("data:") {
                self.data_lines.push(data.strip_prefix(' ').unwrap_or(data).to_string());
            }
            self.buffer.clear();
        }
        if !self.data_lines.is_empty() {
            frames.push(self.data_lines.join("\n"));
            self.data_lines.clear();
        }
        frames
    }
}

/// Разбор JSON-RPC кадра SSE: ошибка протокола — Err, иначе развёрнутый A2aFrame.
pub fn parse_sse_frame(data: &str) -> Result<Option<A2aFrame>, String> {
    let frame: serde_json::Value =
        serde_json::from_str(data).map_err(|e| format!("invalid JSON-RPC frame: {e}"))?;
    if let Some(error) = frame.get("error") {
        let msg = error
            .get("message")
            .and_then(|v| v.as_str())
            .unwrap_or("unknown RPC error");
        return Err(format!("RPC error: {msg}"));
    }
    let result = match frame.get("result") {
        Some(r) => r,
        None => return Ok(None),
    };
    Ok(unwrap_frame(result))
}

// ---------- Клиент ----------

pub struct A2aClient {
    conn: PlatformConnection,
    flow_id: String,
    http: reqwest::Client,
}

/// Событие живого промпта — поверхность стримит в IDE.
#[derive(Debug)]
pub enum PromptEvent {
    /// Текстовый чанк ответа агента.
    Text(String),
    /// Серверный вызов инструмента — artifact tool_call:{id} с полными args.
    /// Сырой факт стрима; перевод в протокольные обновления (Plan, tool visibility)
    /// — обязанность поверхности, не клиента.
    ServerToolCall {
        tool_call_id: String,
        name: String,
        arguments: serde_json::Value,
    },
    /// Серверный результат инструмента — artifact tool_result:{id}: честное
    /// завершение lifecycle, ноль эвристик тайминга.
    ServerToolResult {
        tool_call_id: String,
        name: String,
        result: serde_json::Value,
    },
    /// Привязка durable-контекста — поверхность запоминает для продолжения сессии.
    ContextBound { context_id: String, task_id: String },
    /// Смена состояния задачи (working, input-required, ...).
    StateChanged(String),
    /// Финал: терминальное состояние.
    Finished(String),
}

impl A2aClient {
    /// Продакшен-конструктор: env-proxy уважается — корпоративные сети требуют.
    pub fn new(conn: PlatformConnection, flow_id: impl Into<String>) -> Self {
        Self::with_http_client(conn, flow_id, reqwest::Client::new())
    }

    /// Полный контроль над HTTP-клиентом: тесты (no_proxy loopback) и тонкие конфигурации.
    pub fn with_http_client(conn: PlatformConnection, flow_id: impl Into<String>, http: reqwest::Client) -> Self {
        Self {
            conn,
            flow_id: flow_id.into(),
            http,
        }
    }

    fn a2a_url(&self) -> String {
        self.conn.url(&format!("flows/api/v1/{}", self.flow_id))
    }

    /// Единая серверная точка отмены платформы: tasks/cancel по A2A.
    /// Вызывается ВСЕГДА вместе с локальным fast-path — отмена должна остановить
    /// серверное исполнение (LLM-стрим, волну тулов, remote-детей), а не только
    /// отображение в IDE. Fire-and-forget: поверхность не блокируется на сети.
    pub async fn cancel_task(&self, task_id: &str) -> Result<(), String> {
        let body = serde_json::json!({
            "jsonrpc": "2.0",
            "id": protocol_id("rpc"),
            "method": "CancelTask",
            "params": { "id": task_id },
        });
        let response = self
            .http
            .post(self.a2a_url())
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .header("Content-Type", "application/json")
            .json(&body)
            .send()
            .await
            .map_err(|e| format!("CancelTask request failed: {e:?}"))?;
        if !response.status().is_success() {
            let status = response.status();
            let text = response.text().await.unwrap_or_default();
            return Err(format!("CancelTask HTTP {status}: {text}"));
        }
        Ok(())
    }

    /// POST тела с SSE-стримингом: callback получает кадры по мере прихода.
    /// Возвращает ошибку транспорта/протокола. Обработчик sync — поверхность
    /// сама решает threading (ACP однопоточный по дизайну протокола).
    pub async fn post_streaming(
        &self,
        body: &serde_json::Value,
        mut on_frame: impl FnMut(Result<A2aFrame, String>),
    ) -> Result<(), String> {
        self.post_streaming_cancellable(body, &mut on_frame, None).await
    }

    /// Стриминг с кооперативной отменой READ-фазы. Инвариант доставки: send-фаза
    /// завершается всегда — по HTTP-семантике сервер прочитал тело POST до того,
    /// как вернуть заголовки ответа, поэтому после успешного send() коммит дураблен
    /// на платформе, а отмена прерывает лишь отображение потока, никогда — доставку.
    pub async fn post_streaming_cancellable(
        &self,
        body: &serde_json::Value,
        mut on_frame: impl FnMut(Result<A2aFrame, String>),
        cancel: Option<std::rc::Rc<std::cell::Cell<bool>>>,
    ) -> Result<(), String> {
        use futures_util::StreamExt;
        let response = self
            .http
            .post(self.a2a_url())
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .header("Content-Type", "application/json")
            .header("Accept", "text/event-stream")
            .json(body)
            .send()
            .await
            .map_err(|e| format!("A2A request failed: {e:?}"))?;
        if !response.status().is_success() {
            let status = response.status();
            let text = response.text().await.unwrap_or_default();
            return Err(format!("A2A HTTP {status}: {text}"));
        }
        let mut parser = SseParser::new();
        let mut stream = response.bytes_stream();
        loop {
            // Чтение чанка гоняется с флагом отмены: брошенный bytes-stream лишь
            // закрывает тело ответа — безопасно в любой точке, в отличие от send-фазы.
            let chunk = {
                let next = stream.next();
                tokio::pin!(next);
                match &cancel {
                    Some(flag) => {
                        tokio::select! {
                            c = &mut next => c,
                            _ = wait_cancel_flag(flag.clone()) => break,
                        }
                    }
                    None => next.await,
                }
            };
            let Some(chunk) = chunk else { break };
            let bytes = chunk.map_err(|e| format!("SSE stream error: {e}"))?;
            let text = String::from_utf8_lossy(&bytes);
            for data in parser.feed(&text) {
                match parse_sse_frame(&data) {
                    Ok(Some(frame)) => on_frame(Ok(frame)),
                    Ok(None) => {}
                    Err(err) => on_frame(Err(err)),
                }
            }
        }
        Ok(())
    }

    /// Отправка пользовательского текста со стримингом событий промпта.
    pub async fn send_text(
        &self,
        text: &str,
        context_id: Option<&str>,
        task_id: Option<&str>,
        on_event: impl FnMut(PromptEvent),
    ) -> Result<(), String> {
        self.send_text_cancellable(text, context_id, task_id, on_event, None).await
    }

    /// Cancellable-вариант: отмена прерывает чтение потока генерации.
    pub async fn send_text_cancellable(
        &self,
        text: &str,
        context_id: Option<&str>,
        task_id: Option<&str>,
        mut on_event: impl FnMut(PromptEvent),
        cancel: Option<std::rc::Rc<std::cell::Cell<bool>>>,
    ) -> Result<(), String> {
        let body = build_send_text_body(text, context_id, task_id);
        let mut last_state = String::new();
        self.post_streaming_cancellable(&body, |frame| {
            let frame = match frame {
                Ok(f) => f,
                Err(err) => {
                    on_event(PromptEvent::StateChanged(format!("error: {err}")));
                    return;
                }
            };
            if let (Some(ctx), Some(task)) = (frame.context_id(), frame.task_id()) {
                if !ctx.is_empty() && !task.is_empty() {
                    on_event(PromptEvent::ContextBound {
                        context_id: ctx.to_string(),
                        task_id: task.to_string(),
                    });
                }
            }
            if let A2aFrame::ArtifactUpdate { name: Some(an), data: Some(d), .. } = &frame {
                // Канон сервера: artifact name tool_call:{id}/tool_result:{id} — единый
                // честный канал lifecycle инструментов, ноль эвристик.
                if let Some(id) = an.strip_prefix("tool_call:") {
                    on_event(PromptEvent::ServerToolCall {
                        tool_call_id: id.to_string(),
                        name: d.get("tool").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
                        arguments: d.get("args").cloned().unwrap_or(serde_json::Value::Null),
                    });
                } else if let Some(id) = an.strip_prefix("tool_result:") {
                    on_event(PromptEvent::ServerToolResult {
                        tool_call_id: id.to_string(),
                        name: d.get("tool").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
                        result: d.get("result").cloned().unwrap_or(serde_json::Value::Null),
                    });
                }
            }
            match &frame {
                A2aFrame::ArtifactUpdate { text: Some(t), .. } => on_event(PromptEvent::Text(t.clone())),
                A2aFrame::Message { text: Some(t), .. } => on_event(PromptEvent::Text(t.clone())),
                A2aFrame::StatusUpdate { state: Some(s), text, .. } => {
                    if let Some(t) = text {
                        on_event(PromptEvent::Text(t.clone()));
                    }
                    last_state = s.clone();
                    if is_terminal_state(s) {
                        on_event(PromptEvent::Finished(s.clone()));
                    } else {
                        on_event(PromptEvent::StateChanged(s.clone()));
                    }
                }
                A2aFrame::Task { state: Some(s), .. } => {
                    last_state = s.clone();
                    on_event(PromptEvent::StateChanged(s.clone()));
                }
                _ => {}
            }
        }, cancel)
        .await
    }

    /// Discovery агентов компании — для выбора в IDE (Lara по умолчанию).
    /// A2A-native ListTasks: каталог разговоров пользователя строго в протоколе —
    /// ноль REST-обходов. Сервер скоупит по владельцу из токена (приватность по
    /// построению) и по flow из URL — разговоры перечисляются per-agent, что точно
    /// соответствует модели сессий IDE. Возвращает (task_id, context_id, state, timestamp).
    pub async fn list_tasks(
        &self,
        page_size: u32,
        page_token: Option<&str>,
    ) -> Result<Vec<(String, String, String, Option<String>)>, String> {
        let mut params = serde_json::json!({ "pageSize": page_size });
        if let Some(token) = page_token {
            params["pageToken"] = serde_json::Value::String(token.to_string());
        }
        let body = serde_json::json!({
            "jsonrpc": "2.0",
            "id": protocol_id("rpc"),
            "method": "ListTasks",
            "params": params,
        });
        let response = self
            .http
            .post(self.a2a_url())
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .header("Content-Type", "application/json")
            .json(&body)
            .send()
            .await
            .map_err(|e| format!("ListTasks request failed: {e:?}"))?;
        if !response.status().is_success() {
            let status = response.status();
            let text = response.text().await.unwrap_or_default();
            return Err(format!("ListTasks HTTP {status}: {text}"));
        }
        let body: serde_json::Value = response
            .json()
            .await
            .map_err(|e| format!("ListTasks parse failed: {e:?}"))?;
        if let Some(error) = body.get("error") {
            return Err(format!("ListTasks rpc error: {error}"));
        }
        let result = body.get("result").cloned().unwrap_or(serde_json::Value::Null);
        let mut out = Vec::new();
        // ListTasksResponse: поле tasks — массив Task-объектов протокола.
        let tasks = result
            .get("tasks")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        for task in tasks {
            let task_id = task.get("id").and_then(|v| v.as_str()).unwrap_or_default().to_string();
            let context_id = task
                .get("contextId")
                .or_else(|| task.get("context_id"))
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            let status = task.get("status").cloned().unwrap_or(serde_json::Value::Null);
            let state = status
                .get("state")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            let timestamp = status
                .get("timestamp")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string());
            if !task_id.is_empty() {
                out.push((task_id, context_id, state, timestamp));
            }
        }
        Ok(out)
    }

    /// GetTask по A2A: id может быть и task_id, и context_id — серверный контракт
    /// резолвит контекст в последний task. Источник replay истории для session/load.
    /// Возвращает (task_id, context_id, история сообщений role+text по порядку).
    pub async fn get_task_history(
        &self,
        task_or_context_id: &str,
    ) -> Result<(String, String, Vec<(String, String)>), String> {
        let body = serde_json::json!({
            "jsonrpc": "2.0",
            "id": protocol_id("rpc"),
            "method": "GetTask",
            "params": { "id": task_or_context_id },
        });
        let response = self
            .http
            .post(self.a2a_url())
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .header("Content-Type", "application/json")
            .json(&body)
            .send()
            .await
            .map_err(|e| format!("GetTask request failed: {e:?}"))?;
        if !response.status().is_success() {
            let status = response.status();
            let text = response.text().await.unwrap_or_default();
            return Err(format!("GetTask HTTP {status}: {text}"));
        }
        let body: serde_json::Value = response
            .json()
            .await
            .map_err(|e| format!("GetTask parse failed: {e:?}"))?;
        if let Some(error) = body.get("error") {
            return Err(format!("GetTask rpc error: {error}"));
        }
        let result = body.get("result").cloned().unwrap_or(serde_json::Value::Null);
        let task_id = result
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let context_id = result
            .get("contextId")
            .or_else(|| result.get("context_id"))
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let mut history = Vec::new();
        if let Some(messages) = result.get("history").and_then(|v| v.as_array()) {
            for message in messages {
                let role = message
                    .get("role")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default()
                    .to_string();
                if let Some(text) = extract_text(message.get("parts")) {
                    history.push((role, text));
                }
            }
        }
        Ok((task_id, context_id, history))
    }

    /// Канонический REST-mirror GET: платформа даёт HTTP-зеркало каждой команды
    /// именно для SDK/CLI/интеграций — desktop-клиент этот класс потребителя.
    /// Единая точка: auth, ошибки, разбор — ноль дублирования в доменных методах.
    async fn rest_get(&self, path: &str) -> Result<serde_json::Value, String> {
        let response = self
            .http
            .get(self.conn.url(path))
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .send()
            .await
            .map_err(|e| format!("GET {path} failed: {e}"))?;
        if !response.status().is_success() {
            return Err(format!("GET {path} HTTP {}", response.status()));
        }
        response.json().await.map_err(|e| format!("GET {path} bad payload: {e}"))
    }

    /// REST-mirror POST — тот же payload что WS-команда по канону платформы.
    async fn rest_post(&self, path: &str, body: serde_json::Value) -> Result<serde_json::Value, String> {
        let response = self
            .http
            .post(self.conn.url(path))
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .json(&body)
            .send()
            .await
            .map_err(|e| format!("POST {path} failed: {e}"))?;
        if !response.status().is_success() {
            return Err(format!("POST {path} HTTP {}", response.status()));
        }
        response.json().await.map_err(|e| format!("POST {path} bad payload: {e}"))
    }

    /// Открытые задачи пользователя — worktracker REST-mirror (канон CLI-доступа).
    /// exclude_terminal: завершённые не показываем — список рабочий, не архив.
    pub async fn list_work_items(&self, limit: usize) -> Result<Vec<serde_json::Value>, String> {
        let payload = self
            .rest_get(&format!("worktracker/api/v1/work-items?limit={limit}&exclude_terminal=true"))
            .await?;
        Ok(payload
            .get("items")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default())
    }

    /// Создание задачи — WorkItemCreateRequest канона: title обязателен, остальное default.
    pub async fn create_work_item(&self, title: &str) -> Result<serde_json::Value, String> {
        self.rest_post(
            "worktracker/api/v1/work-items",
            serde_json::json!({"title": title}),
        )
        .await
    }

    /// Последние документы пользователя — office REST-mirror, сортировка updated_at desc каноном.
    pub async fn list_documents(&self) -> Result<Vec<serde_json::Value>, String> {
        let payload = self.rest_get("office/api/v1/documents").await?;
        // OfficeDocumentListResponse: items или documents — оба ключа встречаются в каноне ответов списков.
        Ok(payload
            .get("items")
            .or_else(|| payload.get("documents"))
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default())
    }

    pub async fn list_flows(&self) -> Result<Vec<FlowInfo>, String> {
        let payload = self.rest_get("flows/api/v1/flows?limit=200").await?;
        let items = payload
            .get("items")
            .or_else(|| payload.get("flows"))
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let mut flows = Vec::new();
        for item in items {
            let flow_id = item.get("flow_id").and_then(|v| v.as_str()).unwrap_or_default();
            if flow_id.is_empty() {
                continue;
            }
            let name = item
                .get("name")
                .and_then(|v| v.as_str())
                .unwrap_or(flow_id)
                .to_string();
            flows.push(FlowInfo {
                flow_id: flow_id.to_string(),
                name,
            });
        }
        Ok(flows)
    }

    // ---------- client-tools dispatch ----------

    pub async fn client_tools_pending(&self) -> Result<Vec<ClientToolPendingItem>, String> {
        let payload = self.rest_get("flows/api/v1/client-tools/pending").await?;
        let items = payload
            .get("items")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let mut out = Vec::new();
        for item in items {
            match serde_json::from_value::<ClientToolPendingItem>(item) {
                Ok(parsed) => out.push(parsed),
                Err(err) => tracing::warn!("skipping malformed pending item: {err}"),
            }
        }
        Ok(out)
    }

    pub async fn client_tools_claim(&self, task_id: &str, device: &str) -> Result<bool, String> {
        let response = self
            .http
            .post(self.conn.url("flows/api/v1/client-tools/claim"))
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .json(&serde_json::json!({ "task_id": task_id, "device_name": device }))
            .send()
            .await
            .map_err(|e| format!("claim request failed: {e}"))?;
        if !response.status().is_success() {
            return Err(format!("claim HTTP {}", response.status()));
        }
        let payload: serde_json::Value = response.json().await.map_err(|e| e.to_string())?;
        Ok(payload
            .get("granted")
            .and_then(|v| v.as_bool())
            .unwrap_or(false))
    }

    pub async fn client_tools_release(&self, task_id: &str, device: &str) -> Result<(), String> {
        self.http
            .post(self.conn.url("flows/api/v1/client-tools/release"))
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .json(&serde_json::json!({ "task_id": task_id, "device_name": device }))
            .send()
            .await
            .map_err(|e| format!("release request failed: {e}"))?;
        Ok(())
    }

    /// Коммит результатов клиентских инструментов — resume волны в durable runtime.
    /// Ответ стримится молча: поверхности, которым нужен стрим resume, зовут
    /// send_tool_results_streaming.
    pub async fn send_tool_results(
        &self,
        context_id: &str,
        task_id: &str,
        results: &[LocalToolResultWire],
    ) -> Result<(), String> {
        self.send_tool_results_streaming(context_id, task_id, results, |_| {}).await
    }

    /// Коммит результатов со стримингом событий продолжения волны — поверхность
    /// показывает ответ агента после исполнения инструментов вживую.
    pub async fn send_tool_results_streaming(
        &self,
        context_id: &str,
        task_id: &str,
        results: &[LocalToolResultWire],
        on_event: impl FnMut(PromptEvent),
    ) -> Result<(), String> {
        self.send_tool_results_streaming_cancellable(context_id, task_id, results, on_event, None)
            .await
    }

    /// Cancellable-вариант коммита: send-фаза дурабельна всегда (инвариант
    /// once-claimed-always-committed), отмена прерывает лишь чтение потока ответа.
    pub async fn send_tool_results_streaming_cancellable(
        &self,
        context_id: &str,
        task_id: &str,
        results: &[LocalToolResultWire],
        mut on_event: impl FnMut(PromptEvent),
        cancel: Option<std::rc::Rc<std::cell::Cell<bool>>>,
    ) -> Result<(), String> {
        let body = build_client_tool_results_body(context_id, task_id, results);
        self.post_streaming_cancellable(&body, |frame| {
            let frame = match frame {
                Ok(f) => f,
                Err(err) => {
                    on_event(PromptEvent::StateChanged(format!("error: {err}")));
                    return;
                }
            };
            if let (Some(ctx), Some(task)) = (frame.context_id(), frame.task_id()) {
                if !ctx.is_empty() && !task.is_empty() {
                    on_event(PromptEvent::ContextBound {
                        context_id: ctx.to_string(),
                        task_id: task.to_string(),
                    });
                }
            }
            if let A2aFrame::ArtifactUpdate { name: Some(an), data: Some(d), .. } = &frame {
                // Канон сервера: artifact name tool_call:{id}/tool_result:{id} — единый
                // честный канал lifecycle инструментов, ноль эвристик.
                if let Some(id) = an.strip_prefix("tool_call:") {
                    on_event(PromptEvent::ServerToolCall {
                        tool_call_id: id.to_string(),
                        name: d.get("tool").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
                        arguments: d.get("args").cloned().unwrap_or(serde_json::Value::Null),
                    });
                } else if let Some(id) = an.strip_prefix("tool_result:") {
                    on_event(PromptEvent::ServerToolResult {
                        tool_call_id: id.to_string(),
                        name: d.get("tool").and_then(|v| v.as_str()).unwrap_or_default().to_string(),
                        result: d.get("result").cloned().unwrap_or(serde_json::Value::Null),
                    });
                }
            }
            match &frame {
                A2aFrame::ArtifactUpdate { text: Some(t), .. } => on_event(PromptEvent::Text(t.clone())),
                A2aFrame::Message { text: Some(t), .. } => on_event(PromptEvent::Text(t.clone())),
                A2aFrame::StatusUpdate { state: Some(s), text, .. } => {
                    if let Some(t) = text {
                        on_event(PromptEvent::Text(t.clone()));
                    }
                    if is_terminal_state(s) {
                        on_event(PromptEvent::Finished(s.clone()));
                    } else {
                        on_event(PromptEvent::StateChanged(s.clone()));
                    }
                }
                A2aFrame::Task { state: Some(s), .. } => on_event(PromptEvent::StateChanged(s.clone())),
                _ => {}
            }
        }, cancel)
        .await
    }
}

/// Кооперативное ожидание флага отмены в core: опрос каждые 30мс — для read-фаз
/// SSE-потоков; send-фазы никогда не прерываются (инвариант доставки).
async fn wait_cancel_flag(flag: std::rc::Rc<std::cell::Cell<bool>>) {
    while !flag.get() {
        tokio::time::sleep(std::time::Duration::from_millis(30)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// loopback-совместимый клиент: machine-wide HTTP_PROXY не должен уводить локальные коннекты.
    fn test_client(conn: PlatformConnection, flow_id: &str) -> A2aClient {
        let http = reqwest::Client::builder().no_proxy().build().unwrap();
        A2aClient::with_http_client(conn, flow_id, http)
    }

    // ---------- SseParser ----------

    #[test]
    fn sse_parser_single_frame() {
        let mut p = SseParser::new();
        let frames = p.feed("data: {\"a\":1}\n\n");
        assert_eq!(frames, vec!["{\"a\":1}".to_string()]);
    }

    #[test]
    fn sse_parser_frame_split_across_chunks() {
        let mut p = SseParser::new();
        assert!(p.feed("data: {\"a\"").is_empty());
        assert!(p.feed(":1}\n").is_empty());
        let frames = p.feed("\n");
        assert_eq!(frames, vec!["{\"a\":1}".to_string()]);
    }

    #[test]
    fn sse_parser_multiline_data_joined() {
        let mut p = SseParser::new();
        let frames = p.feed("data: line1\ndata: line2\n\n");
        assert_eq!(frames, vec!["line1\nline2".to_string()]);
    }

    #[test]
    fn sse_parser_crlf_and_comments() {
        let mut p = SseParser::new();
        let frames = p.feed(": keep-alive\r\ndata: x\r\n\r\n");
        assert_eq!(frames, vec!["x".to_string()]);
    }

    #[test]
    fn sse_parser_multiple_frames_one_chunk() {
        let mut p = SseParser::new();
        let frames = p.feed("data: one\n\ndata: two\n\n");
        assert_eq!(frames, vec!["one".to_string(), "two".to_string()]);
    }

    #[test]
    fn sse_parser_flush_on_eof_without_trailing_blank() {
        let mut p = SseParser::new();
        assert!(p.feed("data: tail").is_empty());
        assert_eq!(p.flush(), vec!["tail".to_string()]);
    }

    #[test]
    fn sse_parser_empty_stream_yields_nothing() {
        let mut p = SseParser::new();
        assert!(p.feed("").is_empty());
        assert!(p.flush().is_empty());
    }

    // ---------- unwrap_frame ----------

    #[test]
    fn unwrap_task_frame() {
        let result = serde_json::json!({
            "task": { "id": "t-1", "contextId": "ctx-1", "status": { "state": "working" } }
        });
        match unwrap_frame(&result).unwrap() {
            A2aFrame::Task { task_id, context_id, state } => {
                assert_eq!(task_id, "t-1");
                assert_eq!(context_id.as_deref(), Some("ctx-1"));
                assert_eq!(state.as_deref(), Some("working"));
            }
            other => panic!("expected Task, got {other:?}"),
        }
    }

    #[test]
    fn unwrap_status_update_with_text_and_final() {
        let result = serde_json::json!({
            "statusUpdate": {
                "taskId": "t-1",
                "contextId": "ctx-1",
                "final": true,
                "status": {
                    "state": "completed",
                    "message": { "parts": [{ "kind": "text", "text": "done" }] }
                }
            }
        });
        match unwrap_frame(&result).unwrap() {
            A2aFrame::StatusUpdate { state, text, is_final, .. } => {
                assert_eq!(state.as_deref(), Some("completed"));
                assert_eq!(text.as_deref(), Some("done"));
                assert!(is_final);
            }
            other => panic!("expected StatusUpdate, got {other:?}"),
        }
    }

    #[test]
    fn unwrap_artifact_update_extracts_text() {
        let result = serde_json::json!({
            "artifactUpdate": {
                "taskId": "t-1",
                "artifact": { "parts": [{ "kind": "text", "text": "chunk-A" }, { "kind": "text", "text": "chunk-B" }] }
            }
        });
        match unwrap_frame(&result).unwrap() {
            A2aFrame::ArtifactUpdate { text, .. } => {
                assert_eq!(text.as_deref(), Some("chunk-Achunk-B"));
            }
            other => panic!("expected ArtifactUpdate, got {other:?}"),
        }
    }

    #[test]
    fn unwrap_bare_task_snapshot() {
        let result = serde_json::json!({
            "id": "t-9", "contextId": "ctx-9", "status": { "state": "submitted" }
        });
        match unwrap_frame(&result).unwrap() {
            A2aFrame::Task { task_id, .. } => assert_eq!(task_id, "t-9"),
            other => panic!("expected bare Task, got {other:?}"),
        }
    }

    #[test]
    fn unwrap_unknown_shape_returns_none() {
        assert!(unwrap_frame(&serde_json::json!({"unrelated": true})).is_none());
    }

    #[test]
    fn terminal_and_interrupted_states() {
        for s in ["completed", "failed", "canceled", "rejected"] {
            assert!(is_terminal_state(s), "{s} terminal");
        }
        for s in ["input-required", "auth-required"] {
            assert!(is_interrupted_state(s), "{s} interrupted");
            assert!(!is_terminal_state(s));
        }
        assert!(!is_terminal_state("working"));
    }

    // ---------- parse_sse_frame ----------

    #[test]
    fn parse_frame_rpc_error_is_err() {
        let err = parse_sse_frame("{\"jsonrpc\":\"2.0\",\"id\":\"x\",\"error\":{\"message\":\"boom\"}}").unwrap_err();
        assert!(err.contains("boom"));
    }

    #[test]
    fn parse_frame_malformed_json_is_err() {
        assert!(parse_sse_frame("{not json").is_err());
    }

    // ---------- wire-тела ----------

    #[test]
    fn send_text_body_matches_ts_codec_shape() {
        let body = build_send_text_body("hello", Some("ctx-1"), Some("t-1"));
        assert_eq!(body["method"], "SendStreamingMessage");
        let msg = &body["params"]["message"];
        assert_eq!(msg["role"], "ROLE_USER");
        assert_eq!(msg["parts"][0]["kind"], "text");
        assert_eq!(msg["parts"][0]["text"], "hello");
        assert_eq!(msg["contextId"], "ctx-1");
        assert_eq!(msg["taskId"], "t-1");
        assert!(msg["messageId"].as_str().unwrap().starts_with("message-"));
    }

    #[test]
    fn send_text_body_omits_empty_binding() {
        let body = build_send_text_body("hi", None, Some(""));
        let msg = &body["params"]["message"];
        assert!(msg.get("contextId").is_none());
        assert!(msg.get("taskId").is_none());
    }

    #[test]
    fn tool_results_body_uses_platform_media_type() {
        let results = vec![LocalToolResultWire {
            tool_call_id: "tc-1".into(),
            content: "ok".into(),
            is_error: false,
            files: vec![],
        }];
        let body = build_client_tool_results_body("ctx-1", "t-1", &results);
        let part = &body["params"]["message"]["parts"][0];
        assert_eq!(part["mediaType"], CLIENT_TOOL_RESULTS_MEDIA_TYPE);
        assert_eq!(part["data"]["results"][0]["tool_call_id"], "tc-1");
        assert_eq!(body["params"]["message"]["contextId"], "ctx-1");
        assert_eq!(body["params"]["message"]["taskId"], "t-1");
    }

    #[test]
    fn url_joining_normalizes_slashes() {
        let conn = PlatformConnection::new("https://example.com/", "key");
        assert_eq!(conn.url("/api/flows"), "https://example.com/api/flows");
        assert_eq!(conn.url("api/flows"), "https://example.com/api/flows");
    }

    // ---------- mock-платформа E2E ----------

    /// Ответ mock-платформы: SSE из трёх кадров — task, artifact chunk, final status.
    fn mock_sse_body() -> String {
        let frames = [
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"t-1","contextId":"ctx-1","status":{"state":"working"}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"t-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"Привет, "}]}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"t-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"мир!"}]}}}}),
            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"t-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
        ];
        frames
            .iter()
            .map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap()))
            .collect()
    }

    /// Tokio-native mock платформы: принимает одно соединение, читает запрос,
    /// отвечает переданным телом. Возвращает (тело запроса, задачу сервера).
    async fn spawn_mock_platform(response_head: &'static str, response_body: String) -> (u16, tokio::task::JoinHandle<String>) {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let task = tokio::spawn(async move {

            let (mut socket, _peer) = listener.accept().await.unwrap();

            use tokio::io::{AsyncReadExt, AsyncWriteExt};
            let mut buf = Vec::new();
            let mut chunk = [0u8; 4096];
            // Читаем до конца заголовков + тело по content-length
            let mut body = String::new();
            loop {
                let n = socket.read(&mut chunk).await.unwrap();
                if n == 0 {
                    break;
                }
                buf.extend_from_slice(&chunk[..n]);
                let text = String::from_utf8_lossy(&buf);

                if let Some(pos) = text.find("\r\n\r\n") {
                    let head = &text[..pos];
                    let mut content_length = 0usize;
                    for line in head.lines() {
                        if let Some(v) = line.to_lowercase().strip_prefix("content-length:") {
                            content_length = v.trim().parse().unwrap_or(0);
                        }
                    }
                    let body_start = pos + 4;
                    if buf.len() >= body_start + content_length {
                        body = String::from_utf8_lossy(&buf[body_start..body_start + content_length]).to_string();
                        break;
                    }
                }
                if buf.len() > 1_000_000 {
                    break;
                }
            }
            let response = format!(
                "HTTP/1.1 {}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                response_head,
                response_body.len(),
                response_body
            );
            socket.write_all(response.as_bytes()).await.unwrap();
            tokio::time::sleep(std::time::Duration::from_millis(20)).await;
            body
        });
        (port, task)
    }

    #[tokio::test]
    async fn streaming_roundtrip_against_mock_platform() {
        let (port, server) = spawn_mock_platform(
            "200 OK\r\ncontent-type: text/event-stream",
            mock_sse_body(),
        )
        .await;
        let conn = PlatformConnection::new(format!("http://127.0.0.1:{port}"), "test-key");
        let client = test_client(conn, "flow-1");
        let mut events = Vec::new();
        client
            .send_text("ping", None, None, |ev| events.push(format!("{ev:?}")))
            .await
            .unwrap();
        let body = server.await.unwrap();
        assert!(body.contains("SendStreamingMessage"), "wire method");
        assert!(body.contains("ping"), "wire text");
        let joined = events.join("|");
        assert!(joined.contains("ContextBound"), "ctx binding: {joined}");
        assert!(joined.contains("Привет"), "first chunk: {joined}");
        assert!(joined.contains("мир"), "second chunk: {joined}");
        assert!(joined.contains("Finished(\"completed\")"), "terminal: {joined}");
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn http_error_surfaces_status() {
        let (port, server) = spawn_mock_platform("403 Forbidden", "forbidden".to_string()).await;
        let conn = PlatformConnection::new(format!("http://127.0.0.1:{port}"), "bad-key");
        let client = test_client(conn, "flow-1");
        let err = client.send_text("ping", None, None, |_| {}).await.unwrap_err();
        assert!(err.contains("403"), "status surfaced: {err}");
        server.await.ok();
    }

    #[tokio::test]
    async fn sse_frames_split_across_tcp_chunks_reassembled() {
        // Гонка фрагментации: SSE-кадр, разорванный посередине TCP-пакетами,
        // собирается парсером в корректный фрейм — база стриминга в реальной сети.
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let sse = mock_sse_body();
        tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            use tokio::io::{AsyncReadExt, AsyncWriteExt};
            let mut sink = [0u8; 8192];
            // дочитываем запрос (один раз достаточно для теста)
            socket.read(&mut sink).await.ok();
            let head = format!(
                "HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ncontent-length: {}\r\nconnection: close\r\n\r\n",
                sse.len()
            );
            socket.write_all(head.as_bytes()).await.unwrap();
            // Сыпем тело байтами с фрагментацией — worst case разбиения
            for chunk in sse.as_bytes().chunks(7) {
                socket.write_all(chunk).await.unwrap();
            }
            socket.shutdown().await.ok();
        });
        let conn = PlatformConnection::new(format!("http://127.0.0.1:{port}"), "key");
        let client = test_client(conn, "flow-1");
        let mut texts = Vec::new();
        client
            .send_text("x", None, None, |ev| {
                if let PromptEvent::Text(t) = ev {
                    texts.push(t);
                }
            })
            .await
            .unwrap();
        assert!(texts.iter().any(|t| t.contains("Привет")), "chunks: {texts:?}");
        assert!(texts.iter().any(|t| t.contains("мир")), "chunks: {texts:?}");
    }

    #[tokio::test]
    async fn unreachable_host_is_err_not_panic() {
        // Порт гарантированно закрыт — соединение отклонено мгновенно.
        let conn = PlatformConnection::new("http://127.0.0.1:1", "key");
        let client = test_client(conn, "flow-1");
        assert!(client.send_text("x", None, None, |_| {}).await.is_err());
    }
}

