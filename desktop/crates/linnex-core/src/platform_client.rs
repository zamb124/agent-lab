//! Клиент платформы: A2A SSE-стриминг и dispatch client_tools.
//! Заготовка фазы 0 — наполняется в фазах 1–2 мегаплана ACP.
//!
//! Контракт: поверхности (компаньон/CLI) говорят с платформой ТОЛЬКО через этот модуль —
//! никаких размазанных reqwest-вызовов по адаптерам.

use serde::{Deserialize, Serialize};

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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn url_joining_normalizes_slashes() {
        let conn = PlatformConnection::new("https://example.com/", "key");
        assert_eq!(conn.url("/api/flows"), "https://example.com/api/flows");
        assert_eq!(conn.url("api/flows"), "https://example.com/api/flows");
    }
}
