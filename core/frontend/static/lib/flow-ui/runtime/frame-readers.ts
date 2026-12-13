import { isPlainRecord } from '../../events/payload.js';
import type { FlowUiRecord } from './flow-ui-store.js';

export function frameRecord(value: unknown, label: string): FlowUiRecord | undefined {
    if (value === undefined || value === null) return undefined;
    if (!isPlainRecord(value)) {
        throw new Error(`flow-ui: ${label} must be an object`);
    }
    return value;
}

export function requireFrame(frame: unknown): FlowUiRecord {
    if (!isPlainRecord(frame)) {
        throw new Error('flow-ui: A2A frame must be an object');
    }
    return frame;
}

export function statusState(status: unknown): unknown {
    if (status === undefined || status === null) return undefined;
    if (!isPlainRecord(status)) {
        throw new Error('flow-ui: task status must be an object');
    }
    return status.state;
}

/** ``artifact.artifactId`` кадра artifactUpdate для сравнения со STATE_ARTIFACT_ID. */
export function frameArtifactId(frame: FlowUiRecord): unknown {
    const result = frameRecord(frame.result, 'frame.result');
    const update = result === undefined ? undefined : frameRecord(result.artifactUpdate, 'artifactUpdate');
    const artifact = update === undefined ? undefined : frameRecord(update.artifact, 'artifact');
    return artifact === undefined ? undefined : artifact.artifactId;
}
