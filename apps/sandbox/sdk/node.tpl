import { findSourceMap } from "node:module";
import { types as debugTypes } from "node:util";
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

// No parsing of user-controlled stack text. The hook lives only for the synchronous read.
const userURL = new URL("./FLOW_USER_MODULE", import.meta.url).href;
Error.stackTraceLimit = 72;
const getStack = Object.getOwnPropertyDescriptor(new Error(), "stack")?.get;
function sites(error) {
    if (!debugTypes.isNativeError(error) || debugTypes.isProxy(error)) return [];
    const previous = Object.getOwnPropertyDescriptor(Error, "prepareStackTrace");
    let captured = [];
    try {
        Object.defineProperty(Error, "prepareStackTrace", {configurable:true, value:(current, frames) => {
            if (current === error) captured = frames;
            return "";
        }});
        if (getStack) getStack.call(error);
        else if (!Object.getOwnPropertyDescriptor(error, "stack")?.get) void error.stack;
    } catch { return []; }
    finally {
        if (previous) Object.defineProperty(Error, "prepareStackTrace", previous);
        else delete Error.prepareStackTrace;
    }
    return captured;
}

function sourceFrame(site) {
    const file = site.getFileName();
    const name = (site.getFunctionName() || "<module>").slice(0,128);
    if (file !== userURL) return {function:name,external:true};
    const line = site.getLineNumber(), column = site.getColumnNumber();
    if (!line || !column) return {function:name};
    if (file.endsWith(".mts")) {
        const pos = findSourceMap(file)?.findEntry(line - 1,column - 1);
        if (pos?.originalSource !== file || !Number.isInteger(pos.originalLine)
            || !Number.isInteger(pos.originalColumn)) return {function:name};
        return {function:name,line:pos.originalLine + 1,column:pos.originalColumn + 1};
    }
    return {function:name,line,column};
}

function report(error, seen = new Set()) {
    if (!debugTypes.isNativeError(error) || debugTypes.isProxy(error))
        return {message:typeof error === "string" ? error.slice(0,4096) : "Thrown value",
            exception_type:"Error",kind:"thrown_value",frames:[]};
    seen.add(error);
    const data = key => Object.getOwnPropertyDescriptor(error,key)?.value;
    const message = data("message");
    const proto = Object.getPrototypeOf(error);
    const name = data("name") ?? (proto && !debugTypes.isProxy(proto) ? Object.getOwnPropertyDescriptor(proto,"name")?.value : undefined);
    const frames = sites(error);
    const boundary = frames.findIndex(f => f.getFileName() === import.meta.url);
    if (boundary >= 0) frames.length = boundary;
    const cause = data("cause");
    const include = cause !== undefined && !seen.has(cause) && seen.size < 5;
    return {kind:"exception",message:typeof message==="string" ? message.slice(0,4096) : "",
        exception_type:typeof name==="string" && name ? name.slice(0,128) : "Error",
        frames:frames.slice(0,65).map(sourceFrame), causes:include ? [report(cause,seen)] : [],
        truncated:cause!==undefined && !include};
}

writeSync(send, "ready\n");
const { args, state } = JSON.parse(readFileSync(0, "utf8"));
globalThis.variables = state.variables ?? {};

export async function execute(invokeProgram) {
    const value = await invokeProgram(args, state);
    frame({status: "completed", state, state_returned: value === state,
           result: value === state ? null : value}, "result ");
}

export function failed(error) {
    if (!(error instanceof Interrupt || error instanceof FlowInterrupt)) {
        frame({failure:report(error)}, "result ");
        return;
    }
    const interrupt = error instanceof FlowInterrupt
        ? {kind: error.body.kind ?? "user_message", body: error.body} : error.body;
    frame({status: "interrupted", interrupt, state}, "result ");
}
