//! Visualization tools operate on versioned documents. Office owns the file format and ACLs.
use crate::{
    files::attach,
    gateway::{Gateway, field},
};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::sync::LazyLock;

fn basename(title: &str) -> String {
    static UNSAFE: LazyLock<regex::Regex> =
        LazyLock::new(|| regex::Regex::new(r"[^\p{L}\p{N}._ -]+").unwrap());
    if title.contains(['/', '\\']) {
        return "visualization".into();
    }
    let name = UNSAFE.replace_all(title.trim(), "_");
    let base = name.trim_matches([' ', '.', '_']);
    let base = if base.to_ascii_lowercase().ends_with(".viz") {
        &base[..base.len() - 4]
    } else {
        base
    };
    if base.is_empty() {
        "visualization".into()
    } else {
        let mut end = base.len().min(220);
        while !base.is_char_boundary(end) {
            end -= 1;
        }
        base[..end].trim_end().into()
    }
}

fn patch(doc: &mut Value, args: &Value) {
    if !args["title"].is_null() {
        doc["title"] = args["title"].clone();
    }
    if !args["spec"].is_null() {
        doc["spec"] = args["spec"].clone();
    } else {
        for key in ["source", "option"] {
            if !args[key].is_null() {
                doc["spec"][key] = args[key].clone();
            }
        }
    }
}

fn svg(document: &Value) -> Result<String> {
    fn xml(text: &str) -> String {
        text.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
    }
    let title = xml(field(document, "title")?);
    let kind = xml(field(document, "kind")?);
    let engine = xml(field(document, "engine")?);
    let spec = &document["spec"];
    let body = if engine == "mermaid" {
        xml(field(spec, "source")?)
    } else {
        xml(&serde_json::to_string_pretty(&spec["option"])?)
    };
    Ok(format!(
        r##"<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="960" height="640">
<rect width="100%" height="100%" fill="#0f172a"/>
<g font-family="system-ui,sans-serif" fill="#e2e8f0">
<text x="24" y="36" font-size="20">{title}</text>
<text x="24" y="60" font-size="12">{kind} · {engine}</text>
</g>
<foreignObject x="24" y="80" width="912" height="536">
<div xmlns="http://www.w3.org/1999/xhtml" style="color:#cbd5e1;font:12px ui-monospace,monospace;white-space:pre-wrap;overflow:auto;height:100%">{body}</div>
</foreignObject></svg>"##
    ))
}

impl Gateway {
    pub(crate) async fn viz_tool(
        &self,
        ctx: &Value,
        grant: &str,
        id: &str,
        args: Value,
        mut state: Value,
    ) -> Result<Value> {
        let mut result = json!({"success":true});
        let (mut doc, mut file) = if id == "create_viz" {
            (
                json!({"kind":args["kind"],"engine":args["engine"],"schema_version":1,"spec":{}}),
                Value::Null,
            )
        } else {
            let fid = field(&args, "file_id")?;
            let mut read = self
                .domain(
                    ctx,
                    grant,
                    "files.read_viz",
                    json!({"file_id":fid}),
                    json!({}),
                )
                .await?;
            ensure!(
                read["status"] == "ok" && read["result"]["file"]["file_id"] == fid,
                "invalid visualization response"
            );
            (
                read["result"]["document"].take(),
                read["result"]["file"].take(),
            )
        };
        if id != "viz_open_file" {
            let (operation, payload) = if id == "export_viz" {
                let format = field(&args, "format")?;
                let content = match format {
                    "svg" => svg(&doc)?,
                    "json" => serde_json::to_string_pretty(&doc)?,
                    _ => anyhow::bail!("invalid visualization export format"),
                };
                let name = format!("{}.{format}", basename(field(&doc, "title")?));
                result["format"] = json!(format);
                result["source_file_id"] = file["file_id"].take();
                (
                    "files.create",
                    json!({"original_name":name,"content":content,"content_mode":"raw"}),
                )
            } else {
                let generated = doc["title"]
                    .as_str()
                    .map(|title| format!("{}.viz", basename(title)));
                patch(&mut doc, &args);
                let title = field(&doc, "title")?;
                let original = if id == "update_viz" {
                    result["previous_file_id"] = file["file_id"].take();
                    file["original_name"]
                        .as_str()
                        .filter(|name| Some(*name) != generated.as_deref())
                } else {
                    args["original_name"].as_str()
                };
                let mut name = original
                    .filter(|s| !s.trim().is_empty())
                    .map(str::to_owned)
                    .unwrap_or_else(|| basename(title));
                if !name.to_ascii_lowercase().ends_with(".viz") {
                    name.push_str(".viz");
                }
                (
                    "files.write_viz",
                    json!({"original_name":name,"document":doc}),
                )
            };
            let mut reply = self
                .domain(ctx, grant, operation, payload, json!({}))
                .await?;
            ensure!(
                reply["status"] == "ok",
                "unexpected visualization write response"
            );
            file = reply["result"].take();
            attach(&mut state, file.clone())?;
        }
        if id != "export_viz" {
            let mut block = doc.clone();
            block
                .as_object_mut()
                .context("invalid visualization document")?
                .remove("schema_version");
            block["file_id"] = file["file_id"].clone();
            block["type"] = json!("viz");
            block["document"] = doc;
            result["blocks"] = json!([block]);
            if id != "update_viz" {
                result["content_type"] = json!("application/vnd.platform.viz+json");
            }
        }
        result["files"] = json!([file]);
        result["file"] = file;
        Ok(json!({"status":"ok","result":result,"state":state}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn patch_preserves_unmodified_spec_and_export_escapes_user_text() {
        let mut doc = json!({"kind":"gantt","engine":"mermaid","spec":{"zoom":2}});
        patch(
            &mut doc,
            &json!({"title":"<svg> & x","source":"</div><script>"}),
        );
        assert_eq!(doc["spec"]["zoom"], 2);
        let rendered = svg(&doc).unwrap();
        assert!(rendered.contains("&lt;svg&gt; &amp; x"));
        assert!(!rendered.contains("<script>"));
        patch(&mut doc, &json!({"spec":{"source":"new"}}));
        assert_eq!(doc["spec"], json!({"source":"new"}));
        assert_eq!(basename("../.имя"), "visualization");
        assert_eq!(basename(" diagram.VIZ "), "diagram");
        assert_eq!(basename(" Заказ и оплата "), "Заказ и оплата");
        assert!(basename(&"Данные".repeat(90)).len() <= 220);
    }
}
