//! Единый HTTP-клиент ядра. Системный прокси уважается: корпоративные сети ходят через него.

use std::sync::OnceLock;

static CLIENT: OnceLock<reqwest::Client> = OnceLock::new();

pub fn client() -> Result<reqwest::Client, String> {
    if let Some(client) = CLIENT.get() {
        return Ok(client.clone());
    }
    let built = reqwest::Client::builder()
        .build()
        .map_err(|err| format!("HTTP client init failed: {err}"))?;
    Ok(CLIENT.get_or_init(|| built).clone())
}

/// Ответ с не-2xx статусом — ошибка с телом сервера: тело и есть диагностика.
pub async fn ensure_success(
    response: reqwest::Response,
    operation: &str,
) -> Result<reqwest::Response, String> {
    let status = response.status();
    if status.is_success() {
        return Ok(response);
    }
    let body = response
        .text()
        .await
        .map_err(|err| format!("{operation}: HTTP {status}, body unreadable: {err}"))?;
    Err(format!("{operation}: HTTP {status}: {body}"))
}
