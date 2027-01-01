//! Usage is evidence for Billing. Missing counters must never become a free request.
use serde::{Deserialize, Serialize};
use serde_json::Number;

pub fn provider_cost(n: &Number) -> bool {
    linnex_billing_core::amount(n.as_str()).is_ok()
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub struct Usage {
    #[serde(alias = "input_tokens")]
    pub prompt_tokens: u64,
    #[serde(alias = "output_tokens")]
    pub completion_tokens: Option<u64>,
    pub total_tokens: Option<u64>,
    #[serde(alias = "input_tokens_details")]
    pub prompt_tokens_details: Option<PromptDetails>,
    #[serde(alias = "output_tokens_details")]
    pub completion_tokens_details: Option<CompletionDetails>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub search_units: Option<u64>,
    pub cost: Option<Number>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct PromptDetails {
    pub cached_tokens: Option<u64>,
    pub cache_write_tokens: Option<u64>,
    pub cache_write_5m_tokens: Option<u64>,
    pub cache_write_1h_tokens: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cache_write_tokens_details: Option<ResponseWrites>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ResponseWrites {
    pub ttl_30m_tokens: u64,
    pub ttl_12h_tokens: u64,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct CompletionDetails {
    pub reasoning_tokens: Option<u64>,
}

impl Usage {
    pub fn parse(value: &serde_json::Value) -> Option<Self> {
        let usage: Self = serde_json::from_value(value.clone()).ok()?;
        if usage.cost.as_ref().is_some_and(|n| !provider_cost(n)) {
            return None;
        }
        linnex_billing_core::validate_totals(
            usage.prompt_tokens,
            usage.completion_tokens,
            usage.total_tokens,
            usage
                .completion_tokens_details
                .as_ref()
                .and_then(|d| d.reasoning_tokens),
        )
        .ok()?;
        linnex_billing_core::uncached(usage.prompt_tokens, usage.cache_counts()).ok()?;
        Some(usage)
    }

    pub fn cache_counts(&self) -> linnex_billing_core::Counts {
        let Some(details) = &self.prompt_tokens_details else {
            return [None; 6];
        };
        let split = details.cache_write_tokens_details.as_ref();
        [
            details.cached_tokens,
            details.cache_write_tokens,
            details.cache_write_5m_tokens,
            details.cache_write_1h_tokens,
            split.map(|c| c.ttl_30m_tokens),
            split.map(|c| c.ttl_12h_tokens),
        ]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn responses_writes_require_one_complete_non_overlapping_breakdown() {
        let usage = |split: serde_json::Value| {
            json!({
                "input_tokens":40, "input_tokens_details":{
                    "cached_tokens":32, "cache_write_tokens":5, "cache_write_tokens_details":split
                }
            })
        };
        let mut valid = usage(json!({"ttl_30m_tokens":0, "ttl_12h_tokens":5}));
        assert!(Usage::parse(&valid).is_some());
        valid["input_tokens_details"]["cache_write_1h_tokens"] = json!(5);
        assert!(Usage::parse(&valid).is_none());
        for bad in [
            json!({"ttl_30m_tokens":5}),
            json!({"ttl_30m_tokens":null,"ttl_12h_tokens":5}),
            json!({"ttl_30m_tokens":false,"ttl_12h_tokens":5}),
            json!({"ttl_30m_tokens":0,"ttl_12h_tokens":5,"ttl_24h_tokens":1}),
            json!({"ttl_30m_tokens":1, "ttl_12h_tokens":5}),
            json!({"ttl_30m_tokens":u64::MAX, "ttl_12h_tokens":6}),
        ] {
            assert!(Usage::parse(&usage(bad)).is_none());
        }
    }

    #[test]
    fn cache_partitions_never_increase_prompt_or_total() {
        // Include both sides of every boundary, including all-zero usage and fully cached prompts.
        for input in 0..=6 {
            for read in 0..=7 {
                for short in 0..=7 {
                    for long in 0..=7 {
                        let result = Usage::parse(&json!({
                            "input_tokens":input, "output_tokens":2, "total_tokens":input+2,
                            "input_tokens_details":{
                                "cached_tokens":read, "cache_write_tokens":short+long,
                                "cache_write_tokens_details":{"ttl_30m_tokens":short,"ttl_12h_tokens":long}
                            }
                        }));
                        assert_eq!(result.is_some(), read + short + long <= input);
                        if let Some(usage) = result {
                            assert_eq!(usage.total_tokens, Some(input + 2));
                            assert_eq!(usage.prompt_tokens, input);
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn reject_inconsistent_usage_before_settlement() {
        for input in [
            json!({"prompt_tokens":7,"completion_tokens":2,"total_tokens":8}),
            json!({"prompt_tokens":u64::MAX,"completion_tokens":1}),
            json!({"prompt_tokens":1,"cost":-0.01}),
            json!({"prompt_tokens":7,"prompt_tokens_details":{"cache_write_tokens":3,"cache_write_1h_tokens":4}}),
            json!({"prompt_tokens":7,"prompt_tokens_details":{"cache_write_5m_tokens":2}}),
            json!({"input_tokens":1,"output_tokens":2,"output_tokens_details":{"reasoning_tokens":3}}),
            json!({"prompt_tokens":1,"prompt_tokens_details":{"cached_tokens":0.5}}),
        ] {
            assert!(Usage::parse(&input).is_none());
        }
        let input = json!({"prompt_tokens":7,"total_tokens":7,"cost":0});
        assert_eq!(Usage::parse(&input).unwrap().cost, Some(0.into()));
    }

    #[test]
    fn preserve_usd_digits_across_both_json_boundaries() {
        let payload = r#"{"prompt_tokens":3,"cost":0.0123456789012345678912345}"#;
        let usage = Usage::parse(&serde_json::from_str(payload).unwrap()).unwrap();
        let wire = serde_json::to_string(&usage).unwrap();
        assert!(wire.contains(r#""cost":0.0123456789012345678912345"#));
        for value in ["1e-500", "-1e-500", "1e500", r#""0.1""#] {
            let raw = format!(r#"{{"prompt_tokens":3,"cost":{value}}}"#);
            assert!(Usage::parse(&serde_json::from_str(&raw).unwrap()).is_none());
        }
    }

    #[test]
    fn included_tokens_and_absent_counters() {
        let data = |n| json!({"prompt_tokens": 7, "prompt_tokens_details": {"cached_tokens": n, "cache_write_tokens": 2}});
        assert!(Usage::parse(&data(6)).is_none());
        assert!(Usage::parse(&data(-1)).is_none());
        let usage = Usage::parse(&data(5)).unwrap();
        assert_eq!(usage.prompt_tokens, 7);
        assert_eq!(usage.prompt_tokens_details.unwrap().cached_tokens, Some(5));
        assert!(
            Usage::parse(&json!({"prompt_tokens":1}))
                .unwrap()
                .prompt_tokens_details
                .is_none()
        );
        assert!(Usage::parse(&json!({})).is_none());
    }
}
