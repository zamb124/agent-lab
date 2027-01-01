import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import type { ClientToolsHandler } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import type { ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';
import type { ClientToolResultItem } from '@platform/lib/a2a/contract.gen.js';

export type EditorCall = ClientToolsInterruptWire['calls'][number];

function errorResult(toolCallId: string, message: string): ClientToolResultItem {
    return { tool_call_id: toolCallId, outcome: 'error', output: message };
}

export function browserEditorTools(
    names: () => readonly string[],
    run: (call: EditorCall, taskId: string | null, signal: AbortSignal) => ClientToolResultItem | Promise<ClientToolResultItem>,
): ClientToolsHandler {
    return {
        deviceName: null,
        get clientToolNames() { return names(); },
        async execute(interrupt, _projectId, taskId, _leaseId, signal) {
            const results: ClientToolResultItem[] = [];
            const deadline = interrupt.deadlineAt ? instantMilliseconds(interrupt.deadlineAt) : Infinity;
            const controller = new AbortController();
            const stop = () => controller.abort();
            if (signal?.aborted || deadline <= Date.now() || interrupt.phase === 'closing') stop();
            signal?.addEventListener('abort', stop, { once: true });
            const timer = !controller.signal.aborted && Number.isFinite(deadline)
                ? setTimeout(stop, Math.max(0, deadline - Date.now())) : undefined;
            try {
                for (const call of interrupt.calls) {
                    try {
                        if (controller.signal.aborted) {
                            results.push({ tool_call_id: call.tool_call_id, outcome: 'cancelled', output: '' });
                        } else if (!names().includes(call.name)) {
                            results.push(errorResult(call.tool_call_id, `${call.name}: not an editor tool — this browser tab cannot execute it`));
                        } else {
                            results.push(await run(call, taskId ?? null, controller.signal));
                        }
                    } catch (error) {
                        results.push(errorResult(call.tool_call_id, error instanceof Error ? error.message : String(error)));
                    }
                }
                return results;
            } finally {
                clearTimeout(timer);
                signal?.removeEventListener('abort', stop);
            }
        },
    };
}
