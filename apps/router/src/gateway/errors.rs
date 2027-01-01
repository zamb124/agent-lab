//! One error boundary, including extractor, routing and post-dispatch failures.
//! Never echo provider bodies, request headers, filenames or internal endpoints.
use super::{DRAINING, Drain, Failure};
use axum::{
    Json,
    extract::{Request, State},
    http::{StatusCode, header},
    middleware::Next,
    response::{IntoResponse, Response},
};
use serde_json::json;
use std::sync::{Arc, OnceLock};
use uuid::Uuid;

#[derive(Clone)]
pub(super) struct RequestContext {
    pub id: String,
    attempt: Option<Arc<OnceLock<Uuid>>>,
    format: Format,
    ru: bool,
}

#[derive(Clone, Copy)]
enum Format {
    Compatible,
    Messages,
    Gemini,
}

impl RequestContext {
    // Only the signed ingress can supply an operation ID. In particular a
    // malformed admission must never replace it with an unrelated ID.
    pub(super) fn bind_attempt(&self, id: Uuid) -> Result<(), Failure> {
        self.attempt
            .as_ref()
            .ok_or(super::INVALID)?
            .set(id)
            .map_err(|_| super::INVALID)
    }

    pub(super) fn interrupted(&self) -> axum::body::Bytes {
        let Json(error) = Failure::new(StatusCode::BAD_GATEWAY, "outcome_unknown").body(self);
        let prefix = if matches!(self.format, Format::Messages) {
            "event: error\n"
        } else {
            ""
        };
        axum::body::Bytes::from(format!("{prefix}data: {error}\n\n"))
    }
}

impl IntoResponse for Failure {
    fn into_response(self) -> Response {
        let mut response = self.status.into_response();
        if let Some(seconds) = self.retry_after {
            response
                .headers_mut()
                .insert(header::RETRY_AFTER, seconds.into());
        }
        response.extensions_mut().insert(self);
        response
    }
}

impl Failure {
    pub(super) const fn new(status: StatusCode, code: &'static str) -> Self {
        Self {
            status,
            code,
            retry_after: None,
        }
    }
    pub(super) fn rejection(status: StatusCode) -> Self {
        Self::new(
            status,
            match status {
                StatusCode::PAYLOAD_TOO_LARGE => "payload_too_large",
                StatusCode::UNSUPPORTED_MEDIA_TYPE => "unsupported_media_type",
                StatusCode::NOT_FOUND => "endpoint_not_found",
                StatusCode::METHOD_NOT_ALLOWED => "method_not_allowed",
                _ => "invalid_request",
            },
        )
    }

    pub(super) async fn rejected(result: reqwest::Response) -> Self {
        let status = result.status();
        if matches!(status.as_u16(), 400 | 422 | 429) {
            // Error bodies are untrusted. Inspect only bounded, machine-readable codes.
            let raw = tokio::time::timeout(
                std::time::Duration::from_millis(500),
                crate::transport::read_bounded(result, 16 * 1024),
            )
            .await
            .ok()
            .flatten();
            if let Some(body) =
                raw.and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok())
            {
                match (status.as_u16(), body["error"]["code"].as_str()) {
                    (400 | 422, Some("context_length_exceeded")) => {
                        return Self::new(status, "provider_context_length");
                    }
                    (429, Some("credit_balance_exhausted" | "insufficient_quota")) => {
                        return Self::new(status, "provider_balance");
                    }
                    (
                        429,
                        Some("organization_spend_limit_exceeded" | "project_spend_limit_exceeded"),
                    ) => {
                        return Self::new(status, "provider_spend_limit");
                    }
                    _ => {}
                }
            }
        }
        Self::provider(status)
    }

    pub(super) fn provider(status: StatusCode) -> Self {
        let code = match status.as_u16() {
            401 | 403 => "provider_access_denied",
            402 => "provider_balance",
            404 => "provider_model_not_found",
            407 => return Self::new(StatusCode::SERVICE_UNAVAILABLE, "egress_unavailable"),
            408 | 504 => return Self::new(StatusCode::BAD_GATEWAY, "upstream_timeout"),
            413 => "payload_too_large",
            415 => "unsupported_media_type",
            429 => "provider_rate_limited",
            503 | 529 => return Self::new(StatusCode::SERVICE_UNAVAILABLE, "provider_overloaded"),
            400..=499 => "provider_rejected",
            _ => return super::UNKNOWN,
        };
        Self::new(status, code)
    }

    fn message(self, ru: bool) -> &'static str {
        let (en, local) = match self.code {
            "image_edge_too_short" => (
                "Check each image’s width and height against image_edit_parameters.image.min_edge. No images were sent.",
                "Проверьте ширину и высоту каждого исходника. Минимум указан в image_edit_parameters.image.min_edge. Файлы не отправлены.",
            ),
            "image_pixel_limit_exceeded" => (
                "Resize each source to fit image_edit_parameters.image.max_pixels. No images were sent.",
                "Уменьшите размеры исходников. Лимит пикселей на файл указан в image_edit_parameters.image.max_pixels. Файлы не отправлены.",
            ),
            "unsupported_route_profile" => (
                "The message or tool history does not match the route profile. Check /v1/models. No request was sent.",
                "Формат сообщений или история вызовов функций не подходят для маршрута. Проверьте профиль в /v1/models. Запрос не отправлен.",
            ),
            "unsupported_image_parameter" => (
                "Check the model’s image count, dimensions, quality, format and optional settings. No image request was sent.",
                "Проверьте доступные для модели количество изображений, размер, качество, формат и другие параметры. Запрос не отправлен.",
            ),
            "invalid_idempotency_key" => (
                "Supply one Idempotency-Key of 1 to 255 visible ASCII characters without commas.",
                "Передайте один Idempotency-Key из 1–255 печатных ASCII-символов без пробелов и запятых.",
            ),
            "operation_already_admitted" => (
                "This request was already accepted. Check the original operation before sending another.",
                "Этот запрос уже принят. Проверьте исходную операцию перед новой отправкой.",
            ),
            "operation_conflict" => (
                "This key is bound to a different request or connection. Check the original operation.",
                "Ключ повтора связан с другим запросом или подключением. Проверьте исходную операцию.",
            ),
            "invalid_fallback_models" => (
                "Chat Completions and Responses accept up to three distinct fallback model IDs. Omit the primary model.",
                "Для Chat Completions и Responses укажите до трёх разных ID резервных моделей без основной модели.",
            ),
            "invalid_api_key" => (
                "Supply one valid Router key.",
                "Передайте один действующий ключ Router.",
            ),
            "access_denied" => (
                "Check access to this model and connection.",
                "Проверьте права на модель и подключение.",
            ),
            "company_budget_exceeded" => (
                "The monthly Managed budget is exhausted. Check company spending and open reservations.",
                "Исчерпан месячный бюджет Managed. Проверьте расходы и резервы компании.",
            ),
            "project_daily_limit_exceeded" => (
                "The project has insufficient Managed budget for this request. Check reservations or wait until 00:00 UTC.",
                "Дневного бюджета проекта Managed не хватает на запрос. Проверьте резервы или дождитесь 00:00 UTC.",
            ),
            "free_quota_exceeded" => (
                "The shared free request limit has been reached. Try again later.",
                "Общий лимит бесплатных запросов исчерпан. Повторите позже.",
            ),
            "project_byok_quota_exceeded" => (
                "The project has reached its daily BYOK request limit. Review the project quota or wait until 00:00 UTC.",
                "Исчерпан дневной лимит запросов BYOK для проекта. Проверьте квоту проекта или дождитесь 00:00 UTC.",
            ),
            "key_daily_limit_exceeded" => (
                "This Managed key has reached its daily limit. Review reservations or wait until 00:00 UTC.",
                "Достигнут дневной лимит ключа Managed. Проверьте резервы или дождитесь 00:00 UTC.",
            ),
            "insufficient_balance" => (
                "Check your Managed balance and spending limit.",
                "Проверьте баланс и лимит расходов Managed.",
            ),
            "model_not_found" => (
                "Select an available model from /v1/models.",
                "Выберите доступную модель из /v1/models.",
            ),
            "rate_limited" => (
                "Router limit reached. Reduce request frequency.",
                "Достигнут лимит Router. Снизьте частоту запросов.",
            ),
            "provider_context_length" => (
                "The request exceeds the model context window. Reduce the input or choose a larger window.",
                "Запрос превышает окно контекста модели. Уменьшите объём запроса или выберите модель с большим окном.",
            ),
            "provider_rate_limited" => (
                "The provider reached its rate limit. Check the connection quota.",
                "Достигнут лимит поставщика. Проверьте квоту подключения.",
            ),
            "provider_spend_limit" => (
                "Check the spending limit for the provider project or organization.",
                "Проверьте лимит расходов проекта или организации у поставщика.",
            ),
            "provider_balance" => (
                "The provider rejected payment. Check the connection balance.",
                "Поставщик отклонил оплату. Проверьте баланс подключения.",
            ),
            "provider_access_denied" => (
                "The provider denied access. Check the provider key and model permissions.",
                "Поставщик отказал в доступе. Проверьте ключ поставщика и права на модель.",
            ),
            "provider_model_not_found" => (
                "Check the model ID on the provider connection.",
                "Проверьте идентификатор модели в подключении поставщика.",
            ),
            "provider_rejected" => (
                "The provider rejected the request. Check the model parameters.",
                "Поставщик отклонил запрос. Проверьте параметры модели.",
            ),
            "provider_overloaded" => (
                "The provider is overloaded. Check the request outcome before retrying.",
                "Поставщик перегружен. Проверьте результат запроса перед повтором.",
            ),
            "upstream_timeout" => (
                "The provider timed out. Check the request outcome before retrying.",
                "Время ожидания поставщика истекло. Проверьте результат запроса перед повтором.",
            ),
            "outcome_unknown" => (
                "Stream interrupted. Check the request outcome before retrying.",
                "Поток прерван. Проверьте результат запроса перед повтором.",
            ),
            "upstream_outcome_unknown" => (
                "Outcome unknown. Keep the request ID and verify usage before retrying.",
                "Результат неизвестен. Сохраните ID запроса и проверьте расход перед повтором.",
            ),
            "router_draining" => (
                "This Router instance is shutting down. No new request was sent.",
                "Этот экземпляр Router завершает работу. Новый запрос не отправлен.",
            ),
            "control_unavailable" => (
                "Router could not verify the operation. Keep the request ID for support.",
                "Router не смог подтвердить операцию. Сохраните ID запроса для поддержки.",
            ),
            "egress_unavailable" => (
                "No approved network route is available. Check the connection.",
                "Разрешённый сетевой маршрут недоступен. Проверьте подключение.",
            ),
            "invalid_audio" => (
                "Attach a nonempty audio file in a supported format such as WAV, MP3 or FLAC.",
                "Приложите непустой аудиофайл в поддерживаемом формате, например WAV, MP3 или FLAC.",
            ),
            "invalid_image" => (
                "Attach a PNG, JPEG or WebP image. Use PNG for the mask.",
                "Приложите изображение PNG, JPEG или WebP. Для маски используйте PNG.",
            ),
            "invalid_multipart" => (
                "Check the required file and form fields. Remove duplicate or unsupported fields.",
                "Проверьте обязательный файл и поля формы. Удалите повторы и неподдерживаемые поля.",
            ),
            "payload_too_large" => (
                "Reduce the request size to fit Router and provider limits.",
                "Уменьшите размер запроса до лимитов Router и поставщика.",
            ),
            "unsupported_media_type" => (
                "Set the Content-Type required by this endpoint.",
                "Укажите Content-Type, подходящий для этого метода.",
            ),
            "endpoint_not_found" => (
                "Check the API version and endpoint path.",
                "Проверьте версию API и путь метода.",
            ),
            "method_not_allowed" => (
                "Check the HTTP method for this endpoint.",
                "Проверьте HTTP-метод для этого адреса.",
            ),
            "missing_model" => (
                "Specify a model from /v1/models.",
                "Укажите модель из /v1/models.",
            ),
            _ => (
                "Check required fields, formats and incompatible parameters.",
                "Проверьте обязательные поля, форматы и совместимость параметров.",
            ),
        };
        if ru { local } else { en }
    }

    fn body(self, context: &RequestContext) -> Json<serde_json::Value> {
        let status = self.status;
        let kind = match status.as_u16() {
            401 => "authentication_error",
            403 => "permission_error",
            404 => "not_found_error",
            413 => "request_too_large",
            429 if matches!(self.code, "provider_spend_limit" | "provider_balance") => {
                "insufficient_quota"
            }
            429 => "rate_limit_error",
            400..=499 => "invalid_request_error",
            _ => "api_error",
        };
        let message = self.message(context.ru);
        let id = &context.id;
        if matches!(context.format, Format::Gemini) {
            let reason = match status.as_u16() {
                401 => "UNAUTHENTICATED",
                403 => "PERMISSION_DENIED",
                404 => "NOT_FOUND",
                402 | 413 | 429 => "RESOURCE_EXHAUSTED",
                400..=499 => "INVALID_ARGUMENT",
                503 => "UNAVAILABLE",
                _ => "INTERNAL",
            };
            return Json(
                json!({"error":{"code":status.as_u16(),"message":message,"status":reason,
                "details":[{"@type":"type.googleapis.com/google.rpc.ErrorInfo","reason":self.code,
                  "domain":"router","metadata":{"request_id":id}}]}}),
            );
        }
        let mut body =
            json!({"error":{"type":kind,"code":self.code,"message":message},"request_id":id});
        if matches!(context.format, Format::Messages) {
            body["type"] = json!("error");
        }
        Json(body)
    }
}

fn prefers_russian(headers: &axum::http::HeaderMap) -> bool {
    // Among supported languages keep the first at equal weight. An explicit
    // preference (including q=0) takes precedence over the wildcard.
    let mut weights = [None; 3];
    for (index, range) in headers
        .get_all(header::ACCEPT_LANGUAGE)
        .iter()
        .filter_map(|value| value.to_str().ok())
        .flat_map(|line| line.split(','))
        .enumerate()
    {
        let (tag, weight) = match range.split_once(';') {
            None => (range, 1.0),
            Some((tag, parameter)) => {
                let Some((key, number)) = parameter.split_once('=') else {
                    continue;
                };
                let Ok(weight) = number.trim().parse::<f32>() else {
                    continue;
                };
                if !key.trim().eq_ignore_ascii_case("q") || !(0.0..=1.0).contains(&weight) {
                    continue;
                }
                (tag, weight)
            }
        };
        let slot = match tag.trim().split('-').next() {
            Some(language) if language.eq_ignore_ascii_case("en") => 0,
            Some(language) if language.eq_ignore_ascii_case("ru") => 1,
            Some("*") => 2,
            _ => continue,
        };
        let score = (weight, std::cmp::Reverse(index));
        if weights[slot].is_none_or(|prior| score > prior) {
            weights[slot] = Some(score);
        }
    }
    let [english, russian, wildcard] = weights;
    let russian = russian.or(wildcard);
    russian.is_some_and(|(weight, _)| weight > 0.0) && russian > english.or(wildcard)
}

/// Only Router can authorize another signed attempt, after durable rejection.
#[derive(Clone)]
pub(super) struct ModelRefused;

pub(super) async fn boundary(
    State(drain): State<Drain>,
    mut request: Request,
    next: Next,
) -> Response {
    // Register before checking the shutdown flag. A live handler can create a
    // receipt even after the control request has left this process.
    let probe = matches!(request.uri().path(), "/health" | "/metrics");
    let _request = (!probe).then(|| drain.pending.token());
    let id = Uuid::new_v4().to_string();
    let ru = prefers_russian(request.headers());
    let format = match request.uri().path() {
        "/v1/messages" => Format::Messages,
        path if path.starts_with("/v1beta/") => Format::Gemini,
        _ => Format::Compatible,
    };
    let attempt = request
        .uri()
        .path()
        .starts_with("/internal/inference/v1/")
        .then(|| Arc::new(OnceLock::new()));
    let mut context = RequestContext {
        id,
        ru,
        format,
        attempt,
    };
    request.extensions_mut().insert(context.clone());
    let mut response = if !probe && drain.stopping.is_cancelled() {
        DRAINING.into_response()
    } else {
        next.run(request).await
    };
    if let Some(operation) = context.attempt.as_ref().and_then(|slot| slot.get()) {
        context.id = operation.to_string();
    }
    let status = response.status();
    if status.is_client_error() || status.is_server_error() {
        let failure = response
            .extensions_mut()
            .remove::<Failure>()
            .unwrap_or_else(|| Failure::rejection(status));
        let allow = response.headers_mut().remove(header::ALLOW);
        let retry_after = response.headers_mut().remove(header::RETRY_AFTER);
        let refused = response.extensions().get::<ModelRefused>().is_some();
        response = (status, failure.body(&context)).into_response();
        if refused {
            response.headers_mut().insert(
                "x-linnex-model-refused",
                header::HeaderValue::from_static("true"),
            );
        }
        response.headers_mut().insert(
            header::CONTENT_LANGUAGE,
            header::HeaderValue::from_static(if ru { "ru" } else { "en" }),
        );
        if let Some(value) = retry_after {
            response.headers_mut().insert(header::RETRY_AFTER, value);
        }
        if let Some(value) = allow {
            response.headers_mut().insert(header::ALLOW, value);
        }
    }
    let headers = response.headers_mut();
    if let Ok(value) = context.id.parse() {
        headers.insert("x-request-id", value);
    }
    if !headers.contains_key(header::CACHE_CONTROL) {
        headers.insert(
            header::CACHE_CONTROL,
            header::HeaderValue::from_static("no-store"),
        );
    }
    headers.insert("x-should-retry", header::HeaderValue::from_static("false"));
    response
}
