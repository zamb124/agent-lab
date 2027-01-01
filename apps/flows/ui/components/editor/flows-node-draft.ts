import { buildLineDiff } from '@platform/lib/utils/line-diff.js';
import { draftFeedback } from './draft-feedback.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { ClientToolResultItem } from '@platform/lib/a2a/contract.gen.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { asObject, executionBranchId, isPlainObject } from '../../_helpers/flows-resolvers.js';
import { normalizeFlowCodeLanguage } from '../../_helpers/flows-code-languages.js';
import type { EditorCall } from './browser-editor-tools.js';
import { reviewDraft } from './flows-editor-review.js';

type Editor = ControllerFor<'flows/editor'>;
export type GraphScope = { flowId: string; branchId: string; nodeId?: string };

export function updateDraftNode(editor: Editor, nodeId: string, patch: Record<string, unknown>) {
    const data = editor.state.branchData;
    const nodes = asObject(data?.nodes);
    const node = nodes[nodeId];
    if (!data || !Object.hasOwn(nodes, nodeId) || !isPlainObject(node)) throw new Error('Node no longer exists');
    const next = { ...node, ...patch };
    editor.updateBranchData({ data: { ...data, nodes: { ...nodes, [nodeId]: next } } });
    return next;
}

export function nodeFeedback(editor: Editor, id: string) {
    const state = editor.state;
    const branch = state.branchData;
    const entry = state.historyStack[state.historyPosition];
    if (!branch || !state.isDirty || !state.canUndo || state.isSaving || entry?.after.branchData !== branch) return;
    const node = asObject(branch.nodes)[id];
    if (!isPlainObject(node) || asObject(entry.before.branchData?.nodes)[id] === node) return;
    const feedback = draftFeedback.get(node);
    if (!feedback || feedback.target !== id) return;
    return {
        ...feedback,
        undo: () => {
            if (editor.state.branchData === branch && !editor.state.isSaving) editor.undo({});
        },
    };
}

function nodeIndex(nodes: Record<string, unknown>) {
    return Object.entries(nodes).map(([node_id, raw]) => {
        const { name, node_type, description, tools } = asObject(raw);
        return { node_id, name, node_type, description, tools: Array.isArray(tools)
            ? tools.map(t => typeof t === 'string' ? t : asObject(t).tool_id ?? asObject(t).name).filter(Boolean) : [] };
    });
}

const fieldLabels = new Map([
    ['code', 'code_resource_editor.code'], ['name', 'base_node_editor.name'], ['prompt', 'llm_node_editor.section_prompt'],
    ['description', 'base_node_editor.description'], ['language', 'code_resource_editor.language'],
    ['entrypoint', 'code_workbench.entrypoint'], ['max_concurrency', 'map_node_editor.max_concurrency'],
]);
const privateFields = new Set(['headers', 'guest_env', 'local_variables', 'store', 'files']);
function describe(value: unknown): string {
    return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

export function nodeDraftTools(editor: Editor, current: () => GraphScope | null, t: (key: string) => string) {
    // The branch is immutable. A render must not invalidate a read, and a new edit must.
    const reads = new WeakMap<Record<string, unknown>, { task: string; node: string; token: string }>();
    return async (call: EditorCall, task: string | null, signal: AbortSignal): Promise<ClientToolResultItem> => {
        const args = call.arguments;
        const scope = current();
        const state = editor.state;
        const data = state.branchData;
        if (!args || !task || !scope || !data || !state.currentBranchId || scope.flowId !== state.flowId
            || args.flow_id !== scope.flowId || typeof args.branch_id !== 'string'
            || executionBranchId(scope.branchId) !== executionBranchId(state.currentBranchId)
            || executionBranchId(args.branch_id) !== executionBranchId(scope.branchId)) {
            throw new Error('The active graph or branch changed. Read the editor again.');
        }
        const target = { flow_id: scope.flowId, branch_id: args.branch_id, source: 'editor' };
        const nodes = asObject(data.nodes);
        const tool_call_id = call.tool_call_id;
        const result = (fields: Record<string, unknown>): ClientToolResultItem => ({
            tool_call_id, outcome: 'ok', output: JSON.stringify({ ...target, success: true, ...fields }),
        });
        if (call.name === 'flows_list_nodes') return result({ entry: data.entry, nodes: nodeIndex(nodes) });
        const id = args.node_id;
        const sameSelection = () => {
            const active = current();
            return active?.flowId === scope.flowId && active.branchId === scope.branchId
                && (!active.nodeId || active.nodeId === id) && editor.state.selectedNodeId === id
                && editor.state.branchData === data && editor.state.flowId === state.flowId
                && editor.state.currentBranchId === state.currentBranchId;
        };
        const node = typeof id === 'string' && Object.hasOwn(nodes, id) ? nodes[id] : null;
        if (id != null && (!sameSelection() || !isPlainObject(node))) throw new Error('The selected node changed.');
        const visible = isPlainObject(node) ? Object.fromEntries(Object.entries(node).filter(([key]) => !privateFields.has(key))) : null;
        if (call.name === 'flows_read_context') {
            return result({ flow: { name: state.flowConfig?.name, entry: data.entry },
                nodes_index: nodeIndex(nodes), node_id: id, node: visible });
        }
        if (!visible || typeof id !== 'string') throw new Error('Select a node in the graph.');
        if (call.name === 'flows_get_node') {
            if (args.sdk && asObject(args.sdk).language !== normalizeFlowCodeLanguage(visible.language)) {
                throw new Error('The node language changed. Read the editor again.');
            }
            const token = randomUuid();
            reads.set(data, { task, node: id, token });
            return result({ node_id: id, node: visible, revision: token, sdk: args.sdk });
        }
        const read = reads.get(data);
        if (!read || read.task !== task || read.node !== id || read.token !== args.revision) {
            throw new Error('Draft changed. Read this node again before proposing changes.');
        }
        const patch = args.patch;
        if (call.name !== 'flows_patch_node' || !isPlainObject(patch) || Object.keys(patch).some(key =>
            privateFields.has(key) || ['__proto__', 'constructor', 'prototype', 'node_type', 'node_id', 'catalog_id'].includes(key)
            || (key === 'program_id' && patch[key] !== null))) throw new Error('Invalid editor patch.');
        const fields = Object.keys(patch).filter(key => JSON.stringify(visible[key]) !== JSON.stringify(patch[key]));
        if (!fields.length) throw new Error('The requested change is already in the draft.');
        const changes = fields.map(key => {
            const field = fieldLabels.get(key);
            return { label: field ? t(field) : key, sourceCode: key === 'code', before: describe(visible[key]), after: describe(patch[key]) };
        });
        reads.delete(data);
        if (!isPlainObject(node)) throw new Error('Node no longer exists');
        const decision = await reviewDraft(node, tool_call_id, changes, signal);
        if (decision) return decision;
        if (!sameSelection() || editor.state.isSaving) throw new Error('Draft changed during review. Nothing applied.');
        const next = updateDraftNode(editor, id, patch);
        const feedback = { target: id, labels: changes.map(change => change.label) };
        if (typeof patch.code === 'string') {
            const lines = buildLineDiff(typeof visible.code === 'string' ? visible.code : '', patch.code)
                .filter(row => row.kind === 'added').map(row => row.line);
            draftFeedback.set(next, { ...feedback, lines });
        } else {
            draftFeedback.set(next, feedback);
        }
        return result({ node_id: id, status: 'applied_to_draft', changed_fields: fields });
    };
}
