/** Проводной контракт client-tool-results на стороне клиента (мост desktop). */

import { describe, expect, it } from 'vitest';
import {
    buildClientToolResultsMessage,
} from '@platform/lib/a2a/a2a-codec.js';
import { CLIENT_TOOL_RESULTS_MEDIA_TYPE } from '@platform/lib/a2a/constants.js';

describe('buildClientToolResultsMessage', () => {
    it('builds single data part with batch results', () => {
        const message = buildClientToolResultsMessage({
            contextId: 'ctx-1',
            taskId: 'task-1',
            results: [
                { tool_call_id: 'c1', content: 'out-1' },
                { tool_call_id: 'c2', content: 'err', is_error: true },
            ],
        });
        expect(message.role).toBe('ROLE_USER');
        expect(message.contextId).toBe('ctx-1');
        expect(message.taskId).toBe('task-1');
        expect(message.parts).toHaveLength(1);
        const part = message.parts[0] as { data?: { results?: unknown[] }; mediaType?: string };
        expect(part.mediaType).toBe(CLIENT_TOOL_RESULTS_MEDIA_TYPE);
        expect(part.data?.results).toHaveLength(2);
        const results = part.data?.results as { tool_call_id: string; is_error: boolean }[];
        expect(results[0]!.tool_call_id).toBe('c1');
        expect(results[0]!.is_error).toBe(false);
        expect(results[1]!.is_error).toBe(true);
    });

    it('carries file refs in results', () => {
        const message = buildClientToolResultsMessage({
            results: [{
                tool_call_id: 'c1',
                content: 'uploaded',
                files: [{ file_id: 'f-1', original_name: 'doc.pdf', content_type: 'application/pdf' }],
            }],
        });
        const part = message.parts[0] as { data: { results: { files: { file_id: string }[] }[] } };
        expect(part.data.results[0]!.files[0]!.file_id).toBe('f-1');
    });

    it('rejects empty results', () => {
        expect(() => buildClientToolResultsMessage({ results: [] })).toThrow(/at least one/);
    });

    it('rejects duplicate tool_call_id', () => {
        expect(() => buildClientToolResultsMessage({
            results: [
                { tool_call_id: 'c1', content: 'a' },
                { tool_call_id: 'c1', content: 'b' },
            ],
        })).toThrow(/duplicate/);
    });

    it('rejects missing tool_call_id', () => {
        expect(() => buildClientToolResultsMessage({
            results: [{ tool_call_id: '', content: 'a' }],
        })).toThrow(/tool_call_id/);
    });

    it('rejects non-string content', () => {
        expect(() => buildClientToolResultsMessage({
            results: [{ tool_call_id: 'c1', content: 42 as unknown as string }],
        })).toThrow(/content/);
    });

    it('omits contextId/taskId when empty', () => {
        const message = buildClientToolResultsMessage({ results: [{ tool_call_id: 'c', content: 'x' }] });
        expect(message.contextId).toBeUndefined();
        expect(message.taskId).toBeUndefined();
    });

    it('no text part is ever emitted', () => {
        const message = buildClientToolResultsMessage({ results: [{ tool_call_id: 'c', content: 'x' }] });
        for (const part of message.parts) {
            expect('text' in part).toBe(false);
        }
    });
});
