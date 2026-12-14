import { asString, executionBranchId, isPlainObject } from './flows-resolvers.js';

export const LARA_FLOWS_BRANCH_ID = 'flows';
export const LARA_CODE_HELPER_BRANCH_ID = 'code_helper';
export const LARA_GENERIC_NODE_HELPER_BRANCH_ID = 'node_helper';

export const LARA_NODE_HELPER_BRANCH_BY_TYPE: Readonly<Record<string, string>> = Object.freeze({
    code: LARA_CODE_HELPER_BRANCH_ID,
    llm_node: 'llm_node_helper',
    flow: 'flow_node_helper',
    remote_flow: 'remote_flow_node_helper',
    code_agent: 'code_agent_node_helper',
    external_api: 'external_api_node_helper',
    mcp: 'mcp_node_helper',
    datasource: 'datasource_node_helper',
    channel: 'channel_node_helper',
    hitl_node: 'hitl_node_helper',
    reflection: 'reflection_node_helper',
    resource: 'resource_node_helper',
});

export function laraNodeHelperBranchId(nodeType: unknown): string {
    const key = typeof nodeType === 'string' ? nodeType.trim() : '';
    if (!Object.hasOwn(LARA_NODE_HELPER_BRANCH_BY_TYPE, key)) return LARA_GENERIC_NODE_HELPER_BRANCH_ID;
    const branch = LARA_NODE_HELPER_BRANCH_BY_TYPE[key];
    if (branch === undefined) throw new Error(`Missing assistant branch for ${key}`);
    return branch;
}

export function stableLaraContextStringify(value: unknown): string {
    if (value === null || typeof value !== 'object') return JSON.stringify(value);
    if (Array.isArray(value)) return `[${value.map(stableLaraContextStringify).join(',')}]`;
    if (!isPlainObject(value)) throw new Error('Lara context must contain JSON values');
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${stableLaraContextStringify(value[key])}`).join(',')}}`;
}

function _pickString(...candidates: unknown[]) {
    for (const candidate of candidates) {
        if (typeof candidate === 'string' && candidate.length > 0) {
            return candidate;
        }
    }
    return null;
}

export interface LaraFlowsOptions {
    assistant_branch_id: string;
    request_kind: 'chat' | 'node_ai_helper';
    node_id?: string;
    selection_source?: string;
    screen?: string;
}

/**
 * Standing Lara metadata for Flows editor: IDs and scalars only.
 * Full node/flow bodies are fetched via tools (flows_get_node / flows_list_nodes).
 */
export function buildLaraFlowsContext(editorStateRaw: unknown, routerParamsRaw: unknown, options: LaraFlowsOptions) {
    const editorState = isPlainObject(editorStateRaw) ? editorStateRaw : {};
    const params = isPlainObject(routerParamsRaw) ? routerParamsRaw : {};
    const flowId = _pickString(editorState.flowId, params.flowId);
    const branchId = _pickString(editorState.currentBranchId, params.branchId) ?? 'base';
    const nodeId = _pickString(options.node_id, editorState.selectedNodeId);
    const branchData = isPlainObject(editorState.branchData) ? editorState.branchData : { nodes: {} };
    const nodes = isPlainObject(branchData.nodes) ? branchData.nodes : {};
    const edges = Array.isArray(branchData.edges) ? branchData.edges : [];
    const node = nodeId && isPlainObject(nodes[nodeId]) ? nodes[nodeId] : null;
    const nodeType = node && typeof node.node_type === 'string' ? node.node_type : null;
    const editorDirty = Boolean(editorState.isDirty);
    return {
        app_surface: 'flows',
        service: 'flows',
        route_key: flowId ? 'flow_editor' : 'flows_list',
        flow_id: flowId,
        target_branch_id: branchId,
        api_branch_id: executionBranchId(branchId),
        assistant_branch_id: options.assistant_branch_id,
        lara_request_kind: options.request_kind,
        selection_source: asString(options.selection_source),
        node_id: nodeId,
        node_type: nodeType,
        branch_node_count: Object.keys(nodes).length,
        branch_edge_count: edges.length,
        editor_dirty: editorDirty,
        screen: options.screen ?? (nodeId ? 'flow_editor_node' : (flowId ? 'flow_editor' : 'flow_list')),
    };
}

type LaraFlowsContext = ReturnType<typeof buildLaraFlowsContext>;

export function flattenLaraFlowsContext(context: LaraFlowsContext) {
    return {
        ...context,
        branch_id: context.target_branch_id,
        flow_id: asString(context.flow_id),
        node_id: asString(context.node_id),
        node_type: asString(context.node_type),
    };
}
