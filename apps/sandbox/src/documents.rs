//! Project the editor buffer into a typed language-server document.
use anyhow::{Context, Result, ensure};
use regex::Regex;
use serde_json::{Value, json};
use std::sync::LazyLock;

static PYTHON: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^\s*(?:async\s+)?def\s+\w+\s*\(\s*args\s*,\s*state\s*\)\s*:\s*$").unwrap()
});
static NODE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(\s*(?:export\s+)?(?:async\s+)?function\s+\w+\s*\()\s*args\s*,\s*state\s*(\)\s*\{?\s*)$",
    )
    .unwrap()
});

pub fn annotate(language: &str, text: &str) -> String {
    match language {
        "python" => {
            let mut rendered = String::with_capacity(text.len() + 96);
            for line in text.split('\n') {
                let line = line.trim_end_matches('\r');
                rendered.push_str(line);
                if PYTHON.is_match(line) {
                    rendered.push_str("  # type: (Args, State) -> object");
                }
                rendered.push('\n');
            }
            rendered.push_str("\nfrom runtime import *");
            rendered
        }
        "javascript" | "typescript" => text
            .split('\n')
            .map(|line| NODE.replace(line, "${1}args: Args, state: State${2}"))
            .collect::<Vec<_>>()
            .join("\n"),
        _ => text.into(),
    }
}

pub struct Document<'a> {
    pub language: &'a str,
    pub root: &'a str,
    pub uri: &'a str,
    pub snapshot: Option<(i64, Vec<u64>)>,
}
impl Document<'_> {
    fn annotated(&self) -> bool {
        matches!(self.language, "python" | "javascript" | "typescript")
    }

    fn update(&mut self, content: &mut Value, version: i64) -> Result<()> {
        let text = content["text"].as_str().context("expected full source")?;
        self.snapshot = Some((
            version,
            text.split('\n')
                .map(|line| line.trim_end_matches('\r').encode_utf16().count() as u64)
                .collect(),
        ));
        content["text"] = Value::String(annotate(self.language, text));
        Ok(())
    }

    pub fn client(&mut self, frame: &mut Value) -> Result<()> {
        let method = frame["method"].as_str().unwrap_or_default().to_owned();
        if !matches!(
            method.as_str(),
            "initialize"
                | "textDocument/didOpen"
                | "textDocument/didChange"
                | "textDocument/didClose"
        ) {
            return Ok(());
        }
        ensure!(frame["params"].is_object(), "missing parameters");
        let params = &mut frame["params"];
        if method == "initialize" {
            params["rootUri"] = json!(self.root);
            params["workspaceFolders"] = json!([{"uri":self.root,"name":"workspace"}]);
            if matches!(self.language, "javascript" | "typescript") {
                let options = &params["initializationOptions"];
                ensure!(
                    (options.is_null() || options.is_object())
                        && (options["tsserver"].is_null() || options["tsserver"].is_object()),
                    "invalid initialization options"
                );
                params["initializationOptions"]["tsserver"]["useSyntaxServer"] = json!("never");
            }
            return Ok(());
        }
        let doc = &mut params["textDocument"];
        ensure!(doc["uri"] == self.uri, "unknown session document");
        if method == "textDocument/didClose" {
            self.snapshot = None;
            return Ok(());
        }
        let version = doc["version"]
            .as_i64()
            .context("missing document version")?;
        if !self.annotated() {
            // gopls and csharp-ls use incremental edits. Their coordinates
            // already match the editor, but stale versions must still be dropped.
            self.snapshot = Some((version, Vec::new()));
            return Ok(());
        }
        if method == "textDocument/didOpen" {
            return self.update(doc, version);
        }
        for change in params["contentChanges"]
            .as_array_mut()
            .context("missing document changes")?
        {
            ensure!(
                change.get("range").is_none(),
                "full document synchronization required"
            );
            self.update(change, version)?;
        }
        Ok(())
    }
    pub fn server(&self, frame: &mut Value) -> bool {
        if self.annotated()
            && let Some(sync) = frame.pointer_mut("/result/capabilities/textDocumentSync")
        {
            if *sync == 2 {
                *sync = json!(1)
            } else if sync["change"] == 2 {
                sync["change"] = json!(1)
            }
        }
        if frame["method"] != "textDocument/publishDiagnostics" {
            return true;
        }
        let params = &mut frame["params"];
        if params["uri"] != self.uri {
            return false;
        }
        let Some((version, widths)) = &self.snapshot else {
            return false;
        };
        if params["version"].as_i64().is_some_and(|v| v != *version) {
            return false;
        }
        if self.annotated()
            && let Some(diagnostics) = params["diagnostics"].as_array_mut()
        {
            diagnostics.retain(|item| {
                ["start", "end"].iter().all(|key| {
                    let point = &item["range"][*key];
                    let width = point["line"]
                        .as_u64()
                        .and_then(|line| widths.get(line as usize));
                    matches!((width,point["character"].as_u64()),(Some(w),Some(col)) if col<=*w)
                })
            });
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn document(language: &str) -> Document<'_> {
        Document {
            language,
            root: "file:///workspace",
            uri: "file:///workspace/main.py",
            snapshot: None,
        }
    }
    #[test]
    fn diagnostics_only_reach_the_current_open_document() {
        for language in ["javascript", "typescript", "python", "go", "csharp"] {
            let mut doc = document(language);
            let mut open = json!({"method":"textDocument/didOpen","params":{"textDocument":{"uri":doc.uri,"version":1,"text":"old"}}});
            doc.client(&mut open).unwrap();
            let mut changed = json!({"method":"textDocument/didChange","params":{"textDocument":{"uri":doc.uri,"version":2},"contentChanges":[{"text":"new"}]}});
            doc.client(&mut changed).unwrap();
            let mut frame = json!({"method":"textDocument/publishDiagnostics","params":{"uri":doc.uri,"version":1,"diagnostics":[]}});
            assert!(!doc.server(&mut frame), "{language}");
            frame["params"]["version"] = json!(2);
            assert!(doc.server(&mut frame), "{language}");
            let mut close =
                json!({"method":"textDocument/didClose","params":{"textDocument":{"uri":doc.uri}}});
            doc.client(&mut close).unwrap();
            assert!(!doc.server(&mut frame), "{language}");
        }
    }

    #[test]
    fn annotations_and_diagnostics_share_utf16_coordinates() {
        let mut doc = document("python");
        let mut open = json!({"method":"textDocument/didOpen","params":{"textDocument":{"uri":doc.uri,"version":2,"text":"a💡\ndef run(args,state):\n    return 1"}}});
        doc.client(&mut open).unwrap();
        let text = open["params"]["textDocument"]["text"].as_str().unwrap();
        assert!(text.contains("# type: (Args, State)") && text.contains("from runtime import"));
        let rows: Vec<_> = [(0, 3), (2, 4), (0, 4), (1, 30), (5, 0)]
            .into_iter()
            .map(|(line, col)| {
                let pos = json!({"line":line,"character":col});
                json!({"range":{"start":pos,"end":pos}})
            })
            .collect();
        let mut frame = json!({"method":"textDocument/publishDiagnostics","params":{"uri":doc.uri,"version":2,"diagnostics":rows}});
        assert!(doc.server(&mut frame));
        assert_eq!(frame["params"]["diagnostics"], json!(&rows[..2]));
        frame["params"]["version"] = json!(1);
        assert!(!doc.server(&mut frame));
    }
    #[test]
    fn full_sync_and_semantic_completions_keep_preferences() {
        for language in ["javascript", "typescript", "python", "go", "csharp"] {
            let mut doc = document(language);
            let mut frame = json!({"method":"initialize","params":{"initializationOptions":{"tsserver":{"logVerbosity":"off"}}}});
            doc.client(&mut frame).unwrap();
            assert_eq!(frame["params"]["workspaceFolders"][0]["uri"], doc.root);
            let options = &frame["params"]["initializationOptions"]["tsserver"];
            if matches!(language, "javascript" | "typescript") {
                assert_eq!(options["useSyntaxServer"], "never");
                assert_eq!(options["logVerbosity"], "off");
                assert_eq!(
                    annotate(language, "function run(args,state) {"),
                    "function run(args: Args, state: State) {"
                );
            }
            let mut reply = json!({"result":{"capabilities":{"textDocumentSync":{"change":2,"openClose":true}}}});
            assert!(doc.server(&mut reply));
            let sync = &reply["result"]["capabilities"]["textDocumentSync"];
            assert_eq!(sync["openClose"], true);
            assert_eq!(
                sync["change"],
                if matches!(language, "go" | "csharp") {
                    2
                } else {
                    1
                }
            );
        }
    }
}
