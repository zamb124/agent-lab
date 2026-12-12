//! Канонические ошибки ядра — строгая типизация вместо строк.
//!
//! Иерархия: leaf-enum подсистемы (`JailError`, `LoginError`, …) описывает свой домен,
//! `CoreError` — единый тип границы crate, в который они конвертируются через `#[from]`.
//! Транспортные ошибки платформы несут `operation` — статическое имя операции,
//! а не строку с динамическими данными: динамика живёт в `body`/`detail`/`message`.
//!
//! Граница IPC сериализует `kind()` рядом с Display: UI отличает протухшую сессию
//! (`unauthorized` — повторный вход) от моргнувшей сети (`transport` — retry) и
//! программного дефекта (`malformed_response` — диагностика, не действие пользователя).

use thiserror::Error;

use crate::auth_store::AuthStoreError;
use crate::file_transfer::TransferError;
use crate::login::LoginError;
use crate::os_sandbox::SandboxError;
use crate::paths::PathsError;
use crate::prefs::PrefsError;
use crate::session_registry::RegistryError;
use crate::workspace_jail::JailError;

pub type CoreResult<T> = Result<T, CoreError>;

#[derive(Debug, Error)]
pub enum CoreError {
    // ---------- Транспорт и протокол платформы ----------

    /// 401 платформы: сессия протухла или отозвана — пользователю нужен повторный вход.
    /// Выделен структурно, а не подстрокой в теле: это единственный статус,
    /// меняющий состояние приложения (session-expired), а не текст ошибки.
    #[error("{operation}: unauthorized — session expired or revoked")]
    Unauthorized { operation: String },

    /// Не-2xx ответ платформы; тело — диагностика сервера.
    #[error("{operation}: HTTP {status}: {body}")]
    HttpStatus {
        operation: String,
        status: u16,
        body: String,
    },

    /// Сбой транспорта до ответа: DNS, TCP, TLS, timeout, обрыв потока.
    #[error("{operation}: transport: {message}")]
    Transport {
        operation: String,
        message: String,
    },

    /// Ответ платформы не соответствует протоколу: нет обязательного поля, битый JSON.
    #[error("{operation}: malformed response: {detail}")]
    MalformedResponse {
        operation: String,
        detail: String,
    },

    /// JSON-RPC error-кадр платформы: сервер понял вызов, но отказал или упал внутри команды.
    #[error("{operation}: RPC error: {detail}")]
    RpcError {
        operation: String,
        detail: String,
    },

    /// Одноразовая инициализация HTTP-клиента (TLS-стек ОС).
    #[error("http client init: {0}")]
    HttpClientInit(String),

    // ---------- Состояние устройства ----------

    /// Нет сохранённого входа: операция требует авторизации, устройство не вошло.
    #[error("not signed in")]
    NotSignedIn,

    // ---------- Ошибки подсистем (leaf-enum'ы доменов) ----------

    #[error(transparent)]
    AuthStore(#[from] AuthStoreError),
    #[error(transparent)]
    Login(#[from] LoginError),
    #[error(transparent)]
    Paths(#[from] PathsError),
    #[error(transparent)]
    Prefs(#[from] PrefsError),
    #[error(transparent)]
    Registry(#[from] RegistryError),
    #[error(transparent)]
    Transfer(#[from] TransferError),
    #[error(transparent)]
    Sandbox(#[from] SandboxError),
    #[error(transparent)]
    Jail(#[from] JailError),

    // ---------- Сериализация границы ----------

    /// Кодирование/декодирование контрактов: JSON-структуры IPC и файлового трансфера.
    #[error("codec: {0}")]
    Codec(#[from] serde_json::Error),

    /// Файловые операции ядра вне jail: prefs, credentials, loopback логина.
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
}

impl CoreError {
    /// Машинно-читаемый вид ошибки для границы IPC и телеметрии.
    pub fn kind(&self) -> &'static str {
        match self {
            Self::Unauthorized { .. } => "unauthorized",
            Self::HttpStatus { .. } => "http_status",
            Self::Transport { .. } => "transport",
            Self::MalformedResponse { .. } => "malformed_response",
            Self::RpcError { .. } => "rpc_error",
            Self::HttpClientInit(_) => "http_client_init",
            Self::NotSignedIn => "not_signed_in",
            Self::AuthStore(_) => "auth_store",
            Self::Login(_) => "login",
            Self::Paths(_) => "paths",
            Self::Prefs(_) => "prefs",
            Self::Registry(_) => "registry",
            Self::Transfer(_) => "transfer",
            Self::Sandbox(_) => "sandbox",
            Self::Jail(_) => "jail",
            Self::Codec(_) => "codec",
            Self::Io(_) => "io",
        }
    }

    /// Протухшая сессия — единственная ошибка, переводящая приложение в повторный вход.
    pub fn is_unauthorized(&self) -> bool {
        matches!(self, Self::Unauthorized { .. })
    }
}
