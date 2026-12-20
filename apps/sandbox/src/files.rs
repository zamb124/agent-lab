//! File references are part of execution state. Office owns file bytes and permissions.
use crate::gateway::{Gateway, field};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};

pub(crate) fn attach(state: &mut Value, file: Value) -> Result<()> {
    let id = field(&file, "file_id")?;
    let files = state
        .as_object_mut()
        .context("expected state")?
        .entry("files")
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("expected file references")?;
    if let Some(existing) = files.iter_mut().find(|f| f["file_id"] == id) {
        *existing = file;
    } else {
        files.push(file);
    }
    Ok(())
}

fn read_result(
    result: &mut Value,
    state: &mut Value,
    names: Option<Value>,
    missing: Option<Value>,
) -> Result<()> {
    let files = result["files"]
        .as_array_mut()
        .context("missing read results")?;
    for file in files.iter() {
        if let Some(nested) = file["nested"].as_array() {
            for item in nested {
                let Some(id) = item["file_id"].as_str().filter(|s| !s.trim().is_empty()) else {
                    continue;
                };
                let size = item["bytes_b64"]
                    .as_str()
                    .map_or(0, |s| s.trim_end_matches('=').len() * 3 / 4);
                attach(
                    state,
                    json!({"file_id":id,"original_name":field(item,"original_name")?,
                    "content_type":field(item,"content_type")?, "file_size":size, "checksum":item["checksum"]}),
                )?;
            }
        }
    }
    if let Some(mut missing) = missing {
        let names = names.context("missing file names")?;
        let count = names.as_array().context("expected file names")?.len();
        let missing = missing
            .as_object_mut()
            .context("expected missing file positions")?;
        ensure!(
            files.len() + missing.len() == count,
            "incomplete read results"
        );
        let mut found = std::mem::take(files).into_iter();
        for i in 0..count {
            files.push(
                missing
                    .remove(&i.to_string())
                    .or_else(|| found.next())
                    .context("invalid file position")?,
            );
        }
        result["names"] = names;
        result["files_processed"] = json!(count);
    }
    Ok(())
}

impl Gateway {
    pub(crate) async fn file_tool(
        &self,
        ctx: &Value,
        grant: &str,
        operation: &str,
        mut args: Value,
        mut state: Value,
    ) -> Result<Value> {
        let (names, missing) = if operation == "files.read" {
            let input = args.as_object_mut().context("expected file arguments")?;
            (input.remove("names"), input.remove("missing"))
        } else {
            (None, None)
        };
        let edited = if operation == "files.edit" {
            Some(field(&args, "file_id")?.to_owned())
        } else {
            None
        };
        let mut reply = self.domain(ctx, grant, operation, args, json!({})).await?;
        ensure!(reply["status"] == "ok", "unexpected Office response");
        let result = &mut reply["result"];
        match operation {
            "files.read" => read_result(result, &mut state, names, missing)?,
            "files.create" | "files.replace" => attach(&mut state, result.clone())?,
            "files.edit" => {
                if let Some(file) = state
                    .get_mut("files")
                    .and_then(Value::as_array_mut)
                    .and_then(|files| {
                        files
                            .iter_mut()
                            .find(|f| f["file_id"].as_str() == edited.as_deref())
                    })
                {
                    file["checksum"] = result["checksum"].clone();
                    file["file_size"] = result["file_size"].clone();
                }
            }
            "files.compare" => attach(&mut state, result["file"].clone())?,
            "files.fill_docx_template" => {
                result
                    .as_object_mut()
                    .context("missing output document")?
                    .insert("success".into(), json!(true));
            }
            "images.generate" | "images.edit" => {
                for image in result["files"].as_array().context("missing images")? {
                    let mut file = image.as_object().context("invalid image")?.clone();
                    file.remove("bytes_b64");
                    attach(&mut state, Value::Object(file))?;
                }
            }
            _ => (),
        }
        reply["state"] = state;
        Ok(reply)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn read_preserves_order_and_updates_existing_attachments() {
        let mut state = json!({"files":[{"file_id":"a","original_name":"old"}]});
        let mut result = json!({"files":[{"nested":[{"file_id":"a","original_name":"new","content_type":"text/plain","bytes_b64":"eA=="}]}]});
        read_result(
            &mut result,
            &mut state,
            Some(json!(["missing", "found"])),
            Some(json!({"0":{"success":false}})),
        )
        .unwrap();
        assert_eq!(result["files"][0]["success"], false);
        assert_eq!(result["files_processed"], 2);
        assert_eq!(state["files"].as_array().unwrap().len(), 1);
        assert_eq!(state["files"][0]["original_name"], "new");
        assert_eq!(state["files"][0]["file_size"], 1);
        assert!(state["files"][0].get("bytes_b64").is_none());
    }
}
