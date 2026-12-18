import { isPlainRecord } from '../events/payload.js';
import { A2aRejection, unwrapA2aStreamResult, type A2aUnwrappedFrame } from './a2a-stream.js';
import { INTERRUPTED_TASK_STATES, TERMINAL_TASK_STATES } from './constants.js';

export type A2aJsonObject = Record<string, unknown>;

export interface A2aAccumulatedTask extends A2aJsonObject {
    id: string;
    contextId: string;
    status: unknown;
    history: unknown[];
    artifacts: A2aJsonObject[];
    artifactsById: Record<string, A2aJsonObject>;
    closedArtifactIds: Set<string>;
    metadata: A2aJsonObject;
}

export interface A2aTaskAccumulator {
    tasksById: Record<string, A2aAccumulatedTask>;
    taskOrder: string[];
    eventFingerprints: Map<string, string>;
}

export interface A2aFrameResult {
    accumulator: A2aTaskAccumulator;
    changedTaskId: string | null;
    frameKind: string | null;
    message?: A2aJsonObject;
}

/** Глубокая копия JSON-значений протокола: аккумулятор не делит объекты с входящими кадрами. */
function clone<T>(value: T): T {
    if (value === null || typeof value !== 'object') return value;
    return globalThis.structuredClone(value);
}

function eventIdentity(event: A2aJsonObject): string | null {
    if (!isPlainRecord(event.metadata)) return null;
    const id = event.metadata.platformEventId;
    return typeof id === 'string' && id ? id : null;
}

function streamErrorMessage(error: unknown): string {
    if (isPlainRecord(error) && typeof error.message === 'string' && error.message.length > 0) {
        return error.message;
    }
    return 'A2A stream error';
}

function artifactIdOf(record: A2aJsonObject): string | null {
    return typeof record.artifactId === 'string' && record.artifactId ? record.artifactId : null;
}

function statusState(status: unknown): unknown {
    if (!isPlainRecord(status)) return undefined;
    return status.state;
}

function taskIdOf(kind: A2aUnwrappedFrame['frameKind'], value: A2aJsonObject): string | null {
    const id = kind === 'task' ? value.id : value.taskId;
    return typeof id === 'string' && id ? id : null;
}

function mergeMetadata(current: unknown, update: unknown): A2aJsonObject {
    if (!isPlainRecord(current)) return clone(isPlainRecord(update) ? update : {});
    if (!isPlainRecord(update)) return clone(current);
    const merged: A2aJsonObject = { ...clone(current) };
    for (const [key, value] of Object.entries(update)) {
        const existing = merged[key];
        merged[key] = (
            value && typeof value === 'object' && !Array.isArray(value)
            && existing && typeof existing === 'object' && !Array.isArray(existing)
        ) ? mergeMetadata(existing, value) : clone(value);
    }
    return merged;
}

function mergeArtifact(existing: A2aJsonObject | undefined, incoming: A2aJsonObject, append: boolean): A2aJsonObject {
    if (!existing || !append) return clone(incoming);
    if (existing.artifactId !== incoming.artifactId) {
        throw new Error('flow-ui: artifact identity changed while appending');
    }
    const existingParts = Array.isArray(existing.parts) ? existing.parts : [];
    const incomingParts = Array.isArray(incoming.parts) ? incoming.parts : [];
    return {
        ...clone(existing),
        parts: [...existingParts.map(clone), ...incomingParts.map(clone)],
        metadata: mergeMetadata(existing.metadata, incoming.metadata),
    };
}

export function createA2ATaskAccumulator(): A2aTaskAccumulator {
    return {
        tasksById: {},
        taskOrder: [],
        eventFingerprints: new Map(),
    };
}

function ensureTask(accumulator: A2aTaskAccumulator, taskId: string, contextId: string): A2aAccumulatedTask {
    const existing = accumulator.tasksById[taskId];
    if (existing) {
        if (existing.contextId !== contextId) {
            throw new Error('flow-ui: A2A event context identity changed');
        }
        return existing;
    }
    const task: A2aAccumulatedTask = {
        id: taskId,
        contextId,
        status: null,
        history: [],
        artifacts: [],
        artifactsById: {},
        closedArtifactIds: new Set(),
        metadata: {},
    };
    accumulator.tasksById[taskId] = task;
    accumulator.taskOrder.push(taskId);
    return task;
}

export function applyA2AFrame(accumulator: A2aTaskAccumulator, frame: A2aJsonObject | null | undefined): A2aFrameResult {
    if (frame?.error) throw new A2aRejection(streamErrorMessage(frame.error));
    const wrapped = unwrapA2aStreamResult(frame?.result);
    if (!wrapped) return { accumulator, changedTaskId: null, frameKind: null };
    const { frameKind: kind, event: value } = wrapped;
    const identity = eventIdentity(value);
    const fingerprint = identity ? JSON.stringify(value) : null;
    if (identity && fingerprint && accumulator.eventFingerprints.has(identity)) {
        if (accumulator.eventFingerprints.get(identity) !== fingerprint) {
            throw new Error(`flow-ui: A2A event collision ${identity}`);
        }
        return { accumulator, changedTaskId: taskIdOf(kind, value), frameKind: kind };
    }
    function rememberEvent() {
        if (identity && fingerprint) accumulator.eventFingerprints.set(identity, fingerprint);
    }

    if (kind === 'message') {
        rememberEvent();
        return { accumulator, changedTaskId: null, frameKind: kind, message: clone(value) };
    }
    const taskId = taskIdOf(kind, value);
    const contextId = value.contextId;
    if (kind === 'task' && !taskId) throw new Error('flow-ui: Task snapshot has no id');
    if (!taskId || typeof contextId !== 'string' || !contextId) {
        throw new Error(`flow-ui: ${kind} scope is incomplete`);
    }
    if (kind === 'task') {
        const snapshots: A2aJsonObject[] = [];
        const byId: Record<string, A2aJsonObject> = {};
        for (const artifact of Array.isArray(value.artifacts) ? value.artifacts : []) {
            if (!isPlainRecord(artifact)) throw new Error('flow-ui: invalid Task artifact');
            const id = artifactIdOf(artifact);
            if (!id) throw new Error('flow-ui: Task artifact has no artifactId');
            if (Object.hasOwn(byId, id)) throw new Error(`flow-ui: duplicate artifact ${id}`);
            const snapshot = clone(artifact);
            snapshots.push(snapshot);
            byId[id] = snapshot;
        }
        const target = ensureTask(accumulator, taskId, contextId);
        target.status = clone(value.status ?? null);
        target.history = (Array.isArray(value.history) ? value.history : []).map(clone);
        target.metadata = clone(isPlainRecord(value.metadata) ? value.metadata : {});
        target.artifacts = snapshots;
        target.artifactsById = byId;
        rememberEvent();
        return { accumulator, changedTaskId: taskId, frameKind: kind };
    }

    const task = ensureTask(accumulator, taskId, contextId);
    if (kind === 'statusUpdate') {
        task.status = clone(isPlainRecord(value.status) ? value.status : null);
        if (value.metadata && typeof value.metadata === 'object') {
            task.metadata = mergeMetadata(task.metadata, value.metadata);
        }
    } else {
        const artifact = isPlainRecord(value.artifact) ? value.artifact : null;
        const id = artifact === null ? null : artifactIdOf(artifact);
        if (typeof id !== 'string' || !id || !artifact) throw new Error('flow-ui: artifact update has no artifactId');
        if (task.closedArtifactIds.has(id)) throw new Error(`flow-ui: artifact ${id} is closed`);
        const merged = mergeArtifact(task.artifactsById[id], artifact, value.append === true);
        if (!task.artifactsById[id]) task.artifacts.push(merged);
        else task.artifacts = task.artifacts.map((item) => (
            item.artifactId === id ? merged : item
        ));
        task.artifactsById[id] = merged;
        if (value.lastChunk === true) task.closedArtifactIds.add(id);
    }
    rememberEvent();
    return { accumulator, changedTaskId: taskId, frameKind: kind };
}

export function taskBoundary(task: { status?: unknown } | null | undefined): 'terminal' | 'interrupted' | null {
    const state = statusState(task?.status);
    if (typeof state === 'string' && TERMINAL_TASK_STATES.has(state)) return 'terminal';
    if (typeof state === 'string' && INTERRUPTED_TASK_STATES.has(state)) return 'interrupted';
    return null;
}

export function serializableTask(task: A2aAccumulatedTask | null | undefined): A2aJsonObject | null {
    if (!task) return null;
    const copy = clone(task);
    const record: A2aJsonObject = {};
    for (const [key, value] of Object.entries(copy)) record[key] = value;
    record.closedArtifactIds = [...task.closedArtifactIds];
    return record;
}
