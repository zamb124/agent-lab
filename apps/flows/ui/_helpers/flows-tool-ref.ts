/**
 * Нормализация tool ref (строка или объект) и перевод в node-конфиг для тех же
 * редакторов, что и у standalone-ноды на канве.
 */

import { asString, isPlainObject } from './flows-resolvers.js';
import { isMcpToolRegistryItem, parseMcpToolIdToNodeConfig } from './flows-mcp-tool-registry.js';
import { normalizeFlowCodeLanguage } from './flows-code-languages.js';

function _mcpFieldsFromRef(raw: Record<string, unknown>, toolId: string) {
    let serverId = asString(raw.server_id);
    if (serverId.length === 0) {
        serverId = asString(raw.mcp_server_id);
    }
    let toolName = asString(raw.tool_name);
    if (toolName.length === 0) {
        toolName = asString(raw.mcp_tool_name);
    }
    if ((serverId.length === 0 || toolName.length === 0) && toolId.startsWith('mcp:')) {
        const parsed = parseMcpToolIdToNodeConfig(toolId);
        if (serverId.length === 0) {
            serverId = parsed.server_id;
        }
        if (toolName.length === 0) {
            toolName = parsed.tool_name;
        }
    }
    return { serverId, toolName };
}

export function normalizeToolRef(ref: unknown) {
    const raw = typeof ref === 'string' ? { tool_id: ref } : ref;
    if (!isPlainObject(raw)) {
        throw new Error('flows-tool-ref: tool ref must be a string or object');
    }
    const toolId = asString(raw.tool_id);
    if (!toolId) throw new Error('flows-tool-ref: tool_id is required');
    const key = `${raw.node_type === 'flow' ? 'flow' : 'tool'}:${toolId}`;
    return { tool_id: toolId, key, raw };
}

/** Preserve the MCP contract from discovery. Ordinary tools resolve from the catalog by id. */
export function toolBindingFromLibrary(toolId: string, item: unknown): Record<string, unknown> {
    const ref: Record<string, unknown> = { tool_id: toolId };
    const source = isPlainObject(item) ? item : {};
    if (isMcpToolRegistryItem(source) || toolId.startsWith('mcp:')) {
        const { serverId, toolName } = _mcpFieldsFromRef(source, toolId);
        ref.node_type = 'mcp';
        ref.code_mode = 'mcp_tool';
        ref.mcp_server_id = serverId;
        ref.mcp_tool_name = toolName;
        for (const key of ['name', 'title', 'description', 'parameters_schema', 'tags', 'react_role',
            'mcp_schema_hash', 'mcp_schema_version', 'mcp_output_schema', 'mcp_annotations', 'mcp_execution']) {
            if (source[key] !== undefined && source[key] !== null) ref[key] = source[key];
        }
    } else if (typeof source.code === 'string' && source.code.length > 0
        && typeof source.language === 'string' && source.language.length > 0) {
        ref.language = source.language;
    }
    return ref;
}

const EMBEDDED_NODE_TYPES = new Set([
    'channel', 'code_agent', 'datasource', 'external_api', 'remote_flow', 'hitl_node',
]);

/**
 * true — в ref нет inline-тела, нужен GET /flows/api/v1/tools/{tool_id}.
 */
export function toolRefNeedsRegistryFetch(raw: unknown) {
    if (typeof raw === 'string' && raw.length > 0) {
        return true;
    }
    if (!isPlainObject(raw)) {
        return true;
    }
    if (raw.prompt) {
        return false;
    }
    if (raw.node_type === 'llm_node') {
        return false;
    }
    if (raw.mcp_server_id) {
        return false;
    }
    if (asString(raw.tool_id).startsWith('mcp:')) {
        return false;
    }
    const toolType = asString(raw.node_type);
    if (toolType === 'mcp' || toolType === 'flow' || EMBEDDED_NODE_TYPES.has(toolType)) {
        return false;
    }
    if (typeof raw.code === 'string' && raw.code.length > 0) {
        return false;
    }
    return true;
}

/**
 * @param {Record<string, unknown>} raw
 * @param {string} toolId
 * @returns {Record<string, unknown>}
 */
export function toolRefToInitialNode(raw: unknown, toolId: string): Record<string, unknown> {
    if (toolRefNeedsRegistryFetch(raw)) {
        throw new Error('flows-tool-ref: use registry path for this ref');
    }
    if (!isPlainObject(raw)) {
        throw new Error('flows-tool-ref: raw must be an object');
    }
    const rid = asString(raw.tool_id).length > 0 ? asString(raw.tool_id) : toolId;

    if (raw.prompt || raw.node_type === 'llm_node') {
        return { ...raw, node_id: rid, node_type: 'llm_node' };
    }

    const explicitType = asString(raw.node_type);
    if (
        explicitType === 'mcp'
        || rid.startsWith('mcp:')
        || raw.code_mode === 'mcp_tool'
        || asString(raw.mcp_server_id).length > 0
        || asString(raw.mcp_tool_name).length > 0
    ) {
        const { serverId, toolName } = _mcpFieldsFromRef(raw, rid);
        return {
            ...raw,
            node_id: rid,
            node_type: 'mcp',
            server_id: serverId,
            tool_name: toolName,
        };
    }
    if (explicitType === 'flow') {
        const base: Record<string, unknown> = { ...raw, node_id: rid, node_type: 'flow' };
        const fid = asString(base.flow_id);
        const outFlowId = fid.length > 0 ? fid : toolId;
        const sid = asString(base.branch_id);
        const outSkill = sid.length > 0 ? sid : 'default';
        return { ...base, flow_id: outFlowId, branch_id: outSkill };
    }
    if (EMBEDDED_NODE_TYPES.has(explicitType)) {
        return { ...raw, node_id: rid, node_type: explicitType };
    }
    if (explicitType === 'code' || (typeof raw.code === 'string' && raw.code.length > 0)) {
        const nameFromName = asString(raw.name);
        const nameFromTitle = asString(raw.title);
        const displayName =
            nameFromName.length > 0
                ? nameFromName
                : nameFromTitle.length > 0
                    ? nameFromTitle
                    : rid;
        const out: Record<string, unknown> = {
            node_id: rid,
            node_type: 'code',
            name: displayName,
            description: typeof raw.description === 'string' ? raw.description : '',
            code: typeof raw.code === 'string' ? raw.code : '',
            language: normalizeFlowCodeLanguage(raw.language),
            parameters_schema: isPlainObject(raw.parameters_schema)
                ? raw.parameters_schema
                : { type: 'object', properties: {}, required: [] },
        };
        if (typeof raw.entrypoint === 'string' && raw.entrypoint.length > 0) {
            out.entrypoint = raw.entrypoint;
        }
        if (isPlainObject(raw.input_mapping)) {
            out.input_mapping = raw.input_mapping;
        }
        if (isPlainObject(raw.output_mapping)) {
            out.output_mapping = raw.output_mapping;
        }
        if (isPlainObject(raw.state_mapping)) {
            out.state_mapping = raw.state_mapping;
        }
        if (Array.isArray(raw.files)) {
            out.files = raw.files;
        }
        if (isPlainObject(raw.resources)) {
            out.resources = raw.resources;
        }
        return out;
    }
    throw new Error('flows-tool-ref: cannot build inline node from ref');
}

/**
 * Ответ GET /tools/{id} (элемент) -> node для code-редактора.
 * @param {Record<string, unknown>} t
 * @returns {Record<string, unknown>}
 */
export function registryToolItemToNode(t: unknown): Record<string, unknown> {
    if (!isPlainObject(t)) {
        throw new Error('flows-tool-ref: tool item must be an object');
    }
    const toolId = asString(t.tool_id);
    if (toolId.length === 0) {
        throw new Error('flows-tool-ref: tool item missing tool_id');
    }
    const displayTitle = asString(t.title).length > 0 ? t.title : toolId;
    const itemType = asString(t.item_type);
    if (itemType === 'flow') {
        return {
            node_id: toolId,
            node_type: 'flow',
            name: displayTitle,
            description: typeof t.description === 'string' ? t.description : '',
            flow_id: toolId,
            branch_id: 'default',
        };
    }
    if (isMcpToolRegistryItem(t)) {
        const { serverId, toolName } = _mcpFieldsFromRef(t, toolId);
        if (serverId.length === 0 || toolName.length === 0) {
            throw new Error('flows-tool-ref: MCP tool item missing server_id or tool_name');
        }
        return {
            node_id: toolId,
            node_type: 'mcp',
            name: displayTitle,
            description: typeof t.description === 'string' ? t.description : '',
            server_id: serverId,
            tool_name: toolName,
            headers: {},
            input_mapping: {},
            state_mapping: {},
        };
    }
    if (t.builtin === true) {
        const effects: string[] = [];
        if (Array.isArray(t.effects)) {
            for (const effect of t.effects) {
                if (typeof effect === 'string') effects.push(effect);
            }
        }
        const confirmationFloor =
            typeof t.confirmation_floor === 'string' && t.confirmation_floor.length > 0
                ? t.confirmation_floor
                : 'none';
        return {
            node_id: toolId,
            node_type: 'builtin',
            builtin: true,
            tool_id: toolId,
            name: displayTitle,
            description: typeof t.description === 'string' ? t.description : '',
            parameters_schema: isPlainObject(t.parameters_schema)
                ? t.parameters_schema
                : { type: 'object', properties: {}, required: [] },
            output_schema: isPlainObject(t.output_schema) ? t.output_schema : null,
            effects,
            confirmation_floor: confirmationFloor,
        };
    }
    const out: Record<string, unknown> = {
        node_id: toolId,
        node_type: 'code',
        name: displayTitle,
        description: typeof t.description === 'string' ? t.description : '',
        code: typeof t.code === 'string' ? t.code : '',
        tool_id: '',
        language: normalizeFlowCodeLanguage(t.language),
        parameters_schema: isPlainObject(t.parameters_schema)
            ? t.parameters_schema
            : { type: 'object', properties: {}, required: [] },
    };
    if (typeof t.entrypoint === 'string' && t.entrypoint.length > 0) {
        out.entrypoint = t.entrypoint;
    }
    return out;
}

/**
 * Заменяет tool в llm_node.tools по tool_id (строка или object-ref).
 * @param {unknown} tools
 * @param {Record<string, unknown>} updated
 * @returns {unknown[]}
 */
export function replaceToolRefInToolsList(tools: unknown, updated: unknown): unknown[] {
    if (!isPlainObject(updated)) {
        throw new Error('flows-tool-ref: updated tool ref must be an object');
    }
    const updatedId = asString(updated.tool_id);
    if (updatedId.length === 0) {
        throw new Error('flows-tool-ref: updated.tool_id required');
    }
    const current = Array.isArray(tools) ? tools : [];
    let replaced = false;
    const next = current.map((entry) => {
        const id = typeof entry === 'string' ? entry : (isPlainObject(entry) ? asString(entry.tool_id) : '');
        if (id === updatedId) {
            replaced = true;
            return updated;
        }
        return entry;
    });
    if (!replaced) {
        next.push(updated);
    }
    return next;
}

const STRIP_NODE_KEYS = new Set(['position', 'layout']);

/** Поля ToolReference (+ mapping) для code/inline tool; type=code — GraphNodeConfig, не ToolReference. */
const CODE_TOOL_REF_KEYS = new Set([
    'name',
    'title',
    'description',
    'parameters_schema',
    'params',
    'resources',
    'language',
    'entrypoint',
    'code',
    'permission',
    'tags',
    'react_role',
    'public_fields',
    'code_mode',
    'mcp_server_id',
    'mcp_tool_name',
    'mcp_schema_hash',
    'mcp_schema_version',
    'mcp_output_schema',
    'mcp_annotations',
    'mcp_execution',
    'input_mapping',
    'output_mapping',
    'state_mapping',
]);

/**
 * @param {Record<string, unknown>} node
 * @returns {Record<string, unknown>}
 */
export function nodeConfigToToolRef(node: unknown, binding?: unknown): Record<string, unknown> {
    const ref = toolDefinitionFromNode(node);
    if (isPlainObject(binding) && typeof binding.tool_exception_as_response === 'boolean') {
        ref.tool_exception_as_response = binding.tool_exception_as_response;
    }
    return ref;
}

function toolDefinitionFromNode(node: unknown): Record<string, unknown> {
    if (!isPlainObject(node)) {
        throw new Error('flows-tool-ref: node must be an object');
    }
    const nid = asString(node.node_id);
    if (nid.length === 0) {
        throw new Error('flows-tool-ref: node_id is required to save tool ref');
    }
    if (asString(node.node_type) === 'mcp') {
        const { serverId, toolName } = _mcpFieldsFromRef(node, nid);
        const out: Record<string, unknown> = {};
        for (const [k, v] of Object.entries(node)) {
            if (
                k === 'node_id'
                || k === 'tool_id'
                || k === 'server_id'
                || k === 'tool_name'
                || k === 'headers'
                || k === 'node_type'
            ) {
                continue;
            }
            if (STRIP_NODE_KEYS.has(k)) continue;
            out[k] = v;
        }
        out.tool_id = nid;
        out.code_mode = 'mcp_tool';
        out.mcp_server_id = serverId;
        out.mcp_tool_name = toolName;
        return out;
    }
    const nodeType = asString(node.node_type);
    if (nodeType === 'builtin' || node.builtin === true) {
        const params = node.params;
        if (isPlainObject(params) && Object.keys(params).length > 0) {
            return { tool_id: nid, params: { ...params } };
        }
        return { tool_id: nid };
    }
    if (nodeType === 'code' || (typeof node.code === 'string' && node.code.length > 0 && nodeType.length === 0)) {
        const out: Record<string, unknown> = { tool_id: nid };
        for (const key of CODE_TOOL_REF_KEYS) {
            if (!(key in node)) continue;
            out[key] = node[key];
        }
        return out;
    }
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(node)) {
        if (k === 'node_id' || k === 'tool_id') {
            continue;
        }
        if (STRIP_NODE_KEYS.has(k)) continue;
        out[k] = v;
    }
    out.tool_id = nid;
    return out;
}
