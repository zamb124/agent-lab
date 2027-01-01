import type { ExecuteResponse } from '@platform/lib/events/wire/flows.gen.js';
import { utcNow } from '@platform/lib/utils/instant.js';
import type { DebugOutcome, NodeTestHandler, RunHost, RunRequest } from './node-test-run-registry.js';
import { executionBranchId, isPlainObject } from './flows-resolvers.js';
/**
 * Default Play: POST /flows/api/v1/code/execute для всех нод кроме resource.
 */

import { formatExecuteViewModel } from './flows-execute-preview.js';
import { setTestRunRequestClientId } from './flows-test-run-gate.js';

export const codeExecuteTestRunHandler = {
    id: 'code_execute',
    opName: 'flows/code_execute',
    match: ({ nodeType }) => nodeType !== 'resource',
    busyOf: (op) => op.busy === true,
    formatViewModel: ({ op, t }) => formatExecuteViewModel({
        t,
        opError: op.error,
        lastResult: op.lastResult,
    }),
    run: async ({ debug, report, host, op, requestClientId, matchCtx }: RunRequest<Omit<RunHost, "_ragNodeTest" | "nodeConfig">, { nodeType: string; resourceType: string | null }>): Promise<DebugOutcome | void> => {
        if (!host || typeof host._stateValue !== 'function') {
            throw new Error('codeExecuteTestRunHandler: host._stateValue required');
        }
        if (typeof host._nodeConfigForPayload !== 'function') {
            throw new Error('codeExecuteTestRunHandler: host._nodeConfigForPayload required');
        }
        // host.nodeType — DOM Node.nodeType (число 1), не тип flow-ноды.
        const nodeType = matchCtx && typeof matchCtx.nodeType === 'string' ? matchCtx.nodeType : '';
        if (nodeType.length === 0) {
            throw new Error('codeExecuteTestRunHandler: matchCtx.nodeType required');
        }
        let state: unknown;
        try {
            state = JSON.parse(host._stateValue());
        } catch (err) {
            if (!(err instanceof SyntaxError)) throw err;
            host.toast('flows:test_panel.toast_state_invalid', { type: 'error' });
            return;
        }
        if (!isPlainObject(state)) {
            host.toast('flows:test_panel.toast_state_invalid', { type: 'error' });
            return;
        }
        const nodeConfig = host._nodeConfigForPayload();
        if (nodeType === 'datasource' && nodeConfig.datasource_operation === 'execute') {
            const { platformConfirm } = await import('@platform/lib/components/platform-confirm-modal.js');
            const confirmed = await platformConfirm(
                host.t('datasource_node_editor.execute_confirm_body'),
                {
                    title: host.t('datasource_node_editor.execute_confirm_title'),
                    variant: 'danger',
                    confirmVariant: 'danger',
                },
            );
            if (!confirmed) {
                return;
            }
        }
        if (!host.branchId) throw new Error('codeExecuteTestRunHandler: branchId required');
        setTestRunRequestClientId(requestClientId);
        const executedSource = typeof nodeConfig.code === "string" ? nodeConfig.code : undefined;
        report?.({});
        const result = await op.run({
            ...(debug ? { debug } : {}),
            node_type: nodeType,
            node_config: nodeConfig,
            state,
            flow_id: host.flowId,
            branch_id: executionBranchId(host.branchId),
        }) as ExecuteResponse | null;
        if (result?.failures?.length) report?.({failures: result.failures, failure_count: result.failure_count, executedSource});
        if (result?.success === true) {
            if (isPlainObject(result.output_state)) {
                host._flowEditor.setPreviewExecutionState({ snapshot: result.output_state });
            }
            if (!Array.isArray(result.diff)) {
                throw new Error('codeExecuteTestRunHandler: result.diff array required');
            }
            host._flowEditor.recordDataflowObservation({
                nodeId: host.nodeId,
                observation: {
                    diff: result.diff,
                    output_state: result.output_state && typeof result.output_state === 'object'
                        ? result.output_state
                        : null,
                    duration_ms: typeof result.duration_ms === 'number' ? result.duration_ms : null,
                    observed_at: utcNow(),
                },
            });
            if (debug) return 'completed';
        } else if (debug) {
            const error = isPlainObject(result) ? result.error_payload : null;
            return isPlainObject(error) && error.stage === 'timeout' ? 'timeout' : 'failed';
        }
    },
} satisfies NodeTestHandler;
