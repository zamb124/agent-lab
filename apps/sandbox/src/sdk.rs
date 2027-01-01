use crate::{store::Files, syntax};
use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

/// Pass exactly the arguments supplied by the node. Missing optional fields keep
/// their defaults in the tool contract. The identifier is data, never source.
pub(crate) fn tool_source(language: &str, id: &str) -> Result<String> {
    ensure!(
        !id.trim().is_empty() && id.len() <= 512 && !id.chars().any(char::is_control),
        "invalid tool identifier"
    );
    let id = serde_json::to_string(id)?;
    Ok(match language {
        "python" => format!(
            "async def run(args, state):\n    result = await tools.call({id}, **args)\n    return {{\"result\": result}}\n"
        ),
        "javascript" | "typescript" => format!(
            "async function run(args, state) {{\n  const result = await tools.call({id}, args);\n  return {{result}};\n}}\n"
        ),
        "go" => format!(
            "package main\n\nfunc run(args map[string]any, state map[string]any) (any, error) {{\n    result, err := tools.Call({id}, args)\n    if err != nil {{\n        return nil, err\n    }}\n    return map[string]any{{\"result\": result}}, nil\n}}\n"
        ),
        "csharp" => format!(
            "using System.Collections.Generic;\nusing System.Threading.Tasks;\n\nasync Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n{{\n    var result = await tools.Call({id}, args);\n    return new Dictionary<string, object?> {{ [\"result\"] = result }};\n}}\n"
        ),
        _ => bail!("unsupported SDK language"),
    })
}

type Bindings = BTreeMap<String, BTreeMap<String, String>>;
#[derive(Deserialize)]
struct Definition {
    name: String,
    sdk_namespace: Option<String>,
    sdk_method: Option<String>,
}
pub(crate) fn bindings(manifest: &Value) -> Result<Bindings> {
    let mut groups = Bindings::new();
    for value in manifest
        .get("capabilities")
        .and_then(Value::as_array)
        .context("missing capabilities")?
    {
        let d: Definition = serde_json::from_value(value.clone())?;
        let (root, leaf) = d.name.split_once('.').unwrap_or(("capabilities", &d.name));
        let ns = d.sdk_namespace.as_deref().unwrap_or(root);
        let method = d.sdk_method.as_deref().unwrap_or(leaf);
        ensure!(!ns.is_empty() && !method.is_empty(), "empty SDK method");
        ensure!(
            groups
                .entry(ns.to_owned())
                .or_default()
                .insert(method.into(), d.name.clone())
                .is_none(),
            "duplicate SDK method {ns}.{method}"
        );
    }
    Ok(groups)
}
pub(crate) fn member(name: &str) -> Result<String> {
    let mut out = String::new();
    for part in name.split(|c: char| !c.is_alphanumeric()) {
        let mut chars = part.chars();
        if let Some(first) = chars.next() {
            if out.is_empty() && first.is_numeric() {
                out.push_str("Call");
            }
            out.extend(first.to_uppercase());
            out.push_str(chars.as_str());
        }
    }
    ensure!(!out.is_empty(), "invalid member");
    Ok(out)
}
fn compiled(groups: &Bindings, go: bool) -> Result<String> {
    let mut module = if go {
        String::new()
    } else {
        "using System.Collections.Generic;\nusing System.Threading.Tasks;\n".into()
    };
    let mut props = String::new();
    let mut seen = BTreeSet::new();
    for (ns, methods) in groups {
        let var = ns.replace(|c: char| !c.is_alphanumeric(), "_");
        let mut chars = var.trim_matches('_').chars();
        let first = chars.next().context("invalid namespace")?;
        let mut var = format!("{}{}", first.to_lowercase(), chars.as_str());
        if first.is_numeric() {
            var.insert_str(0, "capabilities_");
        }
        if !go
            && matches!(
                var.as_str(),
                "class" | "namespace" | "event" | "delegate" | "operator" | "params"
            )
        {
            var.push('_');
        }
        ensure!(seen.insert(var.clone()), "namespace collision");
        let ty = format!("{}Namespace", if go { var.clone() } else { member(ns)? });
        if go {
            module += &format!(
                "type {ty} struct{{}}\nvar {var} {ty}\nfunc ({ty}) Call(method string, kwargs map[string]any) (any,error) {{\n"
            );
            if ns == "tools" {
                module += "return Capability(\"tools.\"+method,kwargs)\n}\n";
            } else {
                module += "switch method {\n";
                for (method, name) in methods {
                    module += &format!(
                        "case {}: return Capability({},kwargs)\n",
                        serde_json::to_string(method)?,
                        serde_json::to_string(name)?
                    );
                }
                module += &format!(
                    "default: return nil,UndeclaredCapabilityMethod({},method)\n}}\n}}\n",
                    serde_json::to_string(ns)?
                );
            }
        } else {
            props += &format!("public static {ty} {var} {{get;}}=new();\n");
            module += &format!(
                "public sealed class {ty} {{\npublic Task<object?> Call(string method, Dictionary<string,object?> kwargs) => "
            );
            if ns == "tools" {
                module += "UserCode.Capability(\"tools.\"+method,kwargs);\n";
            } else {
                module += "method switch {\n";
                for (method, name) in methods {
                    module += &format!(
                        "{} => UserCode.Capability({},kwargs),\n",
                        serde_json::to_string(method)?,
                        serde_json::to_string(name)?
                    );
                }
                module += "_ => throw new System.InvalidOperationException(\"undeclared capability method\")};\n";
            }
        }
        let mut taken = BTreeSet::new();
        if ns == "tools" || go {
            taken.insert("Call".to_string());
        }
        for (method, name) in methods {
            let mut m = member(method)?;
            if taken.contains(&m) {
                m.push_str("Capability");
            }
            ensure!(taken.insert(m.clone()), "duplicate SDK member");
            let key = serde_json::to_string(name)?;
            module += &if go {
                format!(
                    "func ({ty}) {m}(kwargs map[string]any) (any,error) {{return Capability({key},kwargs)}}\n"
                )
            } else {
                format!(
                    "public Task<object?> {m}(Dictionary<string,object?> kwargs) => UserCode.Capability({key},kwargs);\n"
                )
            };
        }
        if !go {
            module += "}\n";
        }
    }
    if !go {
        module += &format!("public sealed partial class UserCode {{\n{props}}}\n");
    }
    Ok(module)
}

macro_rules! template {
    ($lang:literal,$suffix:literal) => {
        include_str!(concat!("../sdk/", $lang, $suffix))
    };
}
// Render the same bounded traversal policy into each guest runtime.
fn debug_hook(template: &str) -> String {
    template
        .replace("FLOW_DEBUG_ROOTS", &crate::debug::ROOT_PROBE.to_string())
        .replace("FLOW_DEBUG_NODES", "768")
        .replace("FLOW_DEBUG_DEPTH", &crate::debug::MAX_DEPTH.to_string())
        .replace("FLOW_DEBUG_WIDTH", &crate::debug::MAX_ITEMS.to_string())
        .replace("FLOW_DEBUG_TEXT", "256")
        .replace("FLOW_DEBUG_KEY", "128")
}

macro_rules! runtime {
    ($lang:literal,$debug:expr) => {{
        let mut sdk = template!($lang, ".tpl").replace(
            "FLOW_INTERRUPT_DECLARATION",
            template!($lang, ".interrupt.tpl"),
        );
        let hook = if $debug {
            debug_hook(template!($lang, ".debug.tpl"))
        } else {
            String::new()
        };
        if $lang == "python" {
            sdk = sdk.replace(
                "FLOW_DEBUG",
                &hook
                    .lines()
                    .map(|line| format!("    {line}\n"))
                    .collect::<String>(),
            );
        } else if $debug {
            sdk.push('\n');
            sdk.push_str(&hook);
        }
        (sdk, template!($lang, ".toml"))
    }};
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Validation {
    #[serde(default)]
    pub debug: bool,
    pub kind: String,
    pub language: String,
    pub code: String,
    pub entrypoint: Option<String>,
    pub wall_time_limit_seconds: u64,
    pub sandbox: Value,
    pub context: Value,
    pub capability_manifest: Value,
}
impl Validation {
    pub fn project(&self) -> Result<Files> {
        let policy = &self.sandbox;
        ensure!(
            policy["profile"] == "locked_down_v1"
                && policy["network"]
                    == serde_json::json!({"mode":"capabilities_only","allowed_services":["sandbox"]})
                && policy["filesystem"]
                    == serde_json::json!({"mode":"ephemeral_workspace","read_only_root":true,"writable_tmp":true})
                && policy["allow_dynamic_code"] == false
                && policy["allow_reflection"] == false,
            "invalid SDK isolation policy"
        );
        let limits = &policy["limits"];
        ensure!(
            limits["memory_limit_mb"].as_u64().is_some_and(|n| n > 0)
                && limits["filesystem_limit_mb"].is_u64(),
            "invalid resource limits"
        );
        let cpu = limits["cpu_time_limit_seconds"]
            .as_u64()
            .context("missing cpu limit")?;
        let output = limits["stdout_stderr_limit_bytes"]
            .as_u64()
            .context("missing output limit")?;
        ensure!(
            matches!(self.kind.as_str(), "tool" | "node")
                && self.wall_time_limit_seconds > 0
                && limits["wall_time_limit_seconds"] == self.wall_time_limit_seconds,
            "invalid execution policy"
        );
        let lang = self.language.as_str();
        let groups = bindings(&self.capability_manifest)?;
        let syntax::Prepared {
            entry,
            code,
            probes,
        } = syntax::prepare(
            lang,
            &self.code,
            self.entrypoint.as_deref(),
            &groups.keys().cloned().collect(),
            self.debug,
        )?;
        let (sdk, recipe) = match lang {
            "python" => runtime!("python", self.debug),
            "javascript" | "typescript" => runtime!("node", self.debug),
            "go" => runtime!("go", self.debug),
            "csharp" => runtime!("csharp", self.debug),
            _ => bail!("unsupported SDK"),
        };
        let mut offset = 0;
        let mut files = Files::new();
        let mut add = |name: &str, value: String| {
            files.insert(name.into(), value.into_bytes());
        };
        add(
            "sandbox.toml",
            format!("{recipe}cpu_seconds={cpu}\noutput_bytes={output}\n"),
        );
        match lang {
            "python" => {
                add(
                    "program.py",
                    format!(
                        "SDK = {}\nENTRYPOINT = {}\n{sdk}",
                        serde_json::to_string(&groups)?,
                        serde_json::to_string(&entry)?
                    ),
                );
                add("user.py", code);
            }
            "javascript" | "typescript" => {
                let module = if lang == "typescript" {
                    "user.mts"
                } else {
                    "user.mjs"
                };
                // Link both static dependencies before ready. The SDK reads the assigned
                // request before user module evaluation. Catch errors from both evaluation
                // and invocation at the same outer boundary.
                add(
                    "program.mjs",
                    r#"try {
    await import("./entry.mjs");
} catch (error) {
    const {failed} = await import("./sdk.mjs");
    failed(error);
}
"#
                    .to_owned(),
                );
                add(
                    "entry.mjs",
                    format!(
                        "import {{ execute }} from \"./sdk.mjs\";\nimport {{ invokeProgram }} from \"./{module}\";\nawait execute(invokeProgram);\n"
                    ),
                );
                add(
                    "sdk.mjs",
                    format!(
                        "const SDK = {};\n{}",
                        serde_json::to_string(&groups)?,
                        sdk.replace("FLOW_USER_MODULE", module)
                    ),
                );
                add(
                    module,
                    format!("{code}\nexport {{ {entry} as invokeProgram }};\n"),
                );
            }
            "go" => {
                let prefix = if code.trim_start().starts_with("package ") {
                    ""
                } else {
                    "package main\n\n"
                };
                offset = prefix.matches('\n').count();
                add(
                    "user.go",
                    format!("{prefix}{}\n", code.trim_end_matches('\n')),
                );
                add(
                    "main.go",
                    format!(
                        "{}\n{}",
                        sdk.replace("ENTRYPOINT", &entry),
                        compiled(&groups, true)?
                    ),
                );
            }
            "csharp" => {
                let tree = syntax::parse(lang, &code)?;
                let root = tree.root_node();
                let mut directives = String::new();
                let mut body = code.clone();
                let mut wrapped = true;
                let nodes = root.named_children(&mut root.walk()).collect::<Vec<_>>();
                for item in nodes.into_iter().rev() {
                    match item.kind() {
                        "class_declaration" | "record_declaration" | "struct_declaration" => {
                            wrapped = false
                        }
                        "using_directive" => {
                            directives.insert_str(0, &format!("{}\n", &code[item.byte_range()]));
                            let padding: String = code[item.byte_range()]
                                .encode_utf16()
                                .map(|unit| if unit == 10 { '\n' } else { ' ' })
                                .collect();
                            body.replace_range(item.byte_range(), &padding);
                        }
                        _ => (),
                    }
                }
                let mut main = String::new();
                for part in [sdk.replace("ENTRYPOINT", &entry), compiled(&groups, false)?] {
                    main.push_str(&format!("namespace Program {{\n{part}\n}}\n"));
                }
                main.push_str("namespace Program {\n");
                main.push_str(&directives);
                if wrapped {
                    main.push_str("public sealed partial class UserCode {\n");
                }
                offset = main.matches('\n').count();
                main.push_str(&body);
                if wrapped {
                    main.push_str("\n}");
                }
                main.push_str("\n}\n");
                add("Main.cs", main);
            }
            _ => bail!("unsupported SDK"),
        }
        let map = crate::diagnostic::SourceMap::new(lang, entry, &self.code, offset, probes);
        files.insert(crate::diagnostic::MAP.into(), serde_json::to_vec(&map)?);
        Ok(files)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn tool_templates_are_valid_in_every_sdk() {
        for language in ["python", "javascript", "typescript", "go", "csharp"] {
            let source = tool_source(language, "calculator").unwrap();
            syntax::parse(language, &source).unwrap();
            assert!(source.contains("\"calculator\""));
            assert!(!source.contains("args["));
            let quoted = tool_source(language, "x\"; invalid(").unwrap();
            syntax::parse(language, &quoted).unwrap();
        }
        assert!(tool_source("python", "\n").is_err());
        assert!(tool_source("generic", "calculator").is_err());
    }

    #[test]
    fn names_are_unambiguous_in_compiled_sdks() {
        let data = json!({"capabilities":[{"name":"files.read","sdk_method":"read_file"}]});
        let groups = bindings(&data).unwrap();
        assert_eq!(groups["files"]["read_file"], "files.read");
        assert_eq!(member("read_file").unwrap(), "ReadFile");
        assert_eq!(member("2d-map").unwrap(), "Call2dMap");
        assert!(member("---").is_err());
        assert!(bindings(&json!({"capabilities":[{"name":"state.read","sdk_namespace":"flow_state"},{"name":"flow_state.read"}]})).is_err());
    }
    #[test]
    fn program_snapshot_depends_on_the_contract_not_its_order() {
        for (language, code) in [
            ("python", "def run(args,state):\n return 1"),
            ("javascript", "function run(args,state){ return 1; }"),
            ("typescript", "function run(args:any,state:any){return 1;}"),
            (
                "go",
                "package main\nfunc run(args map[string]any,state map[string]any)(any,error){return nil,nil}",
            ),
            ("csharp", "object run(){return 1;}"),
        ] {
            let mut request = Validation {
                language: language.into(),
                code: code.into(),
                kind: "node".into(),
                debug: false,
                entrypoint: None,
                wall_time_limit_seconds: 60,
                context: Value::Null,
                capability_manifest: json!({"capabilities":[{"name":"http.get"},{"name":"flow_state.set_nested"}]}),
                sandbox: json!({"profile":"locked_down_v1","network":{"mode":"capabilities_only","allowed_services":["sandbox"]},
                    "filesystem":{"mode":"ephemeral_workspace","read_only_root":true,"writable_tmp":true},
                    "allow_dynamic_code":false,"allow_reflection":false,"limits":{"cpu_time_limit_seconds":10,"stdout_stderr_limit_bytes":1048576,"filesystem_limit_mb":64,"memory_limit_mb":256,"wall_time_limit_seconds":60}}),
            };
            let files = request.project().unwrap();
            let recipe: Value =
                toml::from_str(std::str::from_utf8(&files["sandbox.toml"]).unwrap()).unwrap();
            assert_eq!(recipe["invoke"]["kind"], "cli");
            assert_eq!(recipe["invoke"]["input"], "stdin_json");
            assert_eq!(recipe["invoke"]["output"], "json");
            if language == "csharp" {
                assert_eq!(files.len(), 3);
                assert!(files.contains_key("Main.cs"));
                assert_eq!(recipe["build"]["steps"].as_array().unwrap().len(), 1);
                assert_eq!(recipe["build"]["outputs"], json!(["program.dll"]));
            }
            request.capability_manifest["capabilities"]
                .as_array_mut()
                .unwrap()
                .reverse();
            request.entrypoint = Some("run".into());
            assert_eq!(request.project().unwrap(), files);
            request.capability_manifest["capabilities"]
                .as_array_mut()
                .unwrap()
                .pop();
            assert_ne!(request.project().unwrap(), files);
        }
    }
}
