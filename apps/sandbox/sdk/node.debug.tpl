let stepPlan = {depth: 64, breakpoints: []};
globalThis.linnexDebugLine = (line, values) => {
    const breakpoint = stepPlan.breakpoints.includes(line);
    if (!stepPlan.depth && !breakpoint) return;
    const stack = new Error().stack.split("\n").slice(2).filter(row => /\/user\.m[jt]s:/.test(row))
        .map(row => row.trim().split(" (")[0].slice(3));
    if (stack.length > stepPlan.depth && !breakpoint) return;
    const snapshot = (value, depth) => {
        if (typeof value === "string") return value.slice(0, 256);
        if (value == null || typeof value !== "object") return typeof value === "bigint" ? String(value) : value;
        if (!depth) return "…";
        return Object.fromEntries(Object.keys(value).slice(0, 12).map(key => [
            key, snapshot(Object.getOwnPropertyDescriptor(value, key)?.value, depth - 1)
        ]));
    };
    stepPlan = exchange("debug.line", {line, stack, variables: snapshot(values, 3)});
};
