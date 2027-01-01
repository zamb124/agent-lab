//! Model discovery. Wire URLs, credentials and billing never come from catalog data.
use serde_json::{Value, json};
use std::collections::HashSet;

mod openai;

pub(crate) enum Page {
    After(String),
    Complete(Vec<u8>),
}

pub(crate) enum Catalog {
    OpenAi(openai::Pages),
    Balance(super::balance::Account),
    Authenticated,
    Requesty,
    BothubPricing,
    CloudRu,
    AiTunnel,
}

impl Catalog {
    pub(crate) fn from_grant(target: &Value) -> Option<Self> {
        let headers = target["headers"].as_object()?;
        match target.get("catalog_profile") {
            None if headers.contains_key("authorization") => Some(Self::Authenticated),
            Some(profile)
                if headers.len() == 1
                    && headers
                        .get("authorization")?
                        .as_str()
                        .is_some_and(|s| s.starts_with("Bearer ") && s.len() > 7)
                    && target["query"] == "" =>
            {
                match profile.as_str()? {
                    name if name.starts_with("balance_") => {
                        super::balance::Account::parse(name).map(Self::Balance)
                    }
                    "openai" => Some(Self::OpenAi(openai::Pages::default())),
                    "requesty" => Some(Self::Requesty),
                    "bothub_pricing" => Some(Self::BothubPricing),
                    _ => None,
                }
            }
            Some(profile) if headers.is_empty() && target["query"] == "" => {
                match profile.as_str()? {
                    "cloud_ru" => Some(Self::CloudRu),
                    "aitunnel" => Some(Self::AiTunnel),
                    _ => None,
                }
            }
            _ => None,
        }
    }

    pub(crate) fn normalize(&mut self, body: Vec<u8>) -> Option<Page> {
        let rows = match self {
            Self::Balance(account) => return account.project(&body).map(Page::Complete),
            Self::OpenAi(pages) => return pages.push(&body),
            Self::Authenticated => return Some(Page::Complete(body)),
            Self::BothubPricing => bothub_pricing(&serde_json::from_slice(&body).ok()?)?,
            Self::Requesty => requesty(&serde_json::from_slice(&body).ok()?)?,
            Self::CloudRu => cloud_ru(&serde_json::from_slice(&body).ok()?)?,
            Self::AiTunnel => aitunnel(&serde_json::from_slice(&body).ok()?)?,
        };
        finish(rows, matches!(self, Self::Requesty))
    }
}

fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id.chars().count() <= 255
        && !id
            .chars()
            .any(|c| c.is_control() || c.is_whitespace() || c == '*')
}

fn finish(rows: Vec<Value>, allow_empty: bool) -> Option<Page> {
    if rows.is_empty() && !allow_empty {
        return None;
    }
    // One ID denotes one route, including across page boundaries.
    let mut seen = HashSet::new();
    for row in &rows {
        let id = row["id"].as_str()?;
        if !valid_id(id) || !seen.insert(id) {
            return None;
        }
    }
    let mut list = json!({"object": "list"});
    list["data"] = Value::Array(rows);
    serde_json::to_vec(&list).ok().map(Page::Complete)
}

// A web variant alone says nothing about account API charges. BotHub lists
// unmetered chat variants with the :free ID and two explicit empty charge lists.
fn bothub_pricing(raw: &Value) -> Option<Vec<Value>> {
    if raw["platform"] != "API_COMPLETIONS" {
        return None;
    }
    raw["models"]
        .as_array()?
        .iter()
        .map(|row| {
            let id = row["id"].as_str()?;
            let free = id.ends_with(":free")
                && contains(&row["features"], "TEXT_TO_TEXT")
                && row["prices"].as_array().is_some_and(Vec::is_empty)
                && row["generationPrices"]
                    .as_array()
                    .is_some_and(Vec::is_empty)
                && row["isDiscounted"] == false
                && row["discount"].as_f64() == Some(1.0)
                && row.get("schedule").is_none();
            Some(json!({"id":id, "free_chat":free}))
        })
        .collect()
}

fn contains(values: &Value, target: &str) -> bool {
    values
        .as_array()
        .is_some_and(|items| items.iter().any(|v| v == target))
}

// Reference prices only. Preserve tiers and native fields in provider_metadata.
// Never convert missing rates to zero or derive eligibility for the free pool.
fn pricing(meta: &Value, fields: &[(&str, &str)]) -> Value {
    let mut rates = json!({"currency":"RUB"});
    for &(source, key) in fields {
        let value = &meta[source];
        if value.as_f64().is_some_and(|n| n >= 0.0) {
            rates[key] = value.clone();
        }
    }
    rates
}

// Requesty publishes per-token prices at the top level and at each context threshold.
// Only collapse an unconditional, completely zero tariff into the common flat format.
// Keep the original tariff, data policy and model limits in provider_metadata.
fn requesty_zero_rates(row: &Value) -> bool {
    let zero = |v: &Value| v.as_f64() == Some(0.0);
    zero(&row["input_price"])
        && zero(&row["output_price"])
        && row.as_object().is_some_and(|fields| {
            fields
                .iter()
                .all(|(key, value)| !key.ends_with("_price") || zero(value))
        })
}

fn requesty(raw: &Value) -> Option<Vec<Value>> {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .ok()?
        .as_secs();
    let mut rows = Vec::new();
    for meta in raw["data"].as_array()? {
        let active = meta["api"] == "chat"
            && meta["supports_output_text"] == true
            && (meta["retires"].is_null() || meta["retires"].as_u64().is_some_and(|end| end > now));
        let mut inputs = vec!["text"];
        if meta["supports_vision"] == true {
            inputs.push("image");
        }
        let mut parameters = Vec::new();
        for (flag, parameter) in [
            ("supports_tool_calling", "tools"),
            ("supports_output_json_schema", "json_schema"),
            ("supports_output_json_object", "response_format"),
            ("supports_reasoning", "reasoning"),
        ] {
            if meta[flag] == true {
                parameters.push(parameter);
            }
        }
        let zero = active
            && requesty_zero_rates(meta)
            && meta["pricing_adjustments"].is_null()
            && meta["discount_percentage"].is_null()
            && meta.get("pricing").is_none_or(|rates| {
                rates
                    .as_array()
                    .is_some_and(|tiers| !tiers.is_empty() && tiers.iter().all(requesty_zero_rates))
            });
        rows.push(json!({
            "id":meta["id"].as_str()?,
            "endpoints":active.then_some("chat/completions").into_iter().collect::<Vec<_>>(),
            "architecture":{"input_modalities":inputs,"output_modalities":["text"]},
            "supported_parameters":parameters,"context_length":meta["context_window"],
            "reasoning":meta["reasoning"],
            "max_output_tokens":meta["max_output_tokens"],"created":meta["created"],
            "pricing":if zero {json!({"input":0,"output":0})} else {json!({})},
            "provider_metadata":meta,
        }));
    }
    Some(rows)
}

fn cloud_ru(raw: &Value) -> Option<Vec<Value>> {
    let mut rows = Vec::new();
    for item in raw["data"].as_array()? {
        let id = item["id"].as_str()?;
        let meta = &item["metadata"];
        let method = match meta["type"].as_str()? {
            "llm" | "image+text-to-text" if id != "auto" => "chat/completions",
            "embedder" => "embeddings",
            "rerank" => "rerank",
            _ => continue,
        };
        let path = format!("/v1/{method}");
        let active = meta["endpoints"]
            .as_array()?
            .iter()
            .any(|e| e["method"] == "POST" && e["path"] == path)
            && contains(&meta["input_modalities"], "text")
            && match method {
                "chat/completions" => contains(&meta["output_modalities"], "text"),
                "embeddings" => contains(&meta["output_modalities"], "embedding"),
                _ => true,
            };
        let mut parameters = Vec::new();
        if method == "chat/completions" {
            for (field, name) in [
                ("function_calling", "tools"),
                ("structure_output", "structured_outputs"),
                ("reasoning", "reasoning"),
            ] {
                if item[field] == true {
                    parameters.push(name);
                }
            }
        }
        rows.push(json!({
            "id":id, "endpoints":active.then_some(method).into_iter().collect::<Vec<_>>(),
            "context_length":item["context_length"], "supported_parameters":parameters,
            "architecture":{"input_modalities":meta["input_modalities"],"output_modalities":meta["output_modalities"]},
            "pricing": pricing(meta, &[
                ("prompt_tokens_cost","input_per_million"), ("generated_tokens_cost","output_per_million"),
                ("cache_read_tokens_cost","cache_read_per_million"), ("cache_write_tokens_cost","cache_write_per_million"),
                ("cache_write_5m_tokens_cost","cache_write_5m_per_million"), ("cache_write_1h_tokens_cost","cache_write_1h_per_million")
            ]),
            "provider_metadata":item,
        }));
    }
    Some(rows)
}

fn aitunnel(raw: &Value) -> Option<Vec<Value>> {
    let mut rows = Vec::new();
    for (group, method, output) in [
        ("chat", "chat/completions", "text"),
        ("embeddings", "embeddings", "embedding"),
        ("rerank", "rerank", "rerank"),
        ("images", "images/generations", "image"),
    ] {
        let Some(group_data) = raw.get(group) else {
            continue;
        };
        for (id, meta) in group_data.as_object()? {
            meta.as_object()?;
            let modalities = &meta["modalities"];
            let active = ["hidden", "unavailable"]
                .iter()
                .all(|k| meta.get(k).is_none_or(|v| v == false))
                && (group != "images" || meta["supports_generation"] == true)
                && contains(&modalities["output"], output)
                && contains(&modalities["input"], "text");
            let mut parameters = Vec::new();
            for (field, name) in [
                ("supports_tools", "tools"),
                ("supports_reasoning", "reasoning"),
            ] {
                if meta[field] == true {
                    parameters.push(name);
                }
            }
            let mut rates = pricing(
                meta,
                &[
                    ("prompt_cost", "input_per_million"),
                    ("completion_cost", "output_per_million"),
                    ("search_cost", "per_search"),
                    ("min_price_per_image", "min_per_image"),
                    ("max_price_per_image", "max_per_image"),
                ],
            );
            if meta["cache_discount"]
                .as_f64()
                .is_some_and(|v| (0.0..=1.0).contains(&v))
            {
                rates["cache_read_discount"] = meta["cache_discount"].clone();
            }
            if let Some(tiers) = meta["price_tiers"].as_array() {
                let mut bands = Vec::new();
                for tier in tiers {
                    let mut band = pricing(
                        tier,
                        &[
                            ("prompt_cost", "input_per_million"),
                            ("completion_cost", "output_per_million"),
                        ],
                    );
                    band["min_input_tokens"] = tier["min_prompt_tokens"].as_u64()?.into();
                    bands.push(band);
                }
                rates["tiers"] = Value::Array(bands);
            }
            rows.push(json!({
                "id":id, "endpoints":active.then_some(method).into_iter().collect::<Vec<_>>(),
                "architecture":{"input_modalities":modalities["input"],"output_modalities":modalities["output"]},
                "context_length":meta["context_size"], "max_output_tokens":meta["max_output"], "created":meta["created"],
                "supported_parameters":parameters, "pricing":rates, "provider_metadata":meta,
            }));
        }
    }
    Some(rows)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bothub_free_chat_requires_an_unconditional_account_offer() {
        let offer = json!({"id":"example:free", "features":["TEXT_TO_TEXT"],
            "prices":[], "generationPrices":[], "discount":1, "isDiscounted":false});
        let tariff = |rows: Value| json!({"platform":"API_COMPLETIONS", "models":rows});
        let normalize =
            |rows: Value| Catalog::BothubPricing.normalize(tariff(rows).to_string().into_bytes());
        assert_eq!(
            bothub_pricing(&tariff(json!([offer]))).unwrap(),
            [json!({"id":"example:free","free_chat":true})]
        );
        assert!(normalize(json!([offer, offer])).is_none());
        assert!(bothub_pricing(&json!({"platform":"WEB","models":[offer]})).is_none());
        for (field, value) in [
            ("id", json!("example")),
            ("features", json!(["EMBEDDING"])),
            ("prices", json!([{"key":"input","caps":1}])),
            ("generationPrices", json!([{"caps":1}])),
            ("prices", Value::Null),
            ("isDiscounted", json!(true)),
            ("discount", json!(0)),
            ("schedule", json!({})),
        ] {
            let mut row = offer.clone();
            row[field] = value;
            assert_eq!(
                bothub_pricing(&tariff(json!([row]))).unwrap()[0]["free_chat"],
                false,
                "{field}"
            );
        }
    }

    #[test]
    fn openai_requires_a_scoped_bearer_and_a_complete_list() {
        let grant = json!({"catalog_profile":"openai","headers":{"authorization":"Bearer test"},"query":""});
        assert!(Catalog::from_grant(&grant).is_some());
        for raw in [
            json!({"object":"error","data":[]}),
            json!({"object":"list","data":[],"error":{"message":"invalid key"}}),
            json!({"object":"list","data":[{"id":"a","object":"error"}]}),
            json!({"object":"list","data":[{"id":"b"}],"first_id":"a"}),
            json!({"object":"list","data":[],"has_more":true}),
            json!({"object":"list","data":[],"has_more":null}),
            json!({"object":"list","data":[{"id":"a"}],"last_id":"a"}),
            json!({"object":"list","data":[{"id":"a"}],"has_more":"false"}),
            json!({"object":"list","data":[{"id":"a"}],"last_id":"b","has_more":true}),
            json!({"object":"list","data":[{"id":"a"},{"id":"a"}]}),
            json!({"object":"list","data":[{"id":"a"},{"id":"wrong id"}]}),
        ] {
            assert!(
                Catalog::from_grant(&grant)
                    .unwrap()
                    .normalize(raw.to_string().into_bytes())
                    .is_none()
            );
        }
    }

    #[test]
    fn openai_never_publishes_a_truncated_list() {
        let start = || Catalog::OpenAi(openai::Pages::default());
        let next = |id: &str| {
            json!({"object":"list","data":[{"id":id}],"has_more":true,"last_id":id})
                .to_string()
                .into_bytes()
        };
        let mut pages = start();
        assert!(matches!(pages.normalize(next("a")), Some(Page::After(_))));
        for body in [
            json!({"object":"list","data":[{"id":"b"}]}),
            json!({"object":"list","data":[],"has_more":false}),
        ] {
            assert!(pages.normalize(body.to_string().into_bytes()).is_none());
        }
        let mut pages = start();
        for n in 1..32 {
            assert!(matches!(
                pages.normalize(next(&n.to_string())),
                Some(Page::After(_))
            ));
        }
        assert!(pages.normalize(next("more")).is_none());
    }

    #[test]
    fn public_grants_reject_unknown_profiles_headers_and_query() {
        for grant in [
            json!({"headers": {}, "query": ""}),
            json!({"catalog_profile":"openai","headers":{}, "query":""}),
            json!({"catalog_profile":"openai","headers":{"authorization":"Bearer test"},"query":"after=private"}),
            json!({"catalog_profile":"bothub_pricing","headers":{}, "query":""}),
            json!({"catalog_profile":"requesty","headers":{}, "query":""}),
            json!({"catalog_profile":"requesty","headers":{"x-title":"test"}, "query":""}),
            json!({"catalog_profile":"requesty","headers":{"authorization":"Bearer test"}, "query":"key=bad"}),
            json!({"catalog_profile":"other", "headers":{}, "query":""}),
            json!({"catalog_profile":"cloud_ru","headers":{"authorization":"test"}, "query":""}),
            json!({"catalog_profile":"aitunnel","headers":{}, "query":"token=test"}),
        ] {
            assert!(Catalog::from_grant(&grant).is_none());
        }
    }

    #[test]
    fn reject_ambiguous_ids_and_unrecognized_envelopes() {
        for raw in [
            json!({"chat":{"same":{}},"embeddings":{"same":{}}}),
            json!({"chat":{" x":{}}}),
            json!({"data":[{"id":"x"}]}),
            json!({"chat":[]}),
        ] {
            assert!(
                Catalog::AiTunnel
                    .normalize(raw.to_string().into_bytes())
                    .is_none()
            );
        }
    }

    #[test]
    fn cloud_requires_a_matching_post_even_for_a_known_type() {
        let raw = json!({"data":[
            {"id":"guard","metadata":{"type":"guard"}},
            {"id":"chat","metadata":{"type":"llm","input_modalities":["text"],"output_modalities":["text"],
              "endpoints":[{"method":"GET","path":"/v1/chat/completions"},{"method":"POST","path":"/v1/embeddings"}]}}
        ]});
        let rows = cloud_ru(&raw).expect("valid catalog");
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0]["endpoints"], json!([]));
        assert!(rows[0]["pricing"].get("input_per_million").is_none());
    }
}
