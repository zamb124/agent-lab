use serde_json::{Value, json};
use std::{
    fs,
    io::{BufRead, BufReader, Write},
    process::{Command, Stdio},
    thread,
};

const ID: &str = "00000000000000000000000000000001";
const DATA: &str =
    r#"{"args":{"text":"привет 世界","number":9007199254740993},"state":{},"metadata":{"tag":7}}"#;

fn cli(script: &str) -> Value {
    json!({"kind":"cli","argv":["sh","-c",script,"sh"],"input":"stdin_json","output":"json","cpu_seconds":0,"output_bytes":65536,"bootstrap":false})
}

fn run(spec: Value, input: &str, replies: &str) -> String {
    let tmp = tempfile::tempdir().unwrap();
    fs::write(tmp.path().join(".linnex-task.json"), spec.to_string()).unwrap();
    fs::write(tmp.path().join("source"), "payload").unwrap();
    let mut guest = Command::new(env!("CARGO_BIN_EXE_sandbox-guest"))
        .current_dir(tmp.path())
        .arg("--task")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = guest.stdin.take().unwrap();
    let _ = write!(stdin, "{ID}:0:invoke {input}\n{replies}");
    drop(stdin);
    let output = guest.wait_with_output().unwrap();
    assert!(!tmp.path().join("bin").exists());
    let frames = String::from_utf8(output.stdout).unwrap();
    if !output.status.success() {
        assert!(!frames.contains(":result "), "{frames}");
    }
    frames
}

fn result(frames: &str) -> Value {
    let (_, body) = frames
        .lines()
        .last()
        .unwrap()
        .split_once(":result ")
        .unwrap_or_else(|| panic!("{frames}"));
    serde_json::from_str(body).unwrap()
}

#[test]
fn structured_cli_preserves_types_and_unicode() {
    let frames = run(cli("cat"), DATA, "");
    assert!(frames.starts_with("{\"ready\":\"program\"}\n"));
    assert_eq!(
        result(&frames),
        serde_json::from_str::<Value>(DATA).unwrap()
    );
}

#[test]
fn text_argv_metadata_and_environment_are_local() {
    let jobs: Vec<_> = (0..16)
        .map(|id| {
            thread::spawn(move || {
                let mut task =
                    cli(r#"printf '%s|%s|%s' "$INVOCATION" "$1" "$PLATFORM_A2A_METADATA""#);
                task["input"] = json!("argv_text");
                task["output"] = json!("text");
                let mut data: Value = serde_json::from_str(DATA).unwrap();
                data["env"] = json!({"INVOCATION":id.to_string()});
                let frames = run(task, &data.to_string(), "");
                assert_eq!(
                    result(&frames)["text"],
                    format!("{id}|привет 世界|{{\"tag\":7}}")
                );
            })
        })
        .collect();
    for job in jobs {
        job.join().unwrap();
    }
}

#[test]
fn rejects_untrusted_control_fields() {
    for data in [
        "{}",
        "null",
        "{} {}",
        r#"{"args":{},"state":{},"metadata":{},"argv":[]}"#,
        r#"{"args":{},"state":{},"metadata":{},"env":{"a":7}}"#,
    ] {
        assert!(!run(cli("cat"), data, "").contains(":result "));
    }
    for (key, value) in [
        ("unknown", json!(true)),
        ("argv", json!([])),
        ("output", json!("auto")),
        ("listen_port", json!(90)),
    ] {
        let mut spec = cli("cat");
        spec[key] = value;
        assert!(!run(spec, DATA, "").contains(":result "));
    }
}

#[test]
fn one_object_or_explicit_text() {
    for bad in ["null", "{} {}", "[]", "plain", "{bad"] {
        let frames = run(cli(&format!("cat >/dev/null; echo '{bad}'")), DATA, "");
        assert!(frames.contains(":1:error "), "{frames}");
    }
    let mut spec = cli("cat >/dev/null; printf '{}'");
    spec["output"] = json!("text");
    assert_eq!(result(&run(spec, DATA, ""))["text"], "{}");
}

#[test]
fn bounded_output_and_exit_status() {
    for script in ["yes", "yes >&2"] {
        let frames = run(cli(script), DATA, "");
        assert!(frames.contains("guest output limit exceeded"), "{frames}");
    }
    let frames = run(cli("cat >/dev/null; echo failed >&2; exit 17"), DATA, "");
    assert!(
        frames.contains(":1:error \"guest cli exited 17: failed\""),
        "{frames}"
    );
}

#[test]
fn capability_frames_are_bound_to_the_invocation() {
    let spec = cli(
        r#"cat >/dev/null; echo '{"name":"one"}' >&3; read -r a <&4; echo '{"name":"two"}' >&3; read -r b <&4; echo "{\"values\":[$a,$b]}""#,
    );
    let frames = run(
        spec.clone(),
        DATA,
        &format!("{ID}:1:reply 11\n{ID}:2:reply 22\n"),
    );
    assert_eq!(result(&frames), json!({"values":[11,22]}));
    assert!(
        frames.contains(":1:call ") && frames.contains(":2:call ") && frames.contains(":3:result ")
    );
    for reply in [
        "",
        ":1:reply bad\n",
        ":2:reply {}\n",
        ":1:invoke {}\n",
        ":1:reply {}\r\n",
    ] {
        let frames = run(spec.clone(), DATA, &format!("{ID}{reply}"));
        assert!(frames.contains(":2:error "), "{frames}");
        assert!(!frames.contains(":result "));
    }
    let frames = run(spec, DATA, &format!("{}:1:reply 9\n", "a".repeat(32)));
    assert!(frames.contains(":2:error "), "{frames}");
}

#[test]
fn truncated_tool_messages_never_succeed() {
    for fragment in ["{", "{}", "{bad}\n"] {
        let frames = run(
            cli(&format!(
                "cat >/dev/null; printf '{fragment}' >&3; echo '{{}}'"
            )),
            DATA,
            "",
        );
        assert!(frames.contains(":1:error "), "{frames}");
    }
}

fn sdk(script: &str, bootstrap: bool) -> Value {
    let mut spec = cli(script);
    spec["output"] = json!("sdk");
    spec["bootstrap"] = json!(bootstrap);
    spec
}

#[test]
fn sdk_result_is_ordered_after_calls_and_before_runtime_shutdown() {
    for bootstrap in [true, false] {
        let ready = if bootstrap { "echo ready >&3;" } else { "" };
        let program = format!(
            r#"{ready}
            read -r input
            echo '{{"name":"tools.finish"}}' >&3
            read -r reply <&4
            echo '{{"fake":true}}'
            printf 'result %s\n' "$reply" >&3
            exec sleep 30"#
        );
        let started = std::time::Instant::now();
        let frames = run(
            sdk(&program, bootstrap),
            DATA,
            &format!("{ID}:1:reply {{\"ok\":true}}\n"),
        );
        assert!(started.elapsed().as_secs() < 10, "{frames}");
        assert!(frames.contains(":1:call "), "{frames}");
        assert_eq!(result(&frames), json!({"ok": true}));
    }
}

#[test]
fn only_an_assigned_sdk_can_complete_over_the_call_channel() {
    for command in [
        "echo '{}'",
        "printf 'result {}' >&3",
        "echo 'result null' >&3",
        "echo 'result invalid' >&3",
        "echo 'result {} {}' >&3",
    ] {
        let spec = sdk(&format!("cat >/dev/null; {command}"), false);
        assert!(run(spec, DATA, "").contains(":1:error "), "{command}");
    }
    let mut limited = sdk("cat >/dev/null; echo 'result {\"too\":123}' >&3", false);
    limited["output_bytes"] = json!(4);
    assert!(run(limited, DATA, "").contains("guest output limit exceeded"));
    let cli_task = cli("cat >/dev/null; echo 'result {}' >&3; echo '{}'");
    assert!(run(cli_task, DATA, "").contains("unexpected SDK result"));
    assert!(run(sdk("echo wrong >&3", true), DATA, "").is_empty());
}

#[test]
fn build_stages_only_declared_inputs() {
    let mut task = json!({
        "kind":"build", "inputs":[],
        "steps":[["sh","-ec","test ! -e source && test ! -e .linnex-task.json && echo ok > report"]],
        "outputs":["report"]
    });
    assert_eq!(
        result(&run(task.clone(), "{}", ""))["files"]["report"],
        "b2sK"
    );
    for inputs in [
        json!(["../source"]),
        json!([".linnex-task.json"]),
        json!(["source", "source"]),
        json!(["missing"]),
    ] {
        task["inputs"] = inputs;
        assert!(!run(task.clone(), "{}", "").contains(":result "));
    }
}

#[test]
fn build_exports_only_declared_regular_files() {
    let mut task = json!({
        "kind":"build", "inputs":["source"],
        "steps":[
            ["mkdir","bin"],["cp","source","bin/out"],["chmod","+x","bin/out"],
            ["ln","-s","source","link"],["ln","-s","bin","dirlink"]
        ],
        "outputs":["bin/out"]
    });
    let frames = run(task.clone(), "{}", "");
    assert!(frames.starts_with("{\"ready\":\"build\"}"));
    assert_eq!(
        result(&frames),
        json!({"files":{"bin/out":"cGF5bG9hZA=="},"executables":["bin/out"]})
    );
    assert!(!run(task.clone(), DATA, "").contains(":result "));
    for files in [
        json!(["missing"]),
        json!(["bin/out", "bin/out"]),
        json!(["../source"]),
        json!(["/source"]),
        json!(["link"]),
        json!(["dirlink/out"]),
        json!(["."]),
        json!([".linnex-task.json"]),
    ] {
        task["outputs"] = files;
        assert!(run(task.clone(), "{}", "").contains(":1:error "));
    }
}

#[test]
fn build_exports_a_dependency_tree_without_following_links() {
    let mut task = json!({
        "kind":"build", "inputs":["source"],
        "steps":[["mkdir","-p","vendor/pkg"],["cp","source","vendor/pkg/code"],["chmod","+x","vendor/pkg/code"],["touch","vendor/pkg/empty"]],
        "outputs":["vendor/"]
    });
    let frames = run(task.clone(), "{}", "");
    assert_eq!(
        result(&frames),
        json!({"files":{"vendor/pkg/code":"cGF5bG9hZA==","vendor/pkg/empty":""},"executables":["vendor/pkg/code"]})
    );
    for invalid in [
        json!(["vendor"]),
        json!(["vendor/pkg/code/"]),
        json!(["vendor/", "vendor/pkg/"]),
    ] {
        let mut bad = task.clone();
        bad["outputs"] = invalid;
        assert!(run(bad, "{}", "").contains(":1:error "));
    }
    task["steps"]
        .as_array_mut()
        .unwrap()
        .push(json!(["ln", "-s", "../source", "vendor/link"]));
    assert!(run(task, "{}", "").contains(":1:error "));
}

#[test]
fn sdk_input_and_reply_limits_are_enforced() {
    let oversized = "1".repeat((1 << 20) + 256);
    assert!(!run(cli("cat"), &oversized, "").contains(":result "));
    let spec = cli("cat >/dev/null; echo '{}' >&3; read -r data <&4; echo '{}'");
    let frames = run(spec, DATA, &format!("{ID}:1:reply {oversized}\n"));
    assert!(frames.contains(":2:error "), "{frames}");
    assert!(!frames.contains(":result "));
}

#[test]
fn failure_details_are_bounded_on_utf8_boundaries() {
    let frames = run(
        cli(
            "cat >/dev/null; i=0; while [ $i -lt 2500 ]; do printf '界' >&2; i=$((i+1)); done; exit 7",
        ),
        DATA,
        "",
    );
    let error = frames
        .lines()
        .last()
        .unwrap()
        .split_once(":error ")
        .unwrap()
        .1;
    let detail = serde_json::from_str::<String>(error).unwrap();
    assert!(detail.starts_with("guest cli exited 7: "));
    assert!((4094..=4096).contains(&detail.len()));
}

#[test]
fn loopback_service_receives_text_and_metadata() {
    let port = std::net::TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port();
    let script = r#"
import json, os
from http.server import BaseHTTPRequestHandler,HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path == '/invoke'
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
HTTPServer(('127.0.0.1',int(os.environ['GUEST_LISTEN_PORT'])),Handler).serve_forever()
"#;
    let spec = json!({"kind":"a2a","listen_port":port,"argv":["python3","-c",script]});
    for _ in 0..2 {
        let frames = run(spec.clone(), DATA, "");
        assert_eq!(
            result(&frames),
            json!({"text":"привет 世界","metadata":{"tag":7}})
        );
    }
}

#[test]
fn invocation_cannot_start_before_ready() {
    let tmp = tempfile::tempdir().unwrap();
    fs::write(
        tmp.path().join(".linnex-task.json"),
        cli("touch called; cat").to_string(),
    )
    .unwrap();
    let mut guest = Command::new(env!("CARGO_BIN_EXE_sandbox-guest"))
        .arg("--task")
        .current_dir(tmp.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut reader = BufReader::new(guest.stdout.take().unwrap());
    let mut ready = String::new();
    reader.read_line(&mut ready).unwrap();
    assert_eq!(ready, "{\"ready\":\"program\"}\n");
    assert!(!tmp.path().join("called").exists());
    writeln!(guest.stdin.take().unwrap(), "{ID}:0:invoke {DATA}").unwrap();
    assert!(guest.wait().unwrap().success());
    assert!(tmp.path().join("called").exists());
}
