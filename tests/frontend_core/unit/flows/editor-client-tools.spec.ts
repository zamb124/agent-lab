import { describe, expect, it } from 'vitest';
import { browserEditorTools } from '../../../../apps/flows/ui/components/editor/browser-editor-tools.js';

function interruptOf(calls: Array<{ name: string; arguments?: Record<string, unknown> }>) {
    return {
        kind: 'client_tools' as const,
        question: 'q',
        phase: 'executing' as const,
        device: null,
        deadlineAt: null,
        calls: calls.map((call, index) => ({
            tool_call_id: `tc-${index}`,
            name: call.name,
            arguments: call.arguments ?? {},
            node_id: 'node',
        })),
    };
}

describe('browser editor tool waves', () => {
    const handler = browserEditorTools(() => ['read', 'fail'], (call, task) => {
        if (call.name === 'fail') throw new Error('selection changed');
        return { tool_call_id: call.tool_call_id, outcome: 'ok', output: String(task) };
    });
    it('isolates failed calls and rejects tools outside the active editor', async () => {
        const wave = interruptOf([{ name: 'local_command' }, { name: 'fail' }, { name: 'read' }]);
        const results = await handler.execute(wave, null, 'turn');
        expect(results).toMatchObject([
            { tool_call_id: 'tc-0', outcome: 'error' },
            { tool_call_id: 'tc-1', outcome: 'error', output: 'selection changed' },
            { tool_call_id: 'tc-2', outcome: 'ok', output: 'turn' },
        ]);
    });

    it('returns a cancellation for every call after a deadline, abort or close', async () => {
        const wave = interruptOf([{ name: 'read' }, { name: 'fail' }]);
        for (const result of [
            await handler.execute({ ...wave, phase: 'closing' }, null),
            await handler.execute({ ...wave, deadlineAt: '2020-01-01T00:00:00Z' }, null),
            await handler.execute(wave, null, 'task', undefined, AbortSignal.abort()),
        ]) {
            expect(result.map(item => item.outcome)).toEqual(['cancelled', 'cancelled']);
        }
    });
});
