/**
 * Fail-closed lookup test-run хендлера Play по nodeType / resourceType.
 * Не фабрика: без slice и транспорта.
 */

import type { DebugSession, ExecuteResponse } from '@platform/lib/events/wire/flows.gen.js';
import type { FactoryNameOfKind } from '@platform/lib/events/factory-registry.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { RagNodeTestSlice } from '../events/editor.types.js';

interface TestTarget {
    nodeType: string;
    resourceType: string | null;
}

export interface ResourceContext {
    editorState: Record<string, unknown>;
    catalogItems: readonly Record<string, unknown>[];
}

export interface RunHost {
    nodeId: string;
    nodeConfig: Record<string, unknown> | null;
    flowId: string;
    branchId: string;
    toast(key: string, options: { type: 'error' }): void;
    t(key: string): string;
    _nodeConfigForPayload(): Record<string, unknown>;
    _stateValue(): string;
    _flowEditor: {
        setPreviewExecutionState(payload: { snapshot: Record<string, unknown> }): void;
        recordDataflowObservation(payload: Record<string, unknown>): void;
    };
    _ragNodeTest: {
        value: Pick<RagNodeTestSlice, 'queryByNodeId'>;
        bindSearch(payload: { nodeId: string }): void;
    } | null;
}

export type DebugOutcome = 'completed' | 'timeout' | 'failed';
export interface DebugRun {
    session: DebugSession;
    execution?: Promise<DebugOutcome | void>;
}

export type ExecutionIssues = Pick<ExecuteResponse, "failures" | "failure_count"> & {
    /** Editor-local reference to the immutable text sent for this run. */
    executedSource?: string | undefined;
};

export interface RunRequest<Host = RunHost, Target = TestTarget & ResourceContext> {
    report?: (issues: ExecutionIssues) => void;
    debug?: DebugSession | undefined;
    host: Host;
    op: { run(payload: Record<string, unknown>): Promise<unknown> };
    requestClientId: string;
    matchCtx: Target;
}

export interface RunDisplay {
    op: Pick<OpController, 'error' | 'lastResult'>;
    nodeId: string;
    nodeTest: Pick<RagNodeTestSlice, 'resultByNodeId' | 'errorByNodeId'> | null;
    t(key: string, vars?: { count: number }): string;
}

export interface NodeTestHandler {
    id: string;
    opName: FactoryNameOfKind<'async-op'>;
    match(target: TestTarget): boolean;
    busyOf(op: Pick<OpController, 'busy'>): boolean;
    formatViewModel(display: RunDisplay): Record<string, unknown> | null;
    run(request: RunRequest): Promise<DebugOutcome | void>;
}

const _handlers: NodeTestHandler[] = [];

export function registerNodeTestRunHandler(handler: NodeTestHandler) {
    if (!handler || typeof handler !== 'object') {
        throw new Error('node-test-run-registry: handler object required');
    }
    if (typeof handler.id !== 'string' || handler.id.length === 0) {
        throw new Error('node-test-run-registry: handler.id required');
    }
    if (typeof handler.match !== 'function') {
        throw new Error(`node-test-run-registry: handler ${handler.id} match required`);
    }
    if (typeof handler.opName !== 'string' || handler.opName.length === 0) {
        throw new Error(`node-test-run-registry: handler ${handler.id} opName required`);
    }
    if (typeof handler.run !== 'function') {
        throw new Error(`node-test-run-registry: handler ${handler.id} run required`);
    }
    if (typeof handler.formatViewModel !== 'function') {
        throw new Error(`node-test-run-registry: handler ${handler.id} formatViewModel required`);
    }
    if (typeof handler.busyOf !== 'function') {
        throw new Error(`node-test-run-registry: handler ${handler.id} busyOf required`);
    }
    if (_handlers.some((item) => item.id === handler.id)) {
        throw new Error(`node-test-run-registry: duplicate handler id ${handler.id}`);
    }
    _handlers.push(handler);
}

export function listNodeTestRunHandlers() {
    return _handlers.slice();
}

export function findNodeTestRunHandlers(ctx: TestTarget) {
    if (!ctx || typeof ctx !== 'object') {
        throw new Error('node-test-run-registry: match ctx object required');
    }
    if (typeof ctx.nodeType !== 'string' || ctx.nodeType.length === 0) {
        throw new Error('node-test-run-registry: ctx.nodeType required');
    }
    return _handlers.filter((handler) => handler.match(ctx) === true);
}

export function resolveNodeTestRunHandler(ctx: TestTarget) {
    const matches = findNodeTestRunHandlers(ctx);
    if (matches.length !== 1 || !matches[0]) {
        const resourceType = typeof ctx.resourceType === 'string' ? ctx.resourceType : '';
        throw new Error(
            `node-test-run-registry: expected exactly 1 handler, got ${matches.length} `
            + `for nodeType=${ctx.nodeType} resourceType=${resourceType}`,
        );
    }
    return matches[0];
}

export function clearNodeTestRunHandlersForTests() {
    _handlers.length = 0;
}
