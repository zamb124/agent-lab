//! Resolve positions only against the verified OCI config of this attempt.
use crate::store::Store;
use anyhow::{Result, ensure};
use sandbox_protocol::hash;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

pub const MAP: &str = "source-map.json";
const MAX_FRAMES: usize = 64;
const MAX_CAUSES: usize = 8;
const MAX_BYTES: usize = 32768;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceMap {
    language: String,
    entrypoint: String,
    revision: String,
    offset: usize,
    widths: Vec<usize>,
    probes: Vec<[usize; 3]>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Site {
    function: String,
    #[serde(default)]
    external: bool,
    #[serde(default)]
    line: usize,
    column: Option<usize>,
    end: Option<[usize; 2]>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Report {
    message: String,
    exception_type: String,
    kind: String,
    frames: Vec<Site>,
    #[serde(default)]
    causes: Vec<Report>,
    #[serde(default)]
    truncated: bool,
}

// A guest may set its own exception type and function names. All three fields
// can reach the inspector, and the two labels may also be copied or shared.
fn safe_text(value: &str, limit: usize, truncated: &mut bool) -> String {
    *truncated |= value.len() > limit;
    let label: String = value[..value.floor_char_boundary(limit)]
        .chars()
        .filter(|c| !c.is_control())
        .collect();
    if crate::debug::sensitive(&label) || label.to_ascii_lowercase().contains("bearer ") {
        "•••".to_owned()
    } else {
        label
    }
}

impl SourceMap {
    pub fn new(
        language: &str,
        entrypoint: String,
        source: &str,
        offset: usize,
        probes: Vec<[usize; 3]>,
    ) -> Self {
        Self {
            language: language.to_owned(),
            entrypoint,
            revision: hash(source.as_bytes()),
            offset,
            widths: source
                .split('\n')
                .map(|s| s.trim_end_matches('\r').encode_utf16().count())
                .collect(),
            probes,
        }
    }

    fn position(&self, line: usize, mut col: usize) -> Option<[usize; 2]> {
        let width = *self.widths.get(line.checked_sub(1)?)?;
        let i = self.probes.partition_point(|p| p[0] < line);
        for &[row, start, size] in &self.probes[i..] {
            if row != line || start > col {
                break;
            }
            col = col.checked_sub(size)?;
            if col < start {
                return None;
            }
        }
        (col > 0 && col <= width + 1).then_some([line, col])
    }

    fn location(&self, site: &Site) -> Value {
        let missing = json!({"kind":"unavailable","reason":"unsupported_location"});
        if site.external {
            return json!({"kind":"unavailable","reason":"external"});
        }
        let Some(line) = site
            .line
            .checked_sub(self.offset)
            .filter(|n| *n > 0 && *n <= self.widths.len())
        else {
            return missing;
        };
        let Some(col) = site.column else {
            return json!({"kind":"line","line":line});
        };
        let Some(start) = self.position(line, col) else {
            return missing;
        };
        if let Some([row, column]) = site.end {
            let Some(end) = row
                .checked_sub(self.offset)
                .and_then(|r| self.position(r, column))
                .filter(|end| *end > start)
            else {
                return missing;
            };
            return json!({"kind":"range","start":start,"end":end});
        }
        json!({"kind":"point","start":start})
    }

    fn frames(&self, report: &Report, left: &mut usize, truncated: &mut bool) -> Vec<Value> {
        *truncated |= report.truncated || report.frames.len() > *left;
        let mut frames = Vec::new();
        for site in report.frames.iter().take(*left) {
            let name = safe_text(&site.function, 128, truncated);
            let role = if !frames.is_empty() {
                "caller"
            } else if matches!(self.language.as_str(), "javascript" | "typescript") {
                "creation"
            } else {
                "origin"
            };
            let scope = if site.external { "library" } else { "user" };
            frames.push(
                json!({"function":name,"scope":scope,"role":role,"location":self.location(site)}),
            );
        }
        *left -= frames.len();
        frames
    }

    fn report(&self, report: Report) -> Result<Value> {
        ensure!(
            matches!(
                report.kind.as_str(),
                "exception" | "panic" | "returned_error" | "thrown_value"
            ),
            "invalid failure kind"
        );
        let mut truncated = false;
        let mut left = MAX_FRAMES;
        let frames = self.frames(&report, &mut left, &mut truncated);
        let mut causes = Vec::new();
        let mut pending: Vec<_> = report
            .causes
            .iter()
            .rev()
            .map(|r| (r, None::<usize>, 1))
            .collect();
        while let Some((cause, parent, depth)) = pending.pop() {
            if causes.len() >= MAX_CAUSES || depth > 4 || left == 0 {
                truncated = true;
                break;
            }
            let index = causes.len();
            causes.push(json!({"parent":parent,"exception_type":safe_text(&cause.exception_type,128,&mut truncated),
                "message":safe_text(&cause.message,4096,&mut truncated),"frames":self.frames(cause,&mut left,&mut truncated)}));
            pending.extend(
                cause
                    .causes
                    .iter()
                    .rev()
                    .map(|r| (r, Some(index), depth + 1)),
            );
        }
        let kind = safe_text(&report.exception_type, 128, &mut truncated);
        let message = safe_text(&report.message, 4096, &mut truncated);
        ensure!(!kind.is_empty(), "missing exception type");
        let mut diagnostic = json!({
            "source":{"language":self.language,"entrypoint":self.entrypoint,"revision":self.revision},
            "frames":frames,"kind":report.kind,"causes":causes,"truncated":truncated,
        });
        if frames.is_empty() {
            diagnostic["reason"] = json!("no_stack");
        }
        while serde_json::to_vec(&diagnostic)?.len() > MAX_BYTES {
            diagnostic["truncated"] = json!(true);
            if diagnostic["causes"]
                .as_array_mut()
                .and_then(Vec::pop)
                .is_none()
            {
                ensure!(
                    diagnostic["frames"]
                        .as_array_mut()
                        .and_then(Vec::pop)
                        .is_some(),
                    "oversized diagnostic"
                );
            }
        }
        Ok(
            json!({"message":if message.is_empty(){&kind}else{&message},"exception_type":kind,"diagnostic":diagnostic}),
        )
    }
}

pub async fn resolve(store: Store, image: String, raw: Value) -> Result<Value> {
    tokio::task::spawn_blocking(move || {
        let map: SourceMap = serde_json::from_value(store.source_map(&image)?)?;
        map.report(serde_json::from_value(raw)?)
    })
    .await?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn probe_columns_are_removed_only_in_the_correct_source_range() {
        let map = SourceMap::new(
            "javascript",
            "run".into(),
            "\r\n😀abcdef",
            2,
            vec![[2, 3, 20], [2, 5, 5]],
        );
        assert_eq!(map.position(2, 3), None);
        assert_eq!(map.position(2, 23), Some([2, 3]));
        assert_eq!(map.position(2, 25), None);
        assert_eq!(map.position(2, 31), Some([2, 6]));
        assert_eq!(map.position(2, 36), None);
        let result = map
            .report(
                serde_json::from_value(
                    json!({"kind":"exception","message":"secret=1234","exception_type":"Error",
             "frames":[{"function":"inner","line":4,"column":31},{"function":"outer","line":1}]}),
                )
                .unwrap(),
            )
            .unwrap();
        assert_eq!(
            result["diagnostic"]["frames"][0]["location"]["start"],
            json!([2, 6])
        );
        assert_eq!(
            result["diagnostic"]["frames"][1]["location"]["kind"],
            "unavailable"
        );
        assert!(!result.to_string().contains("1234"));
    }

    #[test]
    fn safe_labels_and_message_limits_apply_before_the_report_is_shared() -> Result<()> {
        let map = SourceMap::new("javascript", "run".into(), "run();", 0, vec![]);
        let report = json!({"kind":"exception","message":"x".repeat(4097),
            "exception_type":"token=hidden",
            "frames":[{"function":"Bearer hidden","line":1}],
            "causes":[{"kind":"exception","exception_type":"Password=hidden",
                "message":"sec\nret=hidden","frames":[]}]});
        let result = map.report(serde_json::from_value(report)?)?;
        assert!(!result.to_string().contains("hidden"));
        assert_eq!(result["diagnostic"]["truncated"], true);
        assert_eq!(result["message"].as_str().unwrap().len(), 4096);
        Ok(())
    }

    #[test]
    fn only_structured_bounded_user_locations_cross_the_guest_boundary() -> Result<()> {
        let map = SourceMap::new("go", "run".into(), "func run() {}", 0, vec![]);
        let leaf = json!({"message":"x".repeat(9000),"exception_type":"Error","kind":"exception",
            "frames":[{"function":"nested","line":2}]});
        let mut report = json!({"message":"failure","exception_type":"Error","kind":"panic",
            "frames":[{"function":"library","line":1,"external":true},{"function":"run","line":1}],
            "causes":vec![leaf;80]});
        let result = map.report(serde_json::from_value(report.clone())?)?;
        let d = &result["diagnostic"];
        assert_eq!(d["frames"][0]["location"]["reason"], "external");
        assert_eq!(d["frames"][1]["location"], json!({"kind":"line","line":1}));
        assert_eq!(d["truncated"], true);
        assert!(d["causes"].as_array().unwrap().len() <= MAX_CAUSES);
        assert!(serde_json::to_vec(d)?.len() <= MAX_BYTES);
        report["frames"][0]["file"] = json!("foreign");
        assert!(serde_json::from_value::<Report>(report).is_err());
        Ok(())
    }

    #[test]
    fn recursive_calls_preserve_indices_with_one_budget_for_all_causes() -> Result<()> {
        let map = SourceMap::new("go", "run".into(), "func run() {}", 0, vec![]);
        let report = json!({"message":"failure","exception_type":"Error","kind":"panic",
            "frames":vec![json!({"function":"run","line":1});MAX_FRAMES+1]});
        let result = map.report(serde_json::from_value(report)?)?;
        let diag = &result["diagnostic"];
        assert_eq!(diag["frames"].as_array().unwrap().len(), MAX_FRAMES);
        assert_eq!(diag["truncated"], true);
        assert_eq!(diag["frames"][0]["role"], "origin");
        assert_eq!(diag["frames"][1]["role"], "caller");
        Ok(())
    }
}
