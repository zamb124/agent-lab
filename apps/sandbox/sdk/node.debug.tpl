import { types as debugTypes } from "node:util";

let stepPlan = {depth: 64, breakpoints: []};
globalThis.linnexDebugLine = (line, values, ...pending) => {
    const breakpoint = stepPlan.breakpoints.includes(line);
    if (!stepPlan.depth && !breakpoint) return;
    const stack = new Error().stack.split("\n").slice(2).filter(row => /\/user\.m[jt]s:/.test(row))
        .map(row => row.trim().split(" (")[0].slice(3));
    if (stack.length > stepPlan.depth && !breakpoint) return;
    let remaining = FLOW_DEBUG_NODES;
    const snapshot = (value, depth = 0) => {
        remaining--;
        const type = typeof value;
        if (value === undefined) return ["undefined", null, "undefined"];
        if (value === null) return ["null", null];
        if (type === "string") {
            let end = value.length;
            if (end > FLOW_DEBUG_TEXT) {
                end = 0;
                let count = 0;
                for (const char of value) {
                    if (count++ === FLOW_DEBUG_TEXT) break;
                    end += char.length;
                }
            }
            return [type, value.slice(0, end).toWellFormed(), end < value.length ? "partial" : "value", value.length];
        }
        if (type === "bigint" || (type === "number" && !Number.isFinite(value))) return [type, String(value), "numeric"];
        if (type === "number" || type === "boolean") return [type, value];
        if (type !== "object" || debugTypes.isProxy(value)) return [type, null, "unavailable"];
        if (debugTypes.isMap(value) || debugTypes.isSet(value)) {
            const map = debugTypes.isMap(value);
            const proto = map ? Map.prototype : Set.prototype;
            const count = Object.getOwnPropertyDescriptor(proto, "size").get.call(value);
            const data = map ? Object.create(null) : [];
            let visited = 0, saved = 0;
            for (const [key, item] of proto.entries.call(value)) {
                if (depth >= FLOW_DEBUG_DEPTH || remaining <= 0 || visited++ >= FLOW_DEBUG_WIDTH) break;
                if (map && (typeof key !== "string" || key.length > FLOW_DEBUG_KEY)) continue;
                data[map ? key : saved] = snapshot(item, depth + 1);
                saved++;
            }
            return [map ? "Map" : "Set", data, saved < count ? "partial" : "value", count];
        }
        const array = Array.isArray(value);
        const keys = array ? null : Object.keys(value);
        const count = array ? value.length : keys.length;
        const data = array ? [] : Object.create(null);
        let size = 0;
        for (let i = 0; depth < FLOW_DEBUG_DEPTH && remaining > 0 && i < Math.min(count, FLOW_DEBUG_WIDTH); i++) {
            const key = array ? i : keys[i];
            if (!array && key.length > FLOW_DEBUG_KEY) continue;
            const d = Object.getOwnPropertyDescriptor(value, key);
            data[key] = d && Object.hasOwn(d, "value") ? snapshot(d.value, depth + 1) : ["", null, "unavailable"];
            size++;
        }
        return [array ? "Array" : "object", data, size < count ? "partial" : "value", count];
    };
    const variables = Object.create(null);
    for (const [k,v] of Object.entries(values)) variables[k] = snapshot(v);
    for (const k of pending) variables[k] = ["", null, "unassigned"];
    stepPlan = exchange("debug.line", {line, stack, variables});
};
