//! Опция сессии `model`: модели чата компании из реестра flows и модель ходов сессии.
//!
//! Значение пункта — JSON `Option<LLMSelection>`: `null` — модель компании по умолчанию,
//! объект — пара провайдер/модель. Id моделей содержат `/` и `:`, поэтому пара не склеивается
//! в строку с разделителем.

use agent_client_protocol as acp;
use linnex_core::contract::LLMSelection;
use linnex_core::platform_client::PlatformApi;
use serde::Deserialize;

pub const MODEL_OPTION_ID: &str = "model";

const COMPANY_DEFAULT_LABEL: &str = "Модель компании по умолчанию";

#[derive(Debug, Clone, PartialEq)]
pub struct ModelChoice {
    pub selection: LLMSelection,
    pub label: String,
}

#[derive(Deserialize)]
struct RegistryGroup {
    provider: LabeledItem,
    models: Vec<RegistryItem>,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum RegistryItem {
    Id(String),
    Labeled(LabeledItem),
}

#[derive(Deserialize)]
struct LabeledItem {
    value: String,
    label: String,
    unavailable_reason: Option<String>,
}

impl From<RegistryItem> for LabeledItem {
    fn from(item: RegistryItem) -> Self {
        match item {
            RegistryItem::Id(id) => Self {
                value: id.clone(),
                label: id,
                unavailable_reason: None,
            },
            RegistryItem::Labeled(item) => item,
        }
    }
}

impl LabeledItem {
    // ACP cannot disable a select option. Filter locked entries out of the choices.
    fn selectable(self) -> Result<Option<(String, String)>, String> {
        if self.value.is_empty() || self.value.trim() != self.value || self.label.trim().is_empty()
        {
            return Err("invalid model catalog id or label".into());
        }
        Ok(self
            .unavailable_reason
            .is_none()
            .then_some((self.value, self.label)))
    }
}

pub async fn load_catalog(api: &PlatformApi) -> Result<Vec<ModelChoice>, String> {
    catalog_choices(
        api.chat_model_groups()
            .await
            .map_err(|err| err.to_string())?,
    )
}

fn catalog_choices(groups: Vec<serde_json::Value>) -> Result<Vec<ModelChoice>, String> {
    let mut choices = Vec::new();
    for raw in groups {
        let group: RegistryGroup =
            serde_json::from_value(raw).map_err(|_| "invalid chat model group")?;
        let Some((provider, provider_label)) = group.provider.selectable()? else {
            continue;
        };
        for item in group.models {
            let Some((model, model_label)) = LabeledItem::from(item).selectable()? else {
                continue;
            };
            if provider == "linnex_llm" && model == "auto" {
                continue;
            }
            choices.push(ModelChoice {
                label: format!("{provider_label} · {model_label}"),
                selection: LLMSelection {
                    provider: provider.clone(),
                    model,
                },
            });
        }
    }
    Ok(choices)
}

fn is_offered(choices: &[ModelChoice], selection: &LLMSelection) -> bool {
    choices.iter().any(|choice| &choice.selection == selection)
}

fn encode(selection: Option<&LLMSelection>) -> Result<String, String> {
    serde_json::to_string(&selection).map_err(|err| format!("model option value: {err}"))
}

/// Значение из `session/set_config_option`; модель вне каталога компании — ошибка.
pub fn decode(value: &str, choices: &[ModelChoice]) -> Result<Option<LLMSelection>, String> {
    let selection = serde_json::from_str::<Option<LLMSelection>>(value)
        .map_err(|err| format!("model option value {value}: {err}"))?;
    validate_selection(selection.as_ref(), choices)?;
    Ok(selection)
}

pub fn validate_selection(
    selection: Option<&LLMSelection>,
    choices: &[ModelChoice],
) -> Result<(), String> {
    if let Some(pin) = selection.filter(|pin| !is_offered(choices, pin)) {
        return Err(format!(
            "Модель {} · {} недоступна. Выберите другую модель или настройку компании.",
            pin.provider, pin.model
        ));
    }
    Ok(())
}

pub fn config_option(
    choices: &[ModelChoice],
    current: Option<&LLMSelection>,
) -> Result<acp::SessionConfigOption, String> {
    let mut options = vec![acp::SessionConfigSelectOption::new(
        encode(None)?,
        COMPANY_DEFAULT_LABEL,
    )];
    // Keep the actual current value visible. Setting it again or sending a turn
    // still requires a selectable entry in the company catalog.
    if let Some(pin) = current.filter(|pin| !is_offered(choices, pin)) {
        options.push(acp::SessionConfigSelectOption::new(
            encode(Some(pin))?,
            format!("Недоступна · {} · {}", pin.provider, pin.model),
        ));
    }
    for choice in choices {
        options.push(acp::SessionConfigSelectOption::new(
            encode(Some(&choice.selection))?,
            choice.label.clone(),
        ));
    }
    Ok(
        acp::SessionConfigOption::select(MODEL_OPTION_ID, "Модель", encode(current)?, options)
            .category(acp::SessionConfigOptionCategory::Model),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn selection(provider: &str, model: &str) -> LLMSelection {
        LLMSelection {
            provider: provider.into(),
            model: model.into(),
        }
    }

    fn choices() -> Vec<ModelChoice> {
        vec![
            ModelChoice {
                selection: selection("openai", "gpt-4o"),
                label: "OpenAI · gpt-4o".into(),
            },
            ModelChoice {
                selection: selection("linnex_llm", "openrouter:qwen/qwen3"),
                label: "Linnex LLMs · OpenRouter / qwen/qwen3".into(),
            },
        ]
    }

    #[test]
    fn grouped_catalog_excludes_locks_and_duplicate_auto() {
        let options = catalog_choices(vec![
            serde_json::json!({
                "provider": {"value":"openai", "label":"OpenAI"},
                "models": ["gpt-4o", {"value":"old", "label":"Old", "unavailable_reason":"disabled"}]
            }),
            serde_json::json!({
                "provider":{"value":"other", "label":"Other", "unavailable_reason":"not_connected"},
                "models":["stale"]
            }),
            serde_json::json!({
                "provider":{"value":"linnex_llm", "label":"Linnex LLMs", "kind":"virtual"},
                "models":["auto", {"value":"openrouter:qwen/qwen3", "label":"OpenRouter / qwen/qwen3", "kind":"free_model"}]
            }),
        ]).unwrap();
        assert_eq!(options, choices());
        for blocked in [selection("openai", "old"), selection("other", "stale")] {
            assert!(decode(&encode(Some(&blocked)).unwrap(), &options).is_err());
        }
    }

    #[test]
    fn malformed_registry_items_are_errors() {
        for item in [
            serde_json::json!({"value": "x"}),
            serde_json::json!(42),
            serde_json::json!(""),
        ] {
            assert!(catalog_choices(vec![
                serde_json::json!({"provider": {"value":"openai", "label":"OpenAI"}, "models": [item]})
            ])
            .is_err());
        }
        assert!(catalog_choices(vec![serde_json::json!("openai")]).is_err());
    }

    #[test]
    fn values_roundtrip_and_unknown_model_rejected() {
        let choices = choices();
        let option = config_option(&choices, Some(&choices[1].selection)).unwrap();
        let wire = serde_json::to_value(&option).unwrap();
        assert_eq!(wire["category"], "model");
        assert_eq!(wire["type"], "select");
        let values: Vec<String> = wire["options"]
            .as_array()
            .unwrap()
            .iter()
            .map(|item| item["value"].as_str().unwrap().to_string())
            .collect();
        assert_eq!(values.len(), 3);
        assert_eq!(values[0], "null");
        assert_eq!(wire["currentValue"], values[2]);
        assert_eq!(decode(&values[0], &choices).unwrap(), None);
        assert_eq!(
            decode(&values[2], &choices).unwrap(),
            Some(selection("linnex_llm", "openrouter:qwen/qwen3"))
        );
        let foreign = serde_json::to_string(&selection("openai", "o9")).unwrap();
        assert!(decode(&foreign, &choices).is_err());
        assert!(decode("gpt-4o", &choices).is_err());
    }

    #[test]
    fn unavailable_pin_remains_current_but_cannot_send_until_explicit_change() {
        let saved = selection("openai", "gone");
        for available in [choices(), vec![]] {
            let option = config_option(&available, Some(&saved)).unwrap();
            let wire = serde_json::to_value(option).unwrap();
            assert_eq!(wire["currentValue"], encode(Some(&saved)).unwrap());
            assert_eq!(wire["options"][1]["value"], wire["currentValue"]);
            assert!(wire["options"][1]["name"]
                .as_str()
                .unwrap()
                .contains("Недоступна"));
            assert!(validate_selection(Some(&saved), &available).is_err());
            assert!(decode(wire["currentValue"].as_str().unwrap(), &available).is_err());
            assert_eq!(decode("null", &available).unwrap(), None);
        }
        assert!(catalog_choices(vec![
            serde_json::json!({"provider":"openai","models":["gpt-4o"]})
        ])
        .is_err());
    }
}
