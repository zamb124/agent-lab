use anyhow::{Context, Result, bail, ensure};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};
use tree_sitter::{Node, Parser, Tree};

#[derive(Debug)]
pub(crate) struct SyntaxError {
    label: &'static str,
    pub line: usize,
    pub column: usize,
    pub revision: String,
}
impl std::fmt::Display for SyntaxError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "invalid {} source at line {}", self.label, self.line)
    }
}
impl std::error::Error for SyntaxError {}

#[derive(Debug)]
pub(crate) struct PolicyViolation(String);

impl std::fmt::Display for PolicyViolation {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for PolicyViolation {}

type Names = BTreeSet<String>;
static POLICY: LazyLock<BTreeMap<String, Names>> = LazyLock::new(|| {
    serde_json::from_str(include_str!(
        "../../../core/capabilities/sandbox_libraries.json"
    ))
    .expect("embedded SDK policy")
});
static FORBIDDEN: LazyLock<regex::Regex> = LazyLock::new(|| {
    regex::Regex::new(r"\b(System\.(IO|Net|Reflection|Diagnostics|Runtime\.InteropServices|Xml)|DllImport|Process|Directory|Environment|Assembly|Activator|Type\.GetType|HttpClient|Socket|SandboxRuntime|X(Document|Element)\.Load(Async)?)\b").expect("C# policy")
});

fn children(node: Node) -> Vec<Node> {
    let mut c = node.walk();
    node.named_children(&mut c).collect()
}
fn text<'a>(node: Node, source: &'a str) -> &'a str {
    &source[node.byte_range()]
}
pub fn parse(lang: &str, source: &str) -> Result<Tree> {
    let (grammar, label) = match lang {
        "python" => (tree_sitter_python::LANGUAGE, "Python"),
        "go" => (tree_sitter_go::LANGUAGE, "Go"),
        "javascript" => (tree_sitter_javascript::LANGUAGE, "JavaScript"),
        "typescript" => (tree_sitter_typescript::LANGUAGE_TYPESCRIPT, "TypeScript"),
        "csharp" => (tree_sitter_c_sharp::LANGUAGE, "C#"),
        _ => bail!("unsupported SDK"),
    };
    let mut parser = Parser::new();
    parser.set_language(&grammar.into())?;
    let tree = parser.parse(source, None).context("parse error")?;
    let mut node = tree.root_node();
    if node.has_error() {
        // Include anonymous missing tokens and keep the submitted text out of diagnostics.
        while !node.is_error() && !node.is_missing() {
            let mut cursor = node.walk();
            let Some(child) = node.children(&mut cursor).find(Node::has_error) else {
                break;
            };
            node = child;
        }
        let row = source[..node.start_byte()]
            .rsplit('\n')
            .next()
            .unwrap_or_default();
        return Err(SyntaxError {
            label,
            line: node.start_position().row + 1,
            column: row.encode_utf16().count() + 1,
            revision: sandbox_protocol::hash(source.as_bytes()),
        }
        .into());
    }
    Ok(tree)
}
pub fn entrypoints<'a>(root: Node, source: &'a str) -> Vec<&'a str> {
    let mut names = Vec::new();
    declarations(root, source, &mut names);
    names
}

fn declarations<'a>(node: Node, source: &'a str, names: &mut Vec<&'a str>) {
    for n in children(node) {
        match n.kind() {
            "function_definition"
            | "function_declaration"
            | "method_declaration"
            | "local_function_statement" => (),
            "variable_declarator"
                if n.child_by_field_name("value").is_some_and(|v| {
                    matches!(v.kind(), "arrow_function" | "function_expression")
                }) => {}
            "export_statement"
            | "decorated_definition"
            | "global_statement"
            | "lexical_declaration"
            | "variable_declaration" => {
                declarations(n, source, names);
                continue;
            }
            "class_declaration"
                if n.child_by_field_name("name")
                    .is_some_and(|v| text(v, source) == "UserCode") =>
            {
                if let Some(body) = n.child_by_field_name("body") {
                    declarations(body, source, names);
                }
                continue;
            }
            _ => continue,
        }
        if let Some(id) = n.child_by_field_name("name")
            && id.kind() == "identifier"
        {
            names.push(text(id, source));
        }
    }
}
fn python_import(module: &str, roots: &Names) -> Result<()> {
    let deny = &POLICY["PYTHON_FORBIDDEN_IMPORT_ROOTS"];
    let rejected = || format!("import is not allowed in SDK: {module}");
    ensure!(
        !module.starts_with('.') && !deny.contains(module.split('.').next().unwrap_or("")),
        rejected()
    );
    let mut prefix = module;
    loop {
        ensure!(!deny.contains(prefix), rejected());
        if POLICY["PYTHON_ALLOWED_IMPORT_ROOTS"].contains(prefix) || roots.contains(prefix) {
            return Ok(());
        }
        prefix = prefix.rsplit_once('.').with_context(rejected)?.0;
    }
}

pub(crate) fn libraries(lang: &str) -> Result<(&'static Names, Option<&'static Names>)> {
    let (modules, builtins) = match lang {
        "python" => (
            "PYTHON_ALLOWED_IMPORT_ROOTS",
            Some("PYTHON_SANDBOX_BUILTINS"),
        ),
        "javascript" | "typescript" => ("NODE_ALLOWED_PACKAGES", Some("NODE_SAFE_GLOBALS")),
        "go" => ("GO_ALLOWED_STDLIB_MODULES", None),
        "csharp" => ("CSHARP_ALLOWED_USINGS", None),
        _ => bail!("unknown language"),
    };
    Ok((&POLICY[modules], builtins.map(|key| &POLICY[key])))
}

fn python_statement(node: Node, src: &str, roots: &Names, io_aliases: &mut Names) -> Result<()> {
    let value = text(node, src);
    if let Some(module) = node.child_by_field_name("module_name") {
        let module = text(module, src);
        python_import(module, roots)?;
        ensure!(
            module != "io"
                || !value
                    .split(|c: char| c.is_whitespace() || "(),".contains(c))
                    .any(|s| matches!(s, "open" | "*")),
            "io.open is not allowed in SDK"
        );
    } else {
        let mut cursor = node.walk();
        for name in node.children_by_field_name("name", &mut cursor) {
            let module = text(name.child_by_field_name("name").unwrap_or(name), src);
            python_import(module, roots)?;
            if module == "io"
                && let Some(alias) = name.child_by_field_name("alias")
            {
                io_aliases.insert(text(alias, src).to_owned());
            }
        }
    }
    Ok(())
}

#[derive(Default)]
struct Review {
    csharp: String,
    imports: Vec<String>,
    io_aliases: Names,
    open_receivers: Names,
}

fn policy(
    lang: &str,
    node: Node,
    src: &str,
    roots: &Names,
    review: &mut Review,
    depth: u16,
) -> Result<()> {
    ensure!(depth < 256, "excessive syntax nesting");
    let kind = node.kind();
    let value = text(node, src);
    match (lang, kind) {
        ("csharp", "preproc_line") => bail!("source line directives are not allowed"),
        ("go", "comment") if value.starts_with("//line ") || value.starts_with("/*line ") => {
            bail!("source line directives are not allowed")
        }
        ("javascript" | "typescript", "comment")
            if value.contains("sourceURL=") || value.contains("sourceMappingURL=") =>
        {
            bail!("external source remapping is not allowed")
        }
        ("go", "import_spec") => {
            let path = text(
                node.child_by_field_name("path").context("missing import")?,
                src,
            )
            .trim_matches(['"', '\u{60}']);
            let deny = &POLICY["GO_FORBIDDEN_IMPORTS"];
            ensure!(
                POLICY["GO_ALLOWED_STDLIB_MODULES"].contains(path)
                    && !deny.contains(path)
                    && !deny.contains(path.split('/').next().unwrap_or("")),
                "go import is not allowed in SDK: {path}"
            );
        }
        ("python", "import_statement" | "import_from_statement") => {
            if let Err(error) = python_statement(node, src, roots, &mut review.io_aliases) {
                let line = node.start_position().row + 1;
                review.imports.push(format!("{line}: {value} ({error})"));
            }
            return Ok(());
        }
        ("python", "identifier") => {
            let attr = node
                .parent()
                .is_some_and(|n| n.child_by_field_name("attribute") == Some(node));
            let builtin = if attr {
                "PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES"
            } else {
                "PYTHON_FORBIDDEN_BUILTIN_NAMES"
            };
            ensure!(
                !POLICY[builtin].contains(value)
                    && !POLICY["PYTHON_FORBIDDEN_DUNDER_NAMES"].contains(value)
                    && !(attr && POLICY["PYTHON_FORBIDDEN_FRAME_ATTRIBUTES"].contains(value)),
                "forbidden Python API {value}"
            );
            if attr
                && value == "open"
                && let Some(object) = node.parent().and_then(|n| n.child_by_field_name("object"))
                && object.kind() == "identifier"
            {
                review.open_receivers.insert(text(object, src).to_owned());
            }
        }
        ("csharp", "using_directive") => {
            let namespace = value
                .trim_start_matches("using")
                .trim_end_matches(';')
                .trim();
            ensure!(
                POLICY["CSHARP_ALLOWED_USINGS"].contains(namespace),
                "csharp using is not allowed in SDK: {namespace}"
            );
        }
        ("csharp", k)
            if k == "comment" || k.ends_with("string_literal") || k == "character_literal" =>
        {
            return Ok(());
        }
        ("csharp", _) if node.child_count() == 0 => {
            if value != "." && !review.csharp.ends_with('.') {
                review.csharp.push(' ');
            }
            review.csharp.push_str(value);
        }
        _ => (),
    }
    let mut cursor = node.walk();
    for n in node.children(&mut cursor) {
        policy(lang, n, src, roots, review, depth + 1)?;
    }
    Ok(())
}

#[derive(Debug)]
pub struct Prepared {
    pub entry: String,
    pub code: String,
    // (one-based line, original UTF-16 column, inserted UTF-16 units)
    pub probes: Vec<[usize; 3]>,
}

pub fn prepare(
    lang: &str,
    source: &str,
    selected: Option<&str>,
    roots: &Names,
    debug: bool,
) -> Result<Prepared> {
    ensure!(
        !source.is_empty() && source.len() <= 1 << 20,
        "invalid source size"
    );
    let tree = parse(lang, source)?;
    let root = tree.root_node();
    let mut review = Review::default();
    policy(lang, root, source, roots, &mut review, 0)
        .map_err(|e| PolicyViolation(e.to_string()))?;
    if !review.imports.is_empty() {
        return Err(
            PolicyViolation(format!("Forbidden lines:\n{}", review.imports.join("\n"))).into(),
        );
    }
    // An import can follow a function definition. Resolve module names after the full walk.
    ensure!(
        !review.open_receivers.contains("io")
            && review.io_aliases.is_disjoint(&review.open_receivers),
        PolicyViolation("forbidden Python API open".into())
    );
    if lang == "csharp" {
        ensure!(
            !FORBIDDEN.is_match(&review.csharp.replace("System.Xml.Linq", "Linq")),
            PolicyViolation("csharp API is not allowed in SDK".into())
        );
    }
    let mut candidates = entrypoints(root, source)
        .into_iter()
        .filter(|name| selected.is_none_or(|s| s == *name));
    let entry = candidates
        .next()
        .context("expected a matching top-level function")?;
    ensure!(
        candidates.next().is_none(),
        "specify a unique entrypoint when declaring multiple functions"
    );
    let mut probes = Vec::new();
    let code = if debug && lang != "python" {
        let mut edits = Edits {
            lang,
            src: source,
            points: Vec::new(),
        };
        edits.visit(root, None, "");
        ensure!(!edits.points.is_empty(), "no executable block for debugger");
        let mut output = String::new();
        let mut start = 0;
        let (mut row, mut column) = (1, 1);
        for (pos, fragment) in edits.points {
            ensure!(pos >= start, "overlapping probes");
            for unit in source[start..pos].encode_utf16() {
                if unit == 10 {
                    row += 1;
                    column = 1;
                } else {
                    column += 1;
                }
            }
            ensure!(!fragment.contains('\n'), "probe changed line count");
            probes.push([row, column, fragment.encode_utf16().count()]);
            output.push_str(&source[start..pos]);
            output.push_str(&fragment);
            start = pos;
        }
        output.push_str(&source[start..]);
        parse(lang, &output)?;
        output
    } else {
        source.to_owned()
    };
    Ok(Prepared {
        entry: entry.to_owned(),
        code,
        probes,
    })
}

struct Edits<'a> {
    lang: &'a str,
    src: &'a str,
    points: Vec<(usize, String)>,
}
impl<'a> Edits<'a> {
    fn names(&self, n: Node) -> Vec<&'a str> {
        match n.kind() {
            "identifier" if text(n, self.src) != "_" => vec![text(n, self.src)],
            // The C# type precedes its declarators and can be a plain identifier.
            "variable_declaration" => children(n)
                .into_iter()
                .filter(|x| x.kind() == "variable_declarator")
                .flat_map(|x| self.names(x))
                .collect(),
            // C# rejects a read before the first assignment. The name is the only child here.
            "variable_declarator" if self.lang == "csharp" && n.named_child_count() < 2 => vec![],
            "object_pattern" | "array_pattern" | "rest_pattern" => children(n)
                .into_iter()
                .flat_map(|x| self.names(x))
                .collect(),
            "shorthand_property_identifier_pattern" => vec![text(n, self.src)],
            "pair_pattern" => n
                .child_by_field_name("value")
                .map(|x| self.names(x))
                .unwrap_or_default(),
            "assignment_pattern"
            | "object_assignment_pattern"
            | "range_clause"
            | "for_in_statement" => n
                .child_by_field_name("left")
                .map(|x| self.names(x))
                .unwrap_or_default(),
            "formal_parameters"
            | "parameter_list"
            | "expression_list"
            | "var_declaration"
            | "lexical_declaration"
            | "local_declaration_statement" => children(n)
                .into_iter()
                .flat_map(|x| self.names(x))
                .collect(),
            "parameter" if self.lang == "csharp" && text(n, self.src).starts_with("out ") => vec![],
            "parameter_declaration" | "var_spec" => n
                .children_by_field_name("name", &mut n.walk())
                .flat_map(|x| self.names(x))
                .collect(),
            "short_var_declaration"
            | "parameter"
            | "required_parameter"
            | "optional_parameter"
            | "variable_declarator" => ["left", "name", "pattern"]
                .into_iter()
                .find_map(|field| n.child_by_field_name(field))
                .map(|x| self.names(x))
                .unwrap_or_default(),
            _ => vec![],
        }
    }
    // Only unconditional calls assign their out arguments on every path.
    fn out_locals(&self, statement: Node) -> Vec<&'a str> {
        if self.lang != "csharp" {
            return vec![];
        }
        let call = match statement.kind() {
            "expression_statement" => statement.named_child(0),
            "if_statement" => statement.child_by_field_name("condition"),
            _ => None,
        };
        let Some(arguments) = call
            .filter(|node| {
                node.kind() == "invocation_expression" && !text(*node, self.src).contains("?.")
            })
            .and_then(|node| node.child_by_field_name("arguments"))
        else {
            return vec![];
        };
        children(arguments)
            .into_iter()
            .flat_map(children)
            .filter(|node| node.kind() == "declaration_expression")
            .filter_map(|node| node.child_by_field_name("name"))
            .flat_map(|node| self.names(node))
            .collect()
    }
    fn probe(&self, n: Node, scope: &[&str], frame: &str, declared: &[&str]) -> String {
        let line = n.start_position().row + 1;
        let mut seen = BTreeSet::new();
        let visible = scope
            .iter()
            .filter(|s| seen.insert(**s))
            .collect::<Vec<_>>();
        let pending = declared
            .iter()
            .filter(|name| seen.insert(**name))
            .take(crate::debug::ROOT_PROBE.saturating_sub(visible.len()))
            .map(|name| format!(r#","{name}""#))
            .collect::<String>();
        let fields = visible
            .iter()
            .take(crate::debug::ROOT_PROBE)
            .map(|s| match self.lang {
                "go" => format!(r#""{s}":{s}"#),
                "csharp" => format!(r#"["{s}"]={s}"#),
                _ => s.to_string(),
            })
            .collect::<Vec<_>>()
            .join(",");
        match self.lang {
            "go" => format!("linnexDebugLine({line},map[string]any{{{fields}}}{pending});"),
            "csharp" => format!(
                "{frame}.Line({line},new System.Collections.Generic.Dictionary<string,object?>{{{fields}}}{pending});"
            ),
            _ => format!("globalThis.linnexDebugLine({line},{{{fields}}}{pending});"),
        }
    }
    fn visit(&mut self, n: Node, scope: Option<&[&'a str]>, frame: &str) {
        let body = n.child_by_field_name("body");
        let params = n
            .child_by_field_name("parameters")
            .or_else(|| n.child_by_field_name("parameter"));
        let args;
        let new_frame;
        let mut scope = scope;
        let mut frame = frame;
        if let (Some(params), Some(body)) = (params, body) {
            args = self.names(params);
            scope = Some(&args);
            if n.kind() == "arrow_function" && body.kind() != "statement_block" {
                self.points.push((
                    body.start_byte(),
                    format!("{{{}return (", self.probe(body, &args, frame, &[])),
                ));
                self.visit(body, scope, frame);
                self.points.push((body.end_byte(), ");}".into()));
                return;
            }
            if self.lang == "csharp" && body.kind() == "block" {
                new_frame = format!("__linnexFrame{}", body.start_byte());
                frame = &new_frame;
                self.points.push((
                    body.start_byte() + 1,
                    format!("using var {frame}=new UserCode.DebugFrame();"),
                ));
            }
        }
        if let Some(names) = scope
            && matches!(
                n.kind(),
                "statement_list"
                    | "statement_block"
                    | "block"
                    | "switch_section"
                    | "switch_case"
                    | "switch_default"
            )
        {
            let mut local = names.to_vec();
            let statements = children(n);
            if matches!(self.lang, "javascript" | "typescript") {
                let shadowed = statements
                    .iter()
                    .filter(|s| s.kind() == "lexical_declaration")
                    .flat_map(|s| self.names(*s))
                    .collect::<NamesRef>();
                local.retain(|name| !shadowed.contains(name));
            }
            let mut declared = statements
                .iter()
                .filter(|stmt| {
                    stmt.kind().ends_with("_declaration")
                        || stmt.kind() == "local_declaration_statement"
                })
                .flat_map(|stmt| self.names(*stmt))
                .collect::<Vec<_>>();
            // C# allows a declaration without an initializer, but a probe must
            // wait for definite assignment before referring to that local.
            if self.lang == "csharp" {
                for stmt in &statements {
                    declared.extend(self.out_locals(*stmt));
                    if stmt.kind() != "local_declaration_statement" {
                        continue;
                    }
                    for declaration in children(*stmt) {
                        for var in children(declaration) {
                            if var.kind() == "variable_declarator"
                                && var.named_child_count() == 1
                                && let Some(name) = var.child_by_field_name("name")
                            {
                                declared.extend(self.names(name));
                            }
                        }
                    }
                }
            }
            for stmt in statements {
                if stmt.kind() == "expression_statement"
                    && stmt.named_child(0).is_some_and(|v| v.kind() == "string")
                {
                    continue;
                }
                let k = stmt.kind();
                if (k.ends_with("_statement") || k.ends_with("_declaration"))
                    && !matches!(
                        k,
                        "function_declaration"
                            | "local_function_statement"
                            | "empty_statement"
                            | "labeled_statement"
                    )
                {
                    self.points.push((
                        stmt.start_byte(),
                        self.probe(stmt, &local, frame, &declared),
                    ));
                }
                local.extend(self.out_locals(stmt));
                self.visit(stmt, Some(&local), frame);
                if k.ends_with("_declaration") || k == "local_declaration_statement" {
                    local.extend(self.names(stmt));
                } else if self.lang == "csharp"
                    && k == "expression_statement"
                    && let Some(expr) = stmt.named_child(0)
                    && expr.kind() == "assignment_expression"
                    && let Some(left) = expr.child_by_field_name("left")
                    && left.kind() == "identifier"
                    && declared.contains(&text(left, self.src))
                    && !local.contains(&text(left, self.src))
                {
                    local.push(text(left, self.src));
                }
            }
            return;
        }
        // Loop bindings are visible in the body, never while computing the iterable.
        let mut loop_scope = scope.unwrap_or_default().to_vec();
        if n.kind() == "for_statement" {
            for clause in children(n) {
                if clause.kind() == "range_clause" || clause.kind() == "lexical_declaration" {
                    loop_scope.extend(self.names(clause));
                } else if clause.kind() == "for_clause"
                    && let Some(init) = clause.child_by_field_name("initializer")
                {
                    loop_scope.extend(self.names(init));
                }
            }
        } else if matches!(n.kind(), "for_in_statement" | "foreach_statement")
            && let Some(left) = n.child_by_field_name("left")
        {
            loop_scope.extend(self.names(left));
        }
        for c in children(n) {
            let scope = if Some(c) == body && scope.is_some() && params.is_none() {
                Some(loop_scope.as_slice())
            } else {
                scope
            };
            let embedded = scope.is_some()
                && self.lang != "go"
                && c.kind().ends_with("_statement")
                && !matches!(c.kind(), "empty_statement" | "labeled_statement")
                && (n.kind() == "else_clause"
                    || [
                        body,
                        n.child_by_field_name("consequence"),
                        n.child_by_field_name("alternative"),
                    ]
                    .contains(&Some(c)));
            if embedded {
                self.points.push((
                    c.start_byte(),
                    format!("{{{}", self.probe(c, scope.unwrap_or_default(), frame, &[])),
                ));
            }
            self.visit(c, scope, frame);
            if embedded {
                self.points.push((c.end_byte(), "}".into()));
            }
        }
    }
}
type NamesRef<'a> = BTreeSet<&'a str>;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn syntax_errors_locate_the_first_invalid_line_without_echoing_source() {
        let code = "async def run(args, state):\n    return state\ninvalid syntax here";
        let err = parse("python", code).unwrap_err();
        assert_eq!(err.to_string(), "invalid Python source at line 3");
    }

    #[test]
    fn rejects_source_remapping_directives_but_not_quoted_text() {
        for (lang, code) in [
            ("go", "//line other.go:999\nfunc run(){}"),
            ("javascript", "function run(){}\n//# sourceURL=foreign.js"),
            (
                "typescript",
                "function run(){}\n//# sourceMappingURL=foreign.map",
            ),
            ("csharp", "#line 100 \"foreign.cs\"\nint Run() => 5;"),
        ] {
            let result = prepare(lang, code, None, &Names::new(), false);
            assert!(result.is_err_and(|e| e.is::<PolicyViolation>()), "{lang}");
        }
        assert!(
            prepare(
                "javascript",
                "function run(){return '//# sourceURL=ok';}",
                None,
                &Names::new(),
                false
            )
            .is_ok()
        );
    }
    #[test]
    fn sdk_policy_rejects_forbidden_code_during_publication() {
        for code in [
            "import os\ndef run(): pass",
            "def run(): return eval('1 + 1')",
        ] {
            let err = prepare("python", code, None, &Names::new(), false).unwrap_err();
            assert!(err.is::<PolicyViolation>(), "{err}");
        }
    }

    #[test]
    fn python_checks_import_syntax_and_reports_every_forbidden_statement() {
        let source = "from apps.flows.src.runtime.nodes import NodeConstructor\nimport core.context\nasync def run(args, state):\n    import json, apps as alias\n    return {}";
        let roots = Names::from(["apps".into(), "core".into()]);
        let error = prepare("python", source, None, &roots, false).unwrap_err();
        assert!(error.is::<PolicyViolation>());
        let message = error.to_string();
        for expected in [
            "1: from apps.flows.src.runtime.nodes import NodeConstructor",
            "2: import core.context",
            "4: import json, apps as alias",
        ] {
            assert!(message.contains(expected), "{message}");
        }
        let source = "def run(args, state):\n    return \"\"\"Example:\nimport core.context\nfrom apps.flows import demo\n\"\"\"";
        let Prepared { code, .. } = prepare("python", source, None, &Names::new(), false).unwrap();
        assert_eq!(code, source);
    }

    #[test]
    fn entrypoint_is_a_unique_top_level_identifier() {
        for (lang, code) in [
            (
                "python",
                "class X:\n    def hidden(self): pass\nasync def target(): pass\ndef other(): pass",
            ),
            (
                "javascript",
                r#"const text = "function hidden() {}"; export const target = () => 0; function other(){}"#,
            ),
            (
                "typescript",
                "interface X { hidden(): void }\nexport function target() {}\nfunction other() {}",
            ),
            (
                "go",
                "package main\n// func hidden(){}\nfunc target(){}\nfunc other(){}",
            ),
            (
                "csharp",
                "// void hidden(){}\nvoid target(){}\nvoid other(){}",
            ),
        ] {
            let tree = parse(lang, code).unwrap();
            assert_eq!(
                entrypoints(tree.root_node(), code),
                ["target", "other"],
                "{lang}"
            );
            let select = |name| prepare(lang, code, name, &Names::new(), false);
            assert!(select(None).is_err(), "{lang}");
            assert_eq!(select(Some("target")).unwrap().entry, "target", "{lang}");
            assert_eq!(select(Some("other")).unwrap().entry, "other");
            for bad in ["hidden", "", "target()", "target;", "1target", "target\n"] {
                assert!(select(Some(bad)).is_err(), "{lang} {bad}");
            }
        }
        assert!(
            prepare(
                "python",
                "def run(): pass\ndef run(): pass",
                None,
                &Names::new(),
                false
            )
            .is_err()
        );
    }
    #[test]
    fn publication_checks_standard_libraries_and_sdk_roots() {
        let roots = Names::from(["wiki".into()]);
        for module in [
            "csv",
            "json",
            "pathlib",
            "urllib.parse",
            "pandas",
            "hmac",
            "tomllib",
            "wiki",
        ] {
            python_import(module, &roots).unwrap();
        }
        for module in [
            "urllib.request",
            "requests",
            "httpx",
            "httpx2",
            "os",
            "apps.flows.src.runtime.exceptions",
            "core.capabilities",
        ] {
            assert!(
                python_import(module, &roots)
                    .unwrap_err()
                    .to_string()
                    .contains("import is not allowed")
            );
        }
        for module in [
            "encoding/json",
            "encoding/csv",
            "encoding/xml",
            "encoding/binary",
            "net/http",
            "os",
        ] {
            let source = format!("package main\nimport {module:?}\nfunc run() {{}}");
            let allowed = prepare("go", &source, None, &roots, false).is_ok();
            assert_eq!(allowed, module.starts_with("encoding/"), "{module}");
        }
    }

    #[test]
    fn go_policy_checks_each_real_import_including_aliases() {
        for (imports, allowed) in [
            ("", true),
            ("import \"strings\"", true),
            ("import (\n\"fmt\"\n\"strings\"\n)", true),
            ("import \"os\"", false),
            ("import . \"os\"", false),
            ("import alias \"os/exec\"", false),
            ("import (\n\"fmt\"\n renamed \"net/http\"\n)", false),
        ] {
            let source = format!(
                "package main\n{imports}\nfunc Run(){{\n// import \"syscall\"\n_ = \"import \\\"os\\\"\"\n}}\n"
            );
            assert_eq!(
                prepare("go", &source, None, &Names::new(), false).is_ok(),
                allowed,
                "{imports}"
            );
        }
    }
    #[test]
    fn csharp_policy_checks_code_and_ignores_comments_and_literals() {
        let safe = "using System;\nusing System.Collections.Generic;\nusing System.Linq;\nusing System.Text.RegularExpressions;\nusing System.Threading.Tasks;\nobject Run(){ // System.Diagnostics.Process.Start()\nreturn \"Process the Environment Directory\";}";
        prepare("csharp", safe, None, &Names::new(), false).unwrap();
        for code in [
            "using System.Net.Http;\nobject Run(){return null;}",
            "object Run(){return System.Diagnostics.Process.Start(\"ls\");}",
            "object Run(){return System.Reflection.Assembly.Load(new byte[0]);}",
        ] {
            assert!(prepare("csharp", code, None, &Names::new(), false).is_err());
        }
    }
    #[test]
    fn csharp_probes_read_only_assigned_variables() {
        let source =
            "object run(){\nJsonDocument late;\nvar ready = 1;\nlate = Parse();\nreturn ready;}";
        let Prepared { code, .. } = prepare("csharp", source, None, &Names::new(), true).unwrap();
        assert!(
            code.contains(r#"{["ready"]=ready},"late");late = Parse()"#),
            "{code}"
        );
        assert!(
            code.contains(r#"{["ready"]=ready,["late"]=late});return ready"#),
            "{code}"
        );
    }
    #[test]
    fn csharp_out_variables_follow_definite_assignment() {
        let source =
            "int run(){\nif(int.TryParse(\"42\",out var total)){\nreturn total;}\nreturn 0;}";
        let Prepared { code, .. } = prepare("csharp", source, None, &Names::new(), true).unwrap();
        assert!(code.contains(r#"{},"total");if"#), "{code}");
        assert!(
            code.contains(r#"{["total"]=total});return total;"#),
            "{code}"
        );
    }
    #[test]
    fn lexical_bindings_and_loop_items_are_only_read_in_scope() {
        for language in ["javascript", "typescript"] {
            let source = "function run(args){\nconst {x, y: alias} = args;\nfor (let item of args.items){\nlet x = item;\nreturn x;\n}\nreturn alias;\n}";
            let Prepared { code, .. } =
                prepare(language, source, None, &Names::new(), true).unwrap();
            assert!(code.contains(r#"Line(2,{args},"x","alias")"#), "{code}");
            assert!(code.contains(r#"Line(4,{args,alias,item},"x")"#), "{code}");
            assert!(code.contains("Line(5,{args,alias,item,x})"), "{code}");
            assert!(code.contains("Line(7,{args,x,alias})"), "{code}");
        }
    }
    #[test]
    fn embedded_breakpoints_preserve_syntax_and_line_numbers() {
        for (lang, source, probe) in [
            (
                "javascript",
                "const run = x =>\n x * 2;",
                "linnexDebugLine(2,{x})",
            ),
            (
                "typescript",
                "function run(x:number){if(x)\n return x; else\n return 0;}",
                "linnexDebugLine(3,{x})",
            ),
            (
                "csharp",
                "int run(int x){if(x>0)\n return x; else\n return 0;}",
                ".Line(3,",
            ),
        ] {
            let Prepared { code, .. } = prepare(lang, source, None, &Names::new(), true).unwrap();
            assert!(code.contains(probe), "{lang}: {code}");
        }
    }
}
