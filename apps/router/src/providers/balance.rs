//! Return only the money or free quota fields requested by the control plane.
use serde_json::{Value, json};

#[derive(Clone, Copy)]
pub(crate) enum Account {
    OpenRouter,
    OpenRouterFree,
    AiTunnel,
    DeepInfra,
    HuggingFace,
    Requesty,
    BotHub,
    Zai,
    Mistral,
    Caila,
    Yandex,
}

impl Account {
    pub(super) fn parse(profile: &str) -> Option<Self> {
        match profile {
            "balance_openrouter" => Some(Self::OpenRouter),
            "balance_openrouter_free" => Some(Self::OpenRouterFree),
            "balance_aitunnel" => Some(Self::AiTunnel),
            "balance_deepinfra" => Some(Self::DeepInfra),
            "balance_huggingface" => Some(Self::HuggingFace),
            "balance_bothub" => Some(Self::BotHub),
            "balance_requesty" => Some(Self::Requesty),
            "balance_zai" => Some(Self::Zai),
            "balance_mistral" => Some(Self::Mistral),
            "balance_caila" => Some(Self::Caila),
            "balance_yandex" => Some(Self::Yandex),
            _ => None,
        }
    }

    pub(crate) fn key_header(self) -> Option<&'static str> {
        match self {
            Self::Caila => Some("mlp-api-key"),
            Self::Mistral => Some("x-api-key"),
            _ => None,
        }
    }

    pub(super) fn project(self, body: &[u8]) -> Option<Vec<u8>> {
        let raw: Value = serde_json::from_slice(body).ok()?;
        let number = |value: &Value| match value {
            Value::Number(n) => Some(n.to_string()),
            Value::String(s) if s.parse::<serde_json::Number>().is_ok() => Some(s.clone()),
            _ => None,
        };
        let (credit, used, currency) = match self {
            Self::OpenRouterFree => return free_limits(&raw["data"]),
            Self::OpenRouter => (
                number(&raw["data"]["total_credits"])?,
                number(&raw["data"]["total_usage"])?,
                "USD",
            ),
            Self::AiTunnel => (number(&raw["balance"])?, "0".into(), "RUB"),
            Self::DeepInfra => {
                // A negative Stripe ledger means prepaid funds. Uninvoiced usage is separate.
                let ledger = number(&raw["stripe_balance"])?;
                let credit = match ledger.strip_prefix('-') {
                    Some(prepaid) => prepaid.to_owned(),
                    None => format!("-{ledger}"),
                };
                (credit, number(&raw["recent"])?, "USD")
            }
            Self::HuggingFace => (number(&raw["balanceUsd"])?, "0".into(), "USD"),
            Self::BotHub => (number(&raw["subscription"]["balance"])?, "0".into(), "caps"),
            Self::Requesty => (number(&raw["balance"])?, "0".into(), "USD"),
            Self::Zai => {
                if raw["success"] != true || raw["code"] != 200 {
                    return None;
                }
                (number(&raw["data"]["availableBalance"])?, "0".into(), "USD")
            }
            Self::Caila => (number(&raw["cloudBalance"])?, "0".into(), "RUB"),
            Self::Mistral => {
                let budget = &raw["api_budget"];
                (
                    number(&budget["initial_budget"])?,
                    number(&budget["usage_percentage"])?,
                    budget["currency"].as_str()?,
                )
            }
            Self::Yandex => (
                raw["balance"].as_str()?.to_owned(),
                "0".into(),
                raw["currency"].as_str()?,
            ),
        };
        serde_json::to_vec(&json!({"credit":credit, "used":used, "currency":currency})).ok()
    }
}

// Never infer a hard spending block from exhausted credit, a free-tier flag,
// a missing limit or a positive budget with zero remaining.
fn free_limits(data: &Value) -> Option<Vec<u8>> {
    let daily = &data["free_model_daily_requests"];
    let limit = daily["limit"].as_u64()?;
    let used = daily["used"].as_u64()?;
    // A lower published remainder takes precedence even if counters lag.
    let used = match daily.get("remaining") {
        Some(value) => used.max(limit.saturating_sub(value.as_i64()?.max(0) as u64)),
        None => used,
    };
    if limit == 0 || !(data["limit"].is_null() || data["limit"].is_number()) {
        return None;
    }
    let budget = &data["effective_budget"];
    let blocked = data["limit"].as_f64() == Some(0.0)
        && (data["limit_remaining"].is_null() || data["limit_remaining"].as_f64()? <= 0.0)
        || budget["limit_usd"].as_f64() == Some(0.0) && budget["remaining_usd"].as_f64()? <= 0.0;
    serde_json::to_vec(&json!({"blocked":blocked, "limit":limit, "used":used})).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn free_limits_require_an_enforced_zero_not_exhausted_credit() {
        let daily = json!({"limit":1000, "used":999});
        for (limit, expected) in [(json!(0), true), (json!(15), false), (Value::Null, false)] {
            let raw = json!({"limit":limit, "limit_remaining":0, "label":"private", "free_model_daily_requests":daily});
            let projected: Value = serde_json::from_slice(&free_limits(&raw).unwrap()).unwrap();
            assert_eq!(
                projected,
                json!({"blocked":expected, "limit":1000,"used":999})
            );
        }
        assert!(free_limits(&json!({"limit":0})).is_none());
        for (remaining, expected) in [(0, 1000), (12, 999), (-1, 1000)] {
            let raw = json!({"limit":0, "free_model_daily_requests":{
                "limit":1000, "used":999, "remaining":remaining
            }});
            let projected: Value = serde_json::from_slice(&free_limits(&raw).unwrap()).unwrap();
            assert_eq!(projected["used"], expected);
        }
        assert!(
            free_limits(&json!({"limit":0, "free_model_daily_requests":{
                "limit":1000, "used":999, "remaining":"invalid"
            }}))
            .is_none()
        );
        let conflicting =
            json!({"limit":0, "limit_remaining":1, "free_model_daily_requests":daily});
        let rejected: Value = serde_json::from_slice(&free_limits(&conflicting).unwrap()).unwrap();
        assert_eq!(rejected["blocked"], false);
        assert!(free_limits(&json!({"limit":false, "free_model_daily_requests":daily})).is_none());
        let raw = json!({"effective_budget":{"limit_usd":0,"remaining_usd":0}, "free_model_daily_requests":daily});
        let projected: Value = serde_json::from_slice(&free_limits(&raw).unwrap()).unwrap();
        assert_eq!(projected["blocked"], true);
    }

    #[test]
    fn refusals_and_unrelated_credits_never_become_zero_balances() {
        for (account, payload) in [
            (
                Account::Zai,
                json!({"code":1000,"success":false,"data":{"availableBalance":0}}),
            ),
            (Account::Requesty, json!({"balance":"unknown"})),
            (Account::BotHub, json!({"subscription":{"creditLimit":100}})),
            (Account::HuggingFace, json!({"balances":[{"balanceUsd":1}]})),
            (
                Account::Mistral,
                json!({"vibe_budget":{"initial_budget":0}}),
            ),
            (Account::Caila, json!({"mlp_cost":0})),
        ] {
            assert!(
                account
                    .project(&serde_json::to_vec(&payload).unwrap())
                    .is_none()
            );
        }
    }

    #[test]
    fn only_account_balances_cross_the_boundary() {
        for (account, payload, credit, used, currency) in [
            (
                Account::OpenRouter,
                json!({"data":{"total_credits":10,"total_usage":3.25}}),
                "10",
                "3.25",
                "USD",
            ),
            (
                Account::AiTunnel,
                json!({"balance":0,"budget":52}),
                "0",
                "0",
                "RUB",
            ),
            (
                Account::DeepInfra,
                json!({"stripe_balance":-20,"recent":3.25,"email":"private"}),
                "20",
                "3.25",
                "USD",
            ),
            (
                Account::HuggingFace,
                json!({"balanceUsd":0.08,"billingMode":"prepaid","balances":[{"balanceUsd":1}]}),
                "0.08",
                "0",
                "USD",
            ),
            (
                Account::BotHub,
                json!({"subscription":{"balance":-28,"creditLimit":100},"email":"private"}),
                "-28",
                "0",
                "caps",
            ),
            (
                Account::Requesty,
                json!({"balance":"29","name":"private"}),
                "29",
                "0",
                "USD",
            ),
            (
                Account::Zai,
                json!({"code":200,"success":true,"data":{"availableBalance":2.25,"balance":8,"frozenBalance":5.75}}),
                "2.25",
                "0",
                "USD",
            ),
            (
                Account::Caila,
                json!({"cloudBalance":62500000000_u64}),
                "62500000000",
                "0",
                "RUB",
            ),
            (
                Account::Mistral,
                json!({"api_budget":{"initial_budget":100,"usage_percentage":33,"currency":"EUR"},"vibe_budget":{"initial_budget":250}}),
                "100",
                "33",
                "EUR",
            ),
            (
                Account::Yandex,
                json!({"balance":"-2.00","currency":"KZT","id":"private"}),
                "-2.00",
                "0",
                "KZT",
            ),
        ] {
            let bytes = account
                .project(&serde_json::to_vec(&payload).unwrap())
                .unwrap();
            assert_eq!(
                serde_json::from_slice::<Value>(&bytes).unwrap(),
                json!({"credit":credit,"used":used,"currency":currency})
            );
            assert!(
                account
                    .project(br#"{"balance":false,"stripe_balance":5}"#)
                    .is_none()
            );
        }
    }
}
