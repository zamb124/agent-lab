import { isPlainRecord } from '@platform/lib/events/payload.js';

export function traceRoots(data: unknown): unknown[] {
    if (Array.isArray(data)) return data;
    return isPlainRecord(data) && Array.isArray(data.spans) ? data.spans : [];
}

function traceIdOf(span: unknown): string {
    return isPlainRecord(span) && typeof span.trace_id === 'string' ? span.trace_id : '';
}

/** The task attribute can be on a nested span. Never substitute the newest reply in the session. */
export function taskTrace(taskId: string, byTask: unknown, bySession: unknown) {
    // Operations retain their last result while another response is loading.
    const direct = isPlainRecord(byTask) && byTask.task_id === taskId ? traceRoots(byTask) : [];
    const roots = direct.length ? direct : traceRoots(bySession);
    const stack = [...roots];
    while (stack.length) {
        const span = stack.pop();
        if (!isPlainRecord(span)) continue;
        const traceId = traceIdOf(span);
        if (span.task_id === taskId && traceId) {
            return { traceId, roots: direct.length ? direct : roots.filter(root => traceIdOf(root) === traceId) };
        }
        if (Array.isArray(span.children)) {
            for (const child of span.children) stack.push(child);
        }
    }
    return { traceId: traceIdOf(direct[0]), roots: direct };
}
