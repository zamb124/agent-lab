import http, { type K6Response } from "k6/http";
import { check, sleep } from "k6";
import { Counter, Trend } from "k6/metrics";
import exec from "k6/execution";
import { htmlSummary, markdownSummary, type K6Summary } from "../lib/report.js";

const startedTasks = new Counter("stress_a2a_started");
const completedTasks = new Counter("stress_a2a_completed");
const submitMs = new Trend("stress_a2a_submit_ms", true);
const pollMs = new Trend("stress_a2a_poll_ms", true);
const taskTotalMs = new Trend("stress_a2a_task_total_ms", true);
const submitFailed = new Counter("stress_a2a_submit_failed");
const taskFailed = new Counter("stress_a2a_task_failed");
const pollTimeout = new Counter("stress_a2a_poll_timeout");

const BASE_URL = (__ENV.STRESS_URL || "http://localhost:8001").replace(/\/+$/, "");
const TOKEN = __ENV.TOKEN || __ENV.STRESS_TOKEN || "";
const USE_MOCK = (__ENV.STRESS_USE_MOCK || "true").toLowerCase() !== "false";
const MAX_POLLS = Number.parseInt(__ENV.STRESS_MAX_POLLS || "120", 10);
const POLL_SLEEP_S = Number.parseFloat(__ENV.STRESS_POLL_SLEEP || "0.5");
const PROFILE = __ENV.STRESS_PROFILE || "local";
const RATE = Number.parseInt(__ENV.STRESS_RATE || "5", 10);
const DURATION = __ENV.STRESS_DURATION || "2m";
const PRE_ALLOCATED_VUS = Number.parseInt(__ENV.STRESS_PRE_ALLOCATED_VUS || "20", 10);
const MAX_VUS = Number.parseInt(__ENV.STRESS_MAX_VUS || "100", 10);

export const options = {
  scenarios: {
    a2a_async: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: PRE_ALLOCATED_VUS,
      maxVUs: MAX_VUS,
    },
  },
  thresholds: {
    stress_a2a_completed: ["count>0"],
    dropped_iterations: ["count==0"],
    http_req_failed: ["rate<0.05"],
    stress_a2a_submit_failed: ["count==0"],
    stress_a2a_task_failed: ["count==0"],
    stress_a2a_poll_timeout: ["count==0"],
    stress_a2a_submit_ms: ["p(95)<1000"],
    stress_a2a_poll_ms: ["p(95)<1000"],
    stress_a2a_task_total_ms: ["p(95)<30000"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max"],
  tags: {
    service: "flows",
    profile: PROFILE,
  },
};

interface StressCase {
  flowId: string;
  branch: string;
  text: string;
  mock: Record<string, any>;
  expectedStates: string[];
}

// Mock задаётся per-node (по node_id графа), потому что в одном run могут
// исполняться разные llm-ноды и каждой нужны свои ответы. Значение для любой
// сущности — список (FIFO), даже если ответ один. Code-ноды (classifier,
// formatter, greeting_node) не мокаются — исполняются в изолированных гостях Kata.
const CASES: StressCase[] = [
  {
    flowId: "example_graph",
    branch: "default",
    text: "привет, проверь графовый маршрут",
    mock: {},
    expectedStates: ["TASK_STATE_COMPLETED"],
  },
  {
    flowId: "example_graph",
    branch: "fast_track",
    text: "заказ 1042: нужен статус",
    mock: {
      nodes: {
        order_processor: [{ type: "text", content: "Заказ 1042 принят в обработку" }],
      },
    },
    expectedStates: ["TASK_STATE_COMPLETED"],
  },
  {
    flowId: "example_graph",
    branch: "orders_only",
    text: "жалоба на доставку",
    mock: {
      nodes: {
        general_processor: [{ type: "text", content: "Жалоба зарегистрирована" }],
      },
    },
    expectedStates: ["TASK_STATE_COMPLETED"],
  },
  {
    flowId: "example_react",
    branch: "default",
    text: "Привет! Ответь коротко для нагрузочного теста.",
    mock: {
      nodes: {
        main: [{ type: "text", content: "Привет! Stress response ready." }],
      },
    },
    expectedStates: ["TASK_STATE_COMPLETED"],
  },
  {
    flowId: "example_react",
    branch: "direct_mode",
    text: "Собери короткую справку через subflow.",
    mock: {
      nodes: {
        direct_subflow: [{ type: "text", content: "Subflow stress response ready." }],
      },
    },
    expectedStates: ["TASK_STATE_COMPLETED"],
  },
];

function headers(): Record<string, string> {
  const result: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
    "A2A-Version": "1.0",
    "X-Company-Id": __ENV.STRESS_COMPANY_ID || "system",
  };
  if (TOKEN) result.Authorization = `Bearer ${TOKEN}`;
  return result;
}

function uuid(prefix: string): string {
  return `${prefix}-${PROFILE}-${Date.now()}-${exec.vu.idInTest}-${exec.scenario.iterationInTest}`;
}

// Interrupted VUs never reach the end of an iteration. Count both edges,
// using only fixed case ids, so an unfinished task remains visible by branch.
const cases = CASES.map((scenario) => {
  const key = scenario.flowId + "__" + scenario.branch;
  return {
    ...scenario,
    key,
    started: new Counter("stress_started__" + key),
    completed: new Counter("stress_completed__" + key),
    submitError: new Counter("stress_submit_error__" + key),
    unexpectedState: new Counter("stress_unexpected_state__" + key),
    timeout: new Counter("stress_timeout__" + key),
  };
});

function caseForIteration() {
  const testCase = cases[exec.scenario.iterationInTest % cases.length];
  if (!testCase) throw new Error("stress case index out of range");
  return testCase;
}

interface TaskMetadata {
  branch: string;
  variables: Record<string, string>;
  __mock__?: Record<string, unknown>;
}

function metadata(testCase: StressCase): TaskMetadata {
  const data: TaskMetadata = {
    branch: testCase.branch,
    variables: {
      company_name: "Stress Lab",
      support_contacts: "stress@local",
      max_response_length: "320",
    },
  };
  if (USE_MOCK) {
    const caseMock = testCase.mock || {};
    data.__mock__ = {
      enabled: true,
      permission_groups: ["admin", "developers"],
      tools: caseMock.tools || {},
      nodes: caseMock.nodes || {},
      flows: caseMock.flows || {},
      llm: caseMock.llm || [],
    };
  }
  return data;
}

function rpc(flowId: string, method: string, params: Record<string, unknown>, tags: Record<string, string>): K6Response {
  return http.post(
    `${BASE_URL}/flows/api/v1/${flowId}`,
    JSON.stringify({
      jsonrpc: "2.0",
      id: uuid("rpc"),
      method,
      params,
    }),
    { headers: headers(), tags },
  );
}

function submitTask(testCase: StressCase, taskId: string, contextId: string): K6Response {
  const res = rpc(
    testCase.flowId,
    "SendMessage",
    {
      message: {
        messageId: uuid("msg"),
        taskId,
        contextId,
        role: "ROLE_USER",
        parts: [{ text: testCase.text }],
      },
      configuration: { returnImmediately: true },
      metadata: metadata(testCase),
    },
    {
      endpoint: "a2a.SendMessage",
      flow_id: testCase.flowId,
      branch: testCase.branch,
    },
  );
  submitMs.add(res.timings.duration, { flow_id: testCase.flowId, branch: testCase.branch });
  const ok = check(res, {
    "SendMessage HTTP 200": (r) => r.status === 200,
    "SendMessage JSON-RPC result": (r) => r.status === 200 && Boolean(r.json("result.task.id")),
    "SendMessage async state": (r) =>
      r.status === 200 && ["TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"].includes(r.json("result.task.status.state")),
  });
  if (!ok) submitFailed.add(1, { flow_id: testCase.flowId, branch: testCase.branch });
  return res;
}

interface TaskResult {
  state: string;
  res: K6Response | null;
}

function getTask(testCase: StressCase, taskId: string, started: number): TaskResult {
  for (let i = 0; i < MAX_POLLS; i += 1) {
    const res = rpc(
      testCase.flowId,
      "GetTask",
      { id: taskId },
      {
        endpoint: "a2a.GetTask",
        flow_id: testCase.flowId,
        branch: testCase.branch,
      },
    );
    pollMs.add(res.timings.duration, { flow_id: testCase.flowId, branch: testCase.branch });
    if (res.status === 200 && res.json("result.status.state")) {
      const state = res.json("result.status.state") as string;
      if (
        [
          "TASK_STATE_COMPLETED",
          "TASK_STATE_INPUT_REQUIRED",
          "TASK_STATE_FAILED",
          "TASK_STATE_CANCELED",
          "TASK_STATE_REJECTED",
        ].includes(state)
      ) {
        taskTotalMs.add(Date.now() - started, { flow_id: testCase.flowId, branch: testCase.branch, final_state: state });
        return { state, res };
      }
    }
    sleep(POLL_SLEEP_S);
  }
  pollTimeout.add(1, { flow_id: testCase.flowId, branch: testCase.branch });
  return { state: "timeout", res: null };
}

export default function runFlowsStress(): void {
  const testCase = caseForIteration();
  startedTasks.add(1);
  testCase.started.add(1);
  const taskId = uuid("task");
  const contextId = uuid("ctx");
  const started = Date.now();
  const submitted = submitTask(testCase, taskId, contextId);
  if (submitted.status !== 200 || !submitted.json("result.task.id")) {
    testCase.submitError.add(1);
    return;
  }

  const result = getTask(testCase, taskId, started);
  const ok = testCase.expectedStates.includes(result.state);
  check(result, {
    "task reached expected terminal state": () => ok,
  });
  if (ok) {
    completedTasks.add(1);
    testCase.completed.add(1);
  } else {
    (result.state === "timeout" ? testCase.timeout : testCase.unexpectedState).add(1);
    taskFailed.add(1, { flow_id: testCase.flowId, branch: testCase.branch, final_state: result.state });
  }
}

export function handleSummary(data: K6Summary): Record<string, string> {
  const dir = __ENV.STRESS_RESULTS_DIR || "scripts/stress/results";
  const summary = { ...data, stress_cases: cases.map(({ key }) => key) };
  const markdown = markdownSummary(data);
  return {
    stdout: markdown,
    [`${dir}/summary.json`]: JSON.stringify(summary, null, 2),
    [`${dir}/report.md`]: markdown,
    [`${dir}/report.html`]: htmlSummary(data),
  };
}
