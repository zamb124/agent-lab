import { describe, expect, it } from 'vitest';
import { prop } from '../../helpers/prop.js';

import {
    applyA2AFrame,
    createA2ATaskAccumulator,
    serializableTask,
    taskBoundary,
} from '../../../../core/frontend/static/lib/a2a/a2a-task-accumulator.js';

describe('a2a-task-accumulator', () => {
    it('appends artifact parts under a stable artifactId', () => {
        const accumulator = createA2ATaskAccumulator();
        applyA2AFrame(accumulator, {
            result: {
                artifactUpdate: {
                    taskId: 'task-1',
                    contextId: 'ctx-1',
                    append: true,
                    artifact: {
                        artifactId: 'response',
                        name: 'response',
                        parts: [{ text: 'Hello' }],
                    },
                },
            },
        });
        applyA2AFrame(accumulator, {
            result: {
                artifactUpdate: {
                    taskId: 'task-1',
                    contextId: 'ctx-1',
                    append: true,
                    lastChunk: true,
                    artifact: {
                        artifactId: 'response',
                        name: 'response',
                        parts: [{ text: ' world' }],
                    },
                },
            },
        });
        const task = accumulator.tasksById['task-1'];
        if (!task) throw new Error('task-1 required');
        expect(task.artifacts).toHaveLength(1);
        const responseParts = prop(prop(task.artifactsById.response, 'parts'), 'map');
        expect(Array.isArray(prop(task.artifactsById.response, 'parts'))
            ? (prop(task.artifactsById.response, 'parts') as Array<Record<string, unknown>>).map((part) => part.text)
            : null).toEqual(['Hello', ' world']);
        expect([...task.closedArtifactIds]).toEqual(['response']);
        expect(taskBoundary(task)).toBeNull();
    });

    it('owns incoming deltas and shares every unchanged part of a long response', () => {
        const accumulator = createA2ATaskAccumulator();
        const id = 'answer';
        const frame = (part: unknown, metadata: unknown = undefined) => ({
            result: { artifactUpdate: { taskId: 't', contextId: 'c', append: true,
                artifact: { artifactId: id, name: 'response', parts: [part], metadata } } },
        });
        const source = { data: { rows: Array.from({ length: 500 }, (_, n) => n) } };
        const metadata = { stable: { rows: [1, 2] }, nested: { first: 1 } };
        applyA2AFrame(accumulator, frame(source, metadata));
        const first = accumulator.tasksById.t!.artifactsById[id]!;
        const parts = first.parts as unknown[];
        const initial = parts[0];
        source.data.rows.length = 0;
        metadata.stable.rows.length = 0;
        for (let n = 0; n < 300; n++) applyA2AFrame(accumulator, frame({ text: String(n) }));
        applyA2AFrame(accumulator, frame({ text: 'end' }, { nested: { last: 2 } }));
        const latest = accumulator.tasksById.t!.artifactsById[id]!;
        expect(latest.parts).toHaveLength(302);
        expect(parts).toHaveLength(1);
        expect((latest.parts as unknown[])[0]).toBe(initial);
        expect(prop(prop(initial, 'data'), 'rows')).toHaveLength(500);
        expect(prop(latest.metadata, 'stable')).toBe(prop(first.metadata, 'stable'));
        expect(latest.metadata).toEqual({ stable: { rows: [1, 2] }, nested: { first: 1, last: 2 } });
        expect(prop(first.metadata, 'nested')).toEqual({ first: 1 });
    });

    it('rejects append after lastChunk closed the artifact', () => {
        const accumulator = createA2ATaskAccumulator();
        applyA2AFrame(accumulator, {
            result: {
                artifactUpdate: {
                    taskId: 'task-1',
                    contextId: 'ctx-1',
                    lastChunk: true,
                    artifact: {
                        artifactId: 'response',
                        parts: [{ text: 'done' }],
                    },
                },
            },
        });
        expect(() => applyA2AFrame(accumulator, {
            result: {
                artifactUpdate: {
                    taskId: 'task-1',
                    contextId: 'ctx-1',
                    append: true,
                    artifact: {
                        artifactId: 'response',
                        parts: [{ text: 'late' }],
                    },
                },
            },
        })).toThrow(/closed/);
    });

    it('hydrates Task snapshot and serializes closedArtifactIds', () => {
        const accumulator = createA2ATaskAccumulator();
        applyA2AFrame(accumulator, {
            result: {
                task: {
                    id: 'task-2',
                    contextId: 'ctx-2',
                    status: { state: 'TASK_STATE_COMPLETED' },
                    artifacts: [{
                        artifactId: 'response',
                        name: 'response',
                        parts: [{ text: 'ok' }],
                    }],
                },
            },
        });
        const task = accumulator.tasksById['task-2'];
        expect(taskBoundary(task)).toBe('terminal');
        const snapshot = serializableTask(task);
        if (snapshot === null) throw new Error('snapshot required');
        expect(snapshot.closedArtifactIds).toEqual([]);
        const artifacts = prop(snapshot, 'artifacts');
        if (!Array.isArray(artifacts) || artifacts.length === 0) throw new Error('artifacts required');
        const parts = prop(artifacts[0], 'parts');
        if (!Array.isArray(parts) || parts.length === 0) throw new Error('parts required');
        expect(prop(parts[0], 'text')).toBe('ok');
    });
});
