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
    ['tags', 'base_node_editor.tags'], ['code', 'code_resource_editor.code'], ['name', 'base_node_editor.name'], ['prompt', 'llm_node_editor.section_prompt'],
    ['description', 'base_node_editor.description'], ['language', 'code_resource_editor.language'],
    ['entrypoint', 'code_workbench.entrypoint'], ['max_concurrency', 'map_node_editor.max_concurrency'],
]);
const metadataFeedback = new WeakMap<object, { labels: string[]; renamed: boolean; undo: () => void }>();

export function agentFeedback(editor: Editor) {
    const { flowConfig, isDirty, isSaving } = editor.state;
    return flowConfig && isDirty && !isSaving ? metadataFeedback.get(flowConfig) : undefined;
}

const privateFields = new Set(['headers', 'guest_env', 'local_variables', 'store', 'files']);
function describe(value: unknown): string {
    return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

function describePatch(visible: Record<string, unknown>, patch: Record<string, unknown>, t: (key: string) => string) {
    const fields = Object.keys(patch).filter(key => JSON.stringify(visible[key]) !== JSON.stringify(patch[key]));
    if (!fields.length) throw new Error('The requested change is already in the draft.');
    return fields.map(key => {
        const field = fieldLabels.get(key);
        return { key, label: field ? t(field) : key, sourceCode: key === 'code', before: describe(visible[key]), after: describe(patch[key]) };
    });
}

export function nodeDraftTools(editor: Editor, current: () => GraphScope | null, t: (key: string) => string) {
    // The branch is immutable. A render must not invalidate a read, and a new edit must.
    const flowReads = new WeakMap<object, { task: string; token: string }>();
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
        const config = state.flowConfig;
        if (call.name === 'flows_read_context') {
            const token = config && !scope.nodeId ? randomUuid() : undefined;
            if (config && token) flowReads.set(config, { task, token });
            const flow = { name: config?.name, description: config?.description, tags: config?.tags, entry: data.entry };
            return result({ flow, flow_revision: token,
                nodes_index: nodeIndex(nodes), node_id: id, node: visible });
        }
        if (call.name === 'flows_patch_flow') {
            if (!config || scope.nodeId || id != null || state.isSaving) throw new Error('Open the agent in the graph editor.');
            const read = flowReads.get(config);
            if (!read || read.task !== task || read.token !== args.revision) {
                throw new Error('Read this agent with flows_read_context before proposing changes.');
            }
            const patch = args.patch;
            if (!isPlainObject(patch) || Object.entries(patch).some(([field, value]) => {
                if (field === 'tags') return !Array.isArray(value) || !value.every(tag => typeof tag === 'string');
                return typeof value !== 'string' || (field === 'name' ? !value.trim() : field !== 'description');
            })) throw new Error('Invalid agent settings.');
            const changes = describePatch(config, patch, t);
            flowReads.delete(config);
            const decision = await reviewDraft(config, tool_call_id, changes, signal);
            if (decision) return decision;
            const active = current();
            if (active?.flowId !== scope.flowId || active.branchId !== scope.branchId || editor.state.isSaving
                || editor.state.flowConfig !== config || editor.state.currentBranchId !== state.currentBranchId) {
                throw new Error('Draft changed during review. Nothing applied.');
            }
            const fields = changes.map(change => change.key);
            const previous = Object.fromEntries(fields.map(key => [key, config[key]]));
            editor.patchFlowConfig({ patch });
            const next = editor.state.flowConfig;
            if (!next || next === config) throw new Error('Agent settings were not updated.');
            metadataFeedback.set(next, {
                renamed: fields.includes('name'), labels: changes.map(change => change.label),
                undo: () => {
                    if (editor.state.flowConfig !== next || editor.state.isSaving || !editor.state.isDirty) return;
                    editor.patchFlowConfig({ patch: previous });
                    if (!state.isDirty && editor.state.branchData === data) editor.setDirty({ dirty: false });
                },
            });
            return result({ status: 'applied_to_draft', changed_fields: fields });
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
        const changes = describePatch(visible, patch, t);
        const fields = changes.map(change => change.key);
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
