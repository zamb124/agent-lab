use crate::{gateway::field, sdk, syntax};
use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::collections::BTreeMap;

fn fields(schema: &Value, prefix: &str, items: &mut Vec<Value>) {
    let Some(properties) = schema["properties"].as_object() else {
        return;
    };
    for (name, prop) in properties {
        let path = format!("{prefix}{name}");
        let required = schema["required"]
            .as_array()
            .is_some_and(|a| a.iter().any(|k| k == name));
        let kind = match &prop["type"] {
            Value::String(s) => s.clone(),
            Value::Array(values) => values
                .iter()
                .filter_map(Value::as_str)
                .collect::<Vec<_>>()
                .join(" | "),
            _ if prop["properties"].is_object() => "object".into(),
            _ => "any".into(),
        };
        items.push(json!({"name":name,"path":path,"required":required,"type":kind,
            "description":prop["description"].as_str().unwrap_or_default(),"has_default":prop.get("default").is_some(),
            "default_value":prop["default"],"enum_values":prop["enum"]}));
        fields(prop, &format!("{path}."), items);
        fields(&prop["items"], &format!("{path}[]."), items);
    }
}
fn example(f: &Value, lang: &str) -> String {
    let v = if f["has_default"] == true {
        f["default_value"].clone()
    } else if let Some(first) = f["enum_values"].get(0) {
        first.clone()
    } else {
        match f["type"].as_str().unwrap_or_default() {
            "object" => json!({}),
            "array" => json!([]),
            "boolean" => json!(true),
            "number" | "integer" => json!(1),
            _ => json!(""),
        }
    };
    match (lang, &v) {
        ("python", Value::Bool(b)) => if *b { "True" } else { "False" }.into(),
        ("python", Value::Null) => "None".into(),
        ("go", Value::Null) => "nil".into(),
        ("go", Value::Array(_)) => "[]any{}".into(),
        ("go", Value::Object(_)) => "map[string]any{}".into(),
        ("csharp", Value::Array(_)) => "new object[] {}".into(),
        ("csharp", Value::Object(_)) => "new Dictionary<string, object?>()".into(),
        _ => v.to_string(),
    }
}
fn describe(def: &Value, lang: &str, ns: &str, method: &str) -> Result<Value> {
    let name = field(def, "name")?;
    let description = field(def, "description")?;
    let label = format!("{ns}.{method}");
    let mut inputs = Vec::new();
    let mut outputs = Vec::new();
    fields(&def["input_schema"], "", &mut inputs);
    fields(&def["output_schema"], "", &mut outputs);
    let mut params = Vec::new();
    let mut samples = Vec::new();
    for f in inputs.iter().filter(|f| f["path"] == f["name"]) {
        let key = field(f, "name")?;
        let optional = f["required"] != true;
        params.push(format!(
            "{key}{}: {}",
            if optional { "?" } else { "" },
            field(f, "type")?
        ));
        if optional {
            continue;
        }
        let val = example(f, lang);
        samples.push(match lang {
            "python" => format!("{key}={val}"),
            "go" => format!("\"{key}\": {val}"),
            "csharp" => format!("[\"{key}\"] = {val}"),
            _ => format!("{key}: {val}"),
        });
    }
    let call = |args: String| match lang {
        "python" => format!("await {label}({args})"),
        "go" => format!("{label}(map[string]any{{{args}}})"),
        "csharp" => format!("await {label}(new Dictionary<string, object?> {{ {args} }})"),
        _ => format!("await {label}({{{args}}})"),
    };
    let signature = match lang {
        "go" => format!("{} (any, error)", call("...".into())),
        "csharp" => call("...".into()),
        _ => call(params.join(", ")),
    };
    let insert = call(samples.join(", "));
    let mut doc =
        format!("## `{name}`\n\n{description}\n\nSDK: `{label}`\n\nSignature: `{signature}`\n");
    for (heading, values) in [("Parameters", &inputs), ("Returns", &outputs)] {
        doc.push_str(&format!("\n### {heading}\n\n"));
        for f in values {
            doc.push_str(&format!(
                "- `{}` ({}) {}\n",
                field(f, "path")?,
                field(f, "type")?,
                f["description"].as_str().unwrap_or_default()
            ));
        }
    }
    Ok(
        json!({"capability_name":name,"namespace":ns,"method":method,"label":label,"title":def["title"],"description":description,
        "signature":signature,"insert_text":insert,"documentation":doc,"tags":def["tags"],"input_schema":def["input_schema"],
        "output_schema":def["output_schema"],"input_fields":inputs,"output_fields":outputs}),
    )
}
fn descriptions(manifest: &Value, lang: &str) -> Result<Vec<Value>> {
    let defs = manifest["capabilities"]
        .as_array()
        .context("missing capabilities")?
        .iter()
        .map(|def| Ok((field(def, "name")?, def)))
        .collect::<Result<BTreeMap<_, _>>>()?;
    let mut methods = Vec::new();
    for (ns, bindings) in sdk::bindings(manifest)? {
        for (method, name) in bindings {
            let def = defs[&*name];
            let method = if matches!(lang, "go" | "csharp") {
                sdk::member(&method)?
            } else {
                method
            };
            methods.push(describe(def, lang, &ns, &method)?);
        }
    }
    Ok(methods)
}

/// Keep schemas in the manifest only. The editor and generator share the
/// exact same method names, signatures, examples and field descriptions.
pub fn codegen_snapshot(manifest: Value, lang: &str) -> Result<Value> {
    syntax::libraries(lang)?;
    let mut methods = BTreeMap::new();
    for mut method in descriptions(&manifest, lang)? {
        let name = field(&method, "capability_name")?.to_owned();
        let usage = method.as_object_mut().context("missing SDK method")?;
        usage.retain(|key, _| {
            matches!(
                key.as_str(),
                "label" | "signature" | "insert_text" | "documentation"
            )
        });
        methods.insert(name, method);
    }
    let mut result = json!({"methods":methods});
    result["manifest"] = manifest;
    Ok(result)
}

pub fn documentation(manifest: Value, language: Option<&str>) -> Result<Value> {
    let lang = language.unwrap_or("python");
    let (modules, builtins) = syntax::libraries(lang)?;
    let methods = descriptions(&manifest, lang)?;
    let mut groups = Vec::new();
    let entry = match lang {
        "python" => "async def run(args, state):\n    return args",
        "javascript" | "typescript" => "async function run(args, state) { return args; }",
        "go" => {
            "func run(args map[string]any, state map[string]any) (any, error) { return args, nil }"
        }
        "csharp" => {
            "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state) { return await Task.FromResult<object?>(args); }"
        }
        _ => unreachable!(),
    };
    let code_list = |items: &std::collections::BTreeSet<String>| {
        items
            .iter()
            .map(|item| format!("`{item}`"))
            .collect::<Vec<_>>()
            .join(", ")
    };
    let mut namespaces = String::from("\n## SDK namespaces\n");
    let mut markdown = format!(
        "# Capability API\n\nLanguage: `{lang}`\n\n~~~{lang}\n{entry}\n~~~\n\n## Imports\n\n{}\n",
        code_list(modules)
    );
    if let Some(names) = builtins {
        markdown.push_str(&format!("\nBuiltins: {}\n", code_list(names)));
    }
    for group in methods.chunk_by(|a, b| a["namespace"] == b["namespace"]) {
        let ns = field(&group[0], "namespace")?;
        let members = group
            .iter()
            .map(|m| field(m, "method"))
            .collect::<Result<Vec<_>>>()?;
        let names = group
            .iter()
            .map(|m| field(m, "capability_name"))
            .collect::<Result<Vec<_>>>()?;
        let kind = format!("{lang} SDK namespace");
        let namespaced = members.join("`, `");
        namespaces.push_str(&format!("- `{ns}` ({kind}): `{namespaced}`\n"));
        if ns == "http" {
            let http = members
                .iter()
                .map(|m| format!("`{ns}.{m}`"))
                .collect::<Vec<_>>()
                .join(", ");
            markdown.push_str(&format!("\nHTTP via SDK: {http}\n"));
        }
        groups.push(json!({"name":ns,"type":kind,"methods":members,"capability_names":names}));
    }
    markdown.push_str(&namespaces);
    for method in &methods {
        markdown.push_str(&format!(
            "\n{}\n\n~~~{lang}\n{}\n~~~\n",
            field(method, "documentation")?,
            field(method, "insert_text")?
        ));
        for (label, schema) in [("Input", "input_schema"), ("Output", "output_schema")] {
            markdown.push_str(&format!(
                "\n### {label} JSON Schema\n\n~~~json\n{}\n~~~\n",
                method[schema]
            ));
        }
    }
    Ok(
        json!({"version":manifest["version"],"language":language,"markdown":markdown,"capabilities":methods,"namespaces":groups}),
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn documentation_lists_the_runtime_libraries() {
        for (language, modules) in [
            (
                "python",
                &[
                    "csv",
                    "pandas",
                    "urllib.parse",
                    "hmac",
                    "secrets",
                    "zipfile",
                    "bs4",
                    "struct",
                    "FlowInterrupt",
                    "frozenset",
                    "hash",
                    "slice",
                ][..],
            ),
            (
                "javascript",
                &[
                    "lodash",
                    "csv-parse/sync",
                    "uuid",
                    "date-fns",
                    "JSON",
                    "ArrayBuffer",
                    "Uint8Array",
                    "Intl",
                    "crypto",
                    "BigInt",
                    "structuredClone",
                ],
            ),
            ("go", &["encoding/json", "encoding/xml"]),
            (
                "csharp",
                &[
                    "System.Text.Json",
                    "System.Xml.Linq",
                    "System.Collections.Immutable",
                ],
            ),
        ] {
            let result = documentation(json!({"capabilities":[]}), Some(language)).unwrap();
            let markdown = result["markdown"].as_str().unwrap();
            for module in modules {
                assert!(
                    markdown.contains(&format!("`{module}`")),
                    "{language}: {module}"
                );
            }
            assert!(!markdown.contains("`fetch`"));
        }
    }

    #[test]
    fn all_builtins_have_editor_bindings() {
        let definitions: Value =
            serde_json::from_str(include_str!("../capabilities.json")).unwrap();
        for lang in ["python", "javascript", "typescript", "go", "csharp"] {
            let result = documentation(
                json!({"version":"test","capabilities":definitions}),
                Some(lang),
            )
            .unwrap();
            let expected = definitions
                .as_array()
                .unwrap()
                .iter()
                .filter(|v| v["languages"].as_array().unwrap().iter().any(|s| s == lang))
                .count();
            assert_eq!(result["capabilities"].as_array().unwrap().len(), expected);
            let markdown = result["markdown"].as_str().unwrap();
            assert!(markdown.contains(&format!("Language: `{lang}`")));
            assert!(markdown.contains("## Imports"));
            assert_eq!(markdown.matches("\nSDK: `").count(), expected);
            assert_eq!(markdown.matches("\nSignature: `").count(), expected);
            for namespace in result["namespaces"].as_array().unwrap() {
                let name = namespace["name"].as_str().unwrap();
                let kind = namespace["type"].as_str().unwrap();
                assert!(markdown.contains(&format!("- `{name}` ({kind}):")));
            }
            for heading in [
                "Parameters",
                "Returns",
                "Input JSON Schema",
                "Output JSON Schema",
            ] {
                assert_eq!(
                    markdown.matches(&format!("\n### {heading}\n")).count(),
                    expected
                );
            }
        }
    }
}
