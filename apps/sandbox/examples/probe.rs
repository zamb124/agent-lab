//! Local operator diagnostics. Benchmarks use the same controller and wire protocol as production.
use anyhow::{Context, Result, ensure};
use sandbox::{
    engine::{Engine, Invocation},
    node::Worker,
    oci, registry,
    sdk::Validation,
    server,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashSet},
    io,
    time::{Duration, Instant},
};
use tokio::{
    task::JoinSet,
    time::{sleep, timeout},
};

#[derive(Deserialize)]
#[serde(tag = "mode", rename_all = "snake_case", deny_unknown_fields)]
enum Plan {
    Replay {
        cases: BTreeMap<String, Case>,
    },
    Latency {
        requests: Vec<Validation>,
        count: usize,
        hot: bool,
        markers: bool,
        transport: bool,
    },
    Load {
        count: usize,
        clients: Vec<usize>,
        hold: f64,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Case {
    args: serde_json::Map<String, Value>,
    state: serde_json::Map<String, Value>,
    expect: Expectation,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
enum Expectation {
    Result(Value),
    Handoff(String),
}

struct Handoff(Invocation);

impl std::fmt::Debug for Handoff {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        std::fmt::Display::fmt(self, f)
    }
}

impl std::fmt::Display for Handoff {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("execution stopped before external effect")
    }
}

impl std::error::Error for Handoff {}

struct Offline;
impl sandbox::node::Channel for Offline {
    async fn invoke(&mut self, body: Vec<u8>) -> Result<Vec<u8>> {
        Err(Handoff(serde_json::from_slice(&body)?).into())
    }
}

/// A handoff is a terminal observation. No response or external access is granted.
async fn replay(worker: &Worker, digest: &str, case: &Case) -> Result<&'static str> {
    let input = serde_json::to_vec(&json!({
        "args":case.args,"state":case.state,"metadata":{},"env":{}
    }))?;
    let mut first = None;
    for hot in [false, true] {
        if hot {
            worker.warm(digest).await?;
        }
        let attempt = worker.reserve(digest, false).await?;
        ensure!(attempt.hot == hot, "incorrect VM readiness");
        let reply = attempt.execute(&input, Offline).await;
        match &case.expect {
            Expectation::Handoff(name) => {
                let Handoff(call) = reply
                    .err()
                    .context("missing handoff")?
                    .downcast::<Handoff>()?;
                ensure!(
                    call.name == *name && call.args.is_empty() && call.kwargs == case.args,
                    "unexpected handoff"
                );
            }
            Expectation::Result(expected) => {
                let output: Value = serde_json::from_slice(&reply?)?;
                ensure!(
                    output["status"] == "completed"
                        && output["error"].is_null()
                        && output.get("failure").is_none()
                        && output.get("result") == Some(expected),
                    "unexpected result"
                );
                let state = output.get("state").context("missing state")?;
                if let Some(previous) = first {
                    ensure!(previous == *state, "cold and hot state differ");
                }
                first = Some(state.clone());
            }
        }
    }
    Ok(match case.expect {
        Expectation::Result(_) => "verified",
        Expectation::Handoff(_) => "handoff",
    })
}

fn ms(start: Instant) -> f64 {
    start.elapsed().as_secs_f64() * 1000.
}

async fn latency(
    worker: &Worker,
    language: &str,
    digest: &str,
    index: usize,
    hot: bool,
    markers: bool,
    transport: bool,
) -> Result<()> {
    let start = Instant::now();
    if transport {
        worker.install(digest).await?;
        println!(
            "{}",
            json!({"name":language,"run":index,"installed":ms(start)})
        );
        return Ok(());
    }
    if hot {
        worker.warm(digest).await?;
    }
    let measure = Instant::now();
    let attempt = worker.reserve(digest, false).await?;
    let assigned = Instant::now();
    let refill = measure.duration_since(start).as_secs_f64() * 1000.;
    let reserve = assigned.duration_since(measure).as_secs_f64() * 1000.;
    ensure!(
        attempt.hot == hot,
        "{language} run {index}: expected hot={hot}, got hot={} (refill={refill:.3} ms, reserve={reserve:.3} ms)",
        attempt.hot
    );
    let payload =
        serde_json::to_vec(&json!({"args":{"x":index},"state":{},"metadata":{},"env":{}}))?;
    let mut events = Vec::new();
    let raw = attempt
        .execute(
            &payload,
            Markers {
                events: &mut events,
                assigned,
                enabled: markers,
            },
        )
        .await?;
    let total = ms(measure);
    let output: Value = serde_json::from_slice(&raw)?;
    ensure!(
        output["status"] == "completed"
            && output["result"] == json!({"ok":index+1})
            && output["state"] == json!({"x":index+1})
            && events.len() == if markers { 2 } else { 0 },
        "invalid {language} result"
    );
    let mut report = json!({
        "name": language, "run": index, "hot": hot, "refill": refill,
        "reserve": reserve, "frame": total - reserve, "total": total,
    });
    if markers {
        report["entry"] = json!(events[0]);
        report["turn"] = json!(events[1] - events[0]);
    }
    println!("{report}");
    Ok(())
}
async fn load(worker: Worker, digest: String, index: usize, hold: f64) -> Result<Value> {
    let start = Instant::now();
    let vm = worker.reserve(&digest, false).await?;
    let ready = ms(start);
    if hold > 0. {
        sleep(Duration::from_secs_f64(hold)).await;
    }
    let state = json!({"sequence":index});
    let input = json!({"args":{"version":if index.is_multiple_of(2){"2.5.1"}else{"3.0.0"}},"state":state,"metadata":{},"env":{}});
    let assigned = Instant::now();
    let body = vm.execute(&serde_json::to_vec(&input)?, ()).await?;
    let answer: Value = serde_json::from_slice(&body)?;
    ensure!(
        answer["state"] == state
            && answer["ok"] == index.is_multiple_of(2)
            && answer["routes"] == 0
            && answer["writable"] == false
            && answer["source"] == false,
        "invalid isolated result"
    );
    Ok(
        json!({"run":index,"boot":answer["boot"],"reserve":ready,"assigned":ms(assigned),"total":ms(start)}),
    )
}
#[tokio::main]
async fn main() -> Result<()> {
    ensure!(
        std::env::var("TESTING").is_ok_and(|x| x == "true"),
        "requires local test settings"
    );
    let plan: Plan = serde_json::from_reader(io::stdin())?;
    let settings = server::settings()?;
    let environments = settings.environments.clone();
    let root = settings.programs.clone();
    let engine = Engine::new(settings)?;
    match plan {
        Plan::Replay { cases } => {
            let company = std::env::var("REPLAY_COMPANY")?;
            let snapshot = root.with_file_name("registry.jsonl");
            let arch = match std::env::consts::ARCH {
                "x86_64" => "amd64",
                "aarch64" => "arm64",
                _ => anyhow::bail!("unsupported VM architecture"),
            };
            let records = registry::verified(&snapshot, arch, &oci::audit(&root, arch)?)?;
            ensure!(
                records
                    .values()
                    .all(|p| p.company_id == company && p.is_function),
                "expected one company's SDK publications"
            );
            ensure!(cases.keys().eq(records.keys()), "incomplete replay cases");
            let worker = engine.worker(&company, 30)?;
            let mut failures = 0;
            for (index, (id, record)) in records.iter().enumerate() {
                let start = Instant::now();
                let outcome = timeout(
                    Duration::from_secs(75),
                    replay(&worker, &record.manifest_digest, &cases[id]),
                )
                .await;
                let status = match outcome {
                    Ok(Ok(status)) => status,
                    Ok(Err(_)) => "failed",
                    Err(_) => "timeout",
                };
                failures += usize::from(!matches!(outcome, Ok(Ok(_))));
                println!(
                    "{}",
                    json!({"publication":index+1,"status":status,"ms":ms(start)})
                );
            }
            ensure!(failures == 0, "{failures} publications failed replay");
        }
        Plan::Latency {
            requests,
            count,
            hot,
            markers,
            transport,
        } => {
            ensure!(
                count > 0 && !requests.is_empty() && !(markers && transport),
                "invalid run"
            );
            for request in requests {
                let language = request.language.clone();
                let company = request.context["company_id"]
                    .as_str()
                    .context("company id required")?;
                let worker = engine.worker(company, 120)?;
                engine.authorize(&request.context)?;
                let actor = request.context.clone();
                let record = engine
                    .build(&actor, language.clone(), true, move || request.project())
                    .await?;
                for index in 0..count {
                    timeout(
                        Duration::from_secs(125),
                        latency(
                            &worker,
                            &language,
                            &record.manifest_digest,
                            index,
                            hot,
                            markers,
                            transport,
                        ),
                    )
                    .await??;
                }
            }
        }
        Plan::Load {
            count,
            clients,
            hold,
        } => {
            ensure!(
                !clients.is_empty() && (0.0..=30.0).contains(&hold),
                "invalid load"
            );
            let worker = engine.worker("local", 240)?;
            // Package the reference project's single output before timing reservations.
            let mut recipe: toml::Table = toml::from_str(include_str!(
                "../../../docs/research/sandbox/programs/python/sandbox.toml"
            ))?;
            recipe.remove("build");
            let files = sandbox::store::Files::from([
                (
                    "sandbox.toml".into(),
                    toml::to_string(&recipe)?.into_bytes(),
                ),
                (
                    "program.py".into(),
                    include_bytes!("../../../docs/research/sandbox/programs/python/main.py")
                        .to_vec(),
                ),
            ]);
            let project =
                sandbox::build::Plan::new(environments, "local".into(), "python", files, false)?;
            let digest = project
                .deploy(
                    &worker,
                    &sandbox::meter::Meter {
                        engine: &engine,
                        actor: &json!({"company_id": "local"}),
                    },
                )
                .await?
                .manifest_digest;
            eprintln!("load fixture {digest}");
            let mut seen = HashSet::new();
            for size in clients {
                ensure!((1..=count.min(256)).contains(&size), "invalid concurrency");
                let mut running = JoinSet::new();
                let mut next = 0;
                while next < count || !running.is_empty() {
                    while next < count && running.len() < size {
                        running.spawn(timeout(
                            Duration::from_secs(245),
                            load(worker.clone(), digest.clone(), next, hold),
                        ));
                        next += 1;
                    }
                    let mut result = running.join_next().await.context("missing task")????;
                    let boot = result["boot"]
                        .as_str()
                        .filter(|b| !b.is_empty())
                        .context("missing boot id")?;
                    ensure!(seen.insert(boot.to_owned()), "reused boot id");
                    result["clients"] = json!(size);
                    println!("{result}");
                }
            }
        }
    }
    Ok(())
}

struct Markers<'a> {
    events: &'a mut Vec<f64>,
    assigned: Instant,
    enabled: bool,
}
impl sandbox::node::Channel for Markers<'_> {
    async fn invoke(&mut self, body: Vec<u8>) -> Result<Vec<u8>> {
        let call: Invocation = serde_json::from_slice(&body)?;
        ensure!(
            self.enabled
                && ["probe.enter", "probe.leave"].get(self.events.len())
                    == Some(&call.name.as_str()),
            "unexpected probe message"
        );
        self.events.push(ms(self.assigned));
        Ok(br#"{"status":"ok","result":null,"state":null}"#.to_vec())
    }
}
