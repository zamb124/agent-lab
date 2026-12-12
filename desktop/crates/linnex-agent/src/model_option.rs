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

/// Элемент `ListResponse[str | RegistryProviderOption]` и `ListResponse[str | JsonObject]`
/// реестра flows: голый id или опция с `value` и `label` (виртуальный `linnex_llm`,
/// custom-провайдеры компании, модели бесплатного пула).
#[derive(Deserialize)]
#[serde(untagged)]
enum RegistryItem {
    Id(String),
    Labeled { value: String, label: String },
}

/// Id и подпись элемента реестра; пустой id — ошибка, как и в каталоге платформы.
fn registry_entry(item: serde_json::Value, what: &str) -> Result<(String, String), String> {
    let parsed = serde_json::from_value::<RegistryItem>(item.clone())
        .map_err(|_| format!("{what}: unexpected registry item {item}"))?;
    let (value, label) = match parsed {
        RegistryItem::Id(id) => (id.clone(), id),
        RegistryItem::Labeled { value, label } => (value, label),
    };
    if value.is_empty() {
        return Err(format!("{what}: registry item without value: {item}"));
    }
    Ok((value, label))
}

/// Модели чата компании: провайдеры реестра и модели каждого из них.
pub async fn load_catalog(api: &PlatformApi) -> Result<Vec<ModelChoice>, String> {
    let mut choices = Vec::new();
    for provider in api
        .list_chat_providers()
        .await
        .map_err(|err| err.to_string())?
    {
        let (provider, provider_label) = registry_entry(provider, "provider")?;
        for model in api
            .list_chat_models(&provider)
            .await
            .map_err(|err| err.to_string())?
        {
            let (model, model_label) = registry_entry(model, "model")?;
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

/// Сохранённый выбор, если компания всё ещё предлагает эту модель; иначе — модель компании.
pub fn initial_selection(
    choices: &[ModelChoice],
    saved: Option<LLMSelection>,
) -> Option<LLMSelection> {
    saved.filter(|selection| is_offered(choices, selection))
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
    match selection {
        Some(selection) if !is_offered(choices, &selection) => Err(format!(
            "model {} of provider {} is not offered by the company",
            selection.model, selection.provider
        )),
        selection => Ok(selection),
    }
}

pub fn config_option(
    choices: &[ModelChoice],
    current: Option<&LLMSelection>,
) -> Result<acp::SessionConfigOption, String> {
    let mut options = vec![acp::SessionConfigSelectOption::new(
        encode(None)?,
        COMPANY_DEFAULT_LABEL,
    )];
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
                label: "openai · gpt-4o".into(),
            },
            ModelChoice {
                selection: selection("linnex_llm", "openrouter:qwen/qwen3"),
                label: "Linnex LLMs · openrouter / qwen/qwen3".into(),
            },
        ]
    }

    #[test]
    fn registry_items_of_both_shapes_parse() {
        assert_eq!(
            registry_entry(serde_json::json!("openai"), "provider").unwrap(),
            ("openai".to_string(), "openai".to_string())
        );
        let virtual_provider = serde_json::json!({
            "value": "linnex_llm", "label": "Linnex LLMs", "kind": "virtual"
        });
        assert_eq!(
            registry_entry(virtual_provider, "provider").unwrap(),
            ("linnex_llm".to_string(), "Linnex LLMs".to_string())
        );
        let free_model = serde_json::json!({
            "value": "openrouter:qwen/qwen3", "label": "openrouter / qwen/qwen3",
            "kind": "free_model", "score": 41.5
        });
        assert_eq!(
            registry_entry(free_model, "model").unwrap().0,
            "openrouter:qwen/qwen3"
        );
    }

    #[test]
    fn malformed_registry_items_are_errors() {
        assert!(registry_entry(serde_json::json!({"value": "x"}), "model").is_err());
        assert!(registry_entry(serde_json::json!(42), "model").is_err());
        assert!(registry_entry(serde_json::json!(""), "model").is_err());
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
    fn saved_selection_survives_only_while_offered() {
        let choices = choices();
        assert_eq!(
            initial_selection(&choices, Some(selection("openai", "gpt-4o"))),
            Some(selection("openai", "gpt-4o"))
        );
        assert_eq!(
            initial_selection(&choices, Some(selection("openai", "gone"))),
            None
        );
        assert_eq!(
            initial_selection(&[], Some(selection("openai", "gpt-4o"))),
            None
        );
    }
}
