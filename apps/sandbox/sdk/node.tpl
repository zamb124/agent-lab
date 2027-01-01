import { readFileSync, readSync, writeSync } from "node:fs";

const send = Number(process.env.LINNEX_CALL_FD);
const receive = Number(process.env.LINNEX_REPLY_FD);
const chunk = Buffer.alloc(65536);
console.log = console.error;

FLOW_INTERRUPT_DECLARATION
globalThis.FlowInterrupt = FlowInterrupt;

class Interrupt extends Error {
    constructor(body) {
        super("interrupt");
        this.body = body;
    }
}

async function capability(name, kwargs = {}) {
    return exchange(name, kwargs);
}

function frame(value, prefix = "") {
    const request = Buffer.from(prefix + JSON.stringify(value) + "\n");
    let offset = 0;
    while (offset < request.length) {
        offset += writeSync(send, request, offset, request.length - offset);
    }
}

function exchange(name, kwargs) {
    frame({ name, kwargs, state: name === "debug.line" ? {} : state });
    const chunks = [];
    for (;;) {
        const size = readSync(receive, chunk, 0, chunk.length);
        if (!size) throw Error("Missing capability reply");
        chunks.push(Buffer.from(chunk.subarray(0, size)));
        if (chunk[size - 1] === 10) break;
    }
    const reply = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    if (reply.status === "invalid_arguments") throw new TypeError(reply.detail);
    if (reply.state !== null) {
        for (const key of Object.keys(state)) delete state[key];
        Object.defineProperties(state, Object.getOwnPropertyDescriptors(reply.state));
    }
    if (reply.status === "interrupt") throw new Interrupt(reply.interrupt);
    return reply.result;
}

globalThis.capability = capability;
for (const [root, methods] of Object.entries(SDK)) {
    const api = Object.create(null);
    for (const [method, target] of Object.entries(methods)) {
        api[method] = kwargs => capability(target, kwargs);
    }
    api.call = (method, kwargs) => capability(root === "tools" ? "tools." + method : methods[method], kwargs);
    globalThis[root] = api;
}

writeSync(send, "ready\n");
const { args, state } = JSON.parse(readFileSync(0, "utf8"));
globalThis.variables = state.variables ?? {};

export async function execute(invokeProgram) {
    try {
        const value = await invokeProgram(args, state);
        frame({status: "completed", state, state_returned: value === state,
               result: value === state ? null : value}, "result ");
    } catch (error) {
        if (!(error instanceof Interrupt || error instanceof FlowInterrupt)) {
            const failure = error instanceof Error
                ? {message: error.message || error.name, exception_type: error.name, traceback: error.stack}
                : {message: String(error) || "Error", exception_type: "Error"};
            frame({failure}, "result ");
            return;
        }
        const interrupt = error instanceof FlowInterrupt
            ? {kind: error.body.kind ?? "user_message", body: error.body} : error.body;
        frame({status: "interrupted", interrupt, state}, "result ");
    }
}
