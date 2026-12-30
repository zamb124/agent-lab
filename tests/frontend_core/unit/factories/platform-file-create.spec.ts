import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import {
    createPlatformFileCreateOp,
    platformFileCreateOp,
} from '@platform/lib/events/factories/platform-file-create.js';
import { buildCtx, testEvent } from '../../helpers/bus-fixtures.js';
import { resetFactories } from '../../helpers/factory-fixtures.js';

beforeEach(() => {
    resetFactories();
});

afterEach(() => {
    resetFactories();
});

describe('createPlatformFileCreateOp', () => {
    it('дефолтное имя platform/file_create', () => {
        expect(platformFileCreateOp.name).toBe('platform/file_create');
        expect(platformFileCreateOp.transport).toBe('http');
    });

    it('кастомное имя', () => {
        const op = createPlatformFileCreateOp({ name: 'svc/file_upload' });
        expect(op.name).toBe('svc/file_upload');
    });

    it('retains the upload spec but never the original, its name or callbacks in the bus state', () => {
        const payload = {
            spec: '{"kind":"sync"}', officeDocument: {file_id: 'doc-1', original_name: 'private.png'},
            signal: new AbortController().signal, onProgress: () => undefined,
        };
        const event = testEvent(platformFileCreateOp.events.REQUESTED, payload);
        const state = platformFileCreateOp.reducer(platformFileCreateOp.slice.initial, event);
        expect(state.lastRequest).toEqual({payload: {spec: payload.spec}});
    });

    it('rejects ambiguous or unsafe document selections before initiating network access', async () => {
        const officeDocument = {file_id: 'doc-1', original_name: 'photo.png'};
        const spec = '{}';
        const file = new File([], 'photo.png');
        for (const [payload, error] of [
            [{spec, file, officeDocument}, /ambiguous source/],
            [{spec, officeDocument: {...officeDocument, file_id: '../outside'}}, /payload.file/],
            [{spec, officeDocument: {...officeDocument, original_name: ' '}}, /payload.file/],
            [{spec, file, signal: true}, /AbortSignal/],
            [{spec, file, onProgress: 'event'}, /onProgress/],
            [{spec, file, onProgress: () => undefined, namespace: ' '}, /namespace/],
        ] as const) {
            await expect(platformFileCreateOp.effect(testEvent(platformFileCreateOp.events.REQUESTED, payload), buildCtx()))
                .rejects.toThrow(error);
        }
    });

    it('request без File — throw', async () => {
        await expect(platformFileCreateOp.effect(
            {
                type: platformFileCreateOp.events.REQUESTED,
                payload: { spec: '{}' },
                id: 'r1',
                meta: { ts: 0, source: 'local', causation_id: null, correlation_id: null, trace_id: null },
            },
            buildCtx(),
        )).rejects.toThrow(/payload.file \(File\) required/);
    });

    it('request без spec — throw', async () => {
        const file = new File([new Uint8Array([1])], 'a.txt', { type: 'text/plain' });
        await expect(platformFileCreateOp.effect(
            {
                type: platformFileCreateOp.events.REQUESTED,
                payload: { file, spec: '' },
                id: 'r2',
                meta: { ts: 0, source: 'local', causation_id: null, correlation_id: null, trace_id: null },
            },
            buildCtx(),
        )).rejects.toThrow(/payload.spec \(JSON FileCreateSpec\) required/);
    });
});
