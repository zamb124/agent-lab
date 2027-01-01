import { normalizeFlowCodeLanguage } from './flows-code-languages.js';
import { asString, executionBranchId, isPlainObject } from './flows-resolvers.js';

export const LARA_FLOWS_BRANCH_ID = 'flows';

export function laraNodeHelperBranchId(nodeType: string | null): string {
    switch (nodeType) {
        case 'code':
        case 'map':
            return 'code_helper';
        case 'datasource':
        case 'llm_node':
        case 'flow':
        case 'remote_flow':
        case 'code_agent':
        case 'external_api':
        case 'mcp':
        case 'channel':
        case 'hitl_node':
        case 'reflection':
        case 'resource':
            return 'node_helper';
        default:
            throw new Error(`Unsupported assistant node type: ${nodeType}`);
    }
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
    request_kind: 'chat' | 'node_ai_helper';
    node_id?: string;
    selection_source?: string;
    screen?: string;
    interfaceSelection?: { pageId: string; blockId: string; dirty: boolean };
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
    const selection = options.interfaceSelection;
    const nodeId = selection ? null : _pickString(options.node_id, editorState.selectedNodeId);
    const branchData = isPlainObject(editorState.branchData) ? editorState.branchData : { nodes: {} };
    const nodes = isPlainObject(branchData.nodes) ? branchData.nodes : {};
    const edges = Array.isArray(branchData.edges) ? branchData.edges : [];
    const node = nodeId && isPlainObject(nodes[nodeId]) ? nodes[nodeId] : null;
    const nodeType = node && typeof node.node_type === 'string' ? node.node_type : null;
    const editorDirty = Boolean(editorState.isDirty) || selection?.dirty === true;
    const graphScreen = nodeId ? 'flow_editor_node' : (flowId ? 'flow_editor' : 'flow_list');
    return {
        app_surface: 'flows',
        service: 'flows',
        route_key: flowId ? 'flow_editor' : 'flows_list',
        flow_id: flowId,
        target_branch_id: branchId,
        api_branch_id: executionBranchId(branchId),
        assistant_branch_id: options.request_kind === 'chat' ? LARA_FLOWS_BRANCH_ID : laraNodeHelperBranchId(nodeType),
        lara_request_kind: options.request_kind,
        selection_source: asString(options.selection_source),
        node_id: nodeId,
        node_type: nodeType,
        node_language: nodeType === 'code' || nodeType === 'map' ? normalizeFlowCodeLanguage(node?.language) : '',
        branch_node_count: Object.keys(nodes).length,
        branch_edge_count: edges.length,
        editor_dirty: editorDirty,
        interface_page_id: asString(selection?.pageId),
        interface_block_id: asString(selection?.blockId),
        screen: selection ? 'flow_editor_interface' : options.screen ?? graphScreen,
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
