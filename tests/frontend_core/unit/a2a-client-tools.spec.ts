/** Проводной контракт клиента Linnex Agent: результаты локальных инструментов и метаданные хода. */

import { describe, expect, it } from 'vitest';
import { buildClientToolResultsMessage, buildSendMessageBody, buildUserMessage } from '@platform/lib/a2a/a2a-codec.js';
import { CLIENT_TOOL_RESULTS_MEDIA_TYPE, type ClientToolResultsMessage } from '@platform/lib/a2a/contract.gen.js';

function resultsPayload(message: ReturnType<typeof buildClientToolResultsMessage>): ClientToolResultsMessage {
    const part = message.parts[0];
    if (part === undefined || !('data' in part)) throw new Error('data part expected');
    return part.data as ClientToolResultsMessage;
}

describe('buildClientToolResultsMessage', () => {
    it('builds single data part with typed outcomes', () => {
        const lease = { device_name: 'Mac', task_id: 'task-1', lease_id: 'first' };
        const message = buildClientToolResultsMessage({
            lease, contextId: 'ctx-1',
            taskId: 'task-1',
            results: [
                { tool_call_id: 'c1', outcome: 'ok', output: 'out-1' },
                { tool_call_id: 'c2', outcome: 'error', output: 'boom' },
                { tool_call_id: 'c3', outcome: 'rejected' },
            ],
        });
        expect(resultsPayload(message).lease).toEqual(lease);
        expect(message.role).toBe('ROLE_USER');
        expect(message.contextId).toBe('ctx-1');
        expect(message.taskId).toBe('task-1');
        expect(message.parts).toHaveLength(1);
        expect(message.parts[0]?.mediaType).toBe(CLIENT_TOOL_RESULTS_MEDIA_TYPE);
        expect(resultsPayload(message).results.map((item) => item.outcome)).toEqual(['ok', 'error', 'rejected']);
    });

    it('carries file refs of ok results', () => {
        const message = buildClientToolResultsMessage({
            results: [{
                tool_call_id: 'c1',
                outcome: 'ok',
                output: 'uploaded',
                files: [{ file_id: 'f-1', original_name: 'doc.pdf', content_type: 'application/pdf', file_size: 3 }],
            }],
        });
        expect(resultsPayload(message).results[0]?.files?.[0]?.file_id).toBe('f-1');
    });

    it('rejects empty results', () => {
        expect(() => buildClientToolResultsMessage({ results: [] })).toThrow(/at least one/);
    });

    it('rejects duplicate tool_call_id', () => {
        expect(() => buildClientToolResultsMessage({
            results: [
                { tool_call_id: 'c1', outcome: 'ok', output: 'a' },
                { tool_call_id: 'c1', outcome: 'ok', output: 'b' },
            ],
        })).toThrow(/duplicate/);
    });

    it('rejects missing tool_call_id', () => {
        expect(() => buildClientToolResultsMessage({
            results: [{ tool_call_id: '', outcome: 'cancelled' }],
        })).toThrow(/tool_call_id/);
    });

    it('omits contextId/taskId when empty and never emits a text part', () => {
        const message = buildClientToolResultsMessage({ results: [{ tool_call_id: 'c', outcome: 'ok', output: 'x' }] });
        expect(message.contextId).toBeUndefined();
        expect(message.taskId).toBeUndefined();
        for (const part of message.parts) expect('text' in part).toBe(false);
    });
});

describe('buildSendMessageBody turn metadata', () => {
    it('puts llm_selection and device_name into params.metadata', () => {
        const body = buildSendMessageBody(buildUserMessage({ text: 'hi' }), {
            llmSelection: { provider: 'openai', model: 'gpt-x' },
            deviceName: 'Linnex Agent · macos · box',
        });
        expect(body.params.metadata).toEqual({
            llm_selection: { provider: 'openai', model: 'gpt-x' },
            device_name: 'Linnex Agent · macos · box',
        });
    });

    it('omits metadata without selection and executor', () => {
        const body = buildSendMessageBody(buildUserMessage({ text: 'hi' }));
        expect(body.params.metadata).toBeUndefined();
    });

    it('rejects blank device_name', () => {
        expect(() => buildSendMessageBody(buildUserMessage({ text: 'hi' }), { deviceName: ' ' })).toThrow(/device_name/);
    });
});
