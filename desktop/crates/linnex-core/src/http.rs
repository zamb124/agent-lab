//! Единый HTTP-клиент ядра. Системный прокси уважается: корпоративные сети ходят через него.

use std::sync::OnceLock;

use crate::error::{CoreError, CoreResult};

static CLIENT: OnceLock<reqwest::Client> = OnceLock::new();

pub fn client() -> CoreResult<reqwest::Client> {
    if let Some(client) = CLIENT.get() {
        return Ok(client.clone());
    }
    init_client(reqwest::Client::builder())
}

/// Configure the process client once, before the first platform request.
pub fn init_client(builder: reqwest::ClientBuilder) -> CoreResult<reqwest::Client> {
    let built = builder
        // Прод-логи различают клиентов: pending/claim/refresh без UA были слепой зоной инцидента.
        .user_agent(concat!("linnex-desktop/", env!("CARGO_PKG_VERSION")))
        .build()
        .map_err(|err| CoreError::HttpClientInit(err.to_string()))?;
    Ok(CLIENT.get_or_init(|| built).clone())
}

/// Ответ с не-2xx статусом — типизированная ошибка: 401 структурно отделён,
/// остальные несут статус и тело диагностики сервера.
pub async fn ensure_success(
    response: reqwest::Response,
    operation: &str,
) -> CoreResult<reqwest::Response> {
    let status = response.status();
    if status.is_success() {
        return Ok(response);
    }
    if status == reqwest::StatusCode::UNAUTHORIZED {
        return Err(CoreError::Unauthorized {
            operation: operation.to_string(),
        });
    }
    let body = response.text().await.map_err(|err| CoreError::Transport {
        operation: operation.to_string(),
        message: format!("HTTP {status}, body unreadable: {err}"),
    })?;
    Err(CoreError::HttpStatus {
        operation: operation.to_string(),
        status: status.as_u16(),
        body,
    })
}

/// Транспортный сбой reqwest с именем операции — единая точка классификации.
pub fn transport(err: reqwest::Error, operation: impl Into<String>) -> CoreError {
    CoreError::Transport {
        operation: operation.into(),
        message: err.to_string(),
    }
}
