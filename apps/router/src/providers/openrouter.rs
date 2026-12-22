//! Reuse OpenAI chat, responses and embeddings. Rerank uses ranked documents.
use super::openai_compatible::RequestShape;
use serde_json::{Value, json};

pub fn prepare(method: &RequestShape, data: &mut Value) -> Option<()> {
    match method {
        RequestShape::Chat | RequestShape::Responses | RequestShape::Embeddings(_) => Some(()),
        RequestShape::Rerank { count } => {
            let fields = data.as_object_mut()?;
            let documents = fields.remove("passages")?;
            fields.insert("documents".into(), documents);
            fields.insert("top_n".into(), json!(count));
            Some(())
        }
        _ => None,
    }
}

pub fn normalize(method: &RequestShape, reply: &mut Value) -> Option<()> {
    let RequestShape::Rerank { count } = method else {
        return Some(());
    };
    let results = super::ordered(reply.get_mut("results")?, *count)?;
    let scores = results
        .iter_mut()
        .map(|item| item.get_mut("relevance_score").map(Value::take))
        .collect::<Option<Vec<_>>>()?;
    // Only input is metered in rerank. Keep search units distinct from tokens.
    // Do not echo documents or internal provider metadata into the public result.
    let usage = &reply["usage"];
    *reply = json!({"scores":scores,"usage":{
        "prompt_tokens":usage["total_tokens"], "total_tokens":usage["total_tokens"],
        "search_units":usage["search_units"],"cost":usage["cost"]
    }});
    Some(())
}
