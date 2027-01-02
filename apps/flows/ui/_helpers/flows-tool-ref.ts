/**
 * Нормализация tool ref (строка или объект) и перевод в node-конфиг для тех же
 * редакторов, что и у standalone-ноды на канве.
 */

import { sanitizeToolName } from '@platform/lib/utils/sanitize-tool-name.js';
import { asString, isPlainObject } from './flows-resolvers.js';
import { isMcpToolRegistryItem, parseMcpToolIdToNodeConfig } from './flows-mcp-tool-registry.js';
import { normalizeFlowCodeLanguage, starterCodeForLanguage } from './flows-code-languages.js';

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

function availableName(id: string, names: ReadonlySet<string>, nextSuffix = new Map<string, number>()) {
    const key = sanitizeToolName(id);
    if (!names.has(key)) return id;
    let suffix = nextSuffix.get(key) ?? 2;
    while (names.has(sanitizeToolName(`${id}_${suffix}`))) suffix++;
    nextSuffix.set(key, suffix + 1);
    return `${id}_${suffix}`;
}

/** One draft and one save callback for a new program, a copy, or an embedded node. */
export function toolEditorOptions(
    read: () => readonly unknown[], ref: unknown, commit: (tools: unknown[]) => void,
) {
    const current = ref === undefined ? null : normalizeToolRef(ref);
    const reservedNames = read().map(normalizeToolRef).filter(row => row.key !== current?.key)
        .map(row => sanitizeToolName(row.tool_id));
    const toolRef = current ? structuredClone(current.raw) : {
        tool_id: availableName('new_tool', new Set(reservedNames)),
        language: 'python', code: starterCodeForLanguage('python'),
        parameters_schema: { type: 'object', properties: {} },
    };
    return {
        toolRef, reservedNames,
        onSave(updated: Record<string, unknown>) {
            const tools = [...read()];
            if (!current) {
                commit([...tools, updated]);
                return;
            }
            const index = tools.findIndex(entry => normalizeToolRef(entry).key === current.key);
            if (index < 0) throw new Error('flows-tool-ref: edited tool no longer exists');
            tools[index] = updated;
            commit(tools);
        },
    };
}

/** Allocate local call names once for the whole selection, including aliases normalized by the provider. */
export function selectedToolBindings(existing: readonly unknown[], items: readonly unknown[]) {
    const names = new Set(existing.map(entry => sanitizeToolName(normalizeToolRef(entry).tool_id)));
    const added: Record<string, unknown>[] = [];
    const nextSuffix = new Map<string, number>();
    for (const item of items) {
        if (!isPlainObject(item)) continue;
        const id = asString(item.tool_id);
        if (!id) continue;
        const local = typeof item.code === 'string' ? availableName(id, names, nextSuffix) : id;
        const name = sanitizeToolName(local);
        if (names.has(name)) continue;
        names.add(name);
        added.push(toolBindingFromLibrary(local, item));
    }
    return added;
}

/** Shared picker callbacks for single, multi-select and server groups. */
export function programPickerOptions(
    read: () => readonly unknown[], commit: (tools: unknown[]) => void, pickMode: 'skill' | 'dependency',
) {
    const pick = (detail: unknown) => {
        if (!isPlainObject(detail)) return;
        const existing = read();
        const items = Array.isArray(detail.items) ? detail.items : [detail.item];
        const added = selectedToolBindings(existing, items);
        if (added.length) commit([...existing, ...added]);
    };
    return { pickMode, onPick: pick, onPickBatch: pick };
}

/** Detach the complete program from the catalog at insertion. Never retain publication ids. */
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
        return structuredClone(ref);
    }
    return structuredClone(programDocument(toolId, source));
}

const EMBEDDED_NODE_TYPES = new Set([
    'channel', 'code_agent', 'datasource', 'external_api', 'remote_flow', 'hitl_node',
]);

export function toolRefToInitialNode(raw: unknown, toolId: string): Record<string, unknown> {
    if (!isPlainObject(raw)) {
        throw new Error('flows-tool-ref: raw must be an object');
    }
    const rid = asString(raw.tool_id).length > 0 ? asString(raw.tool_id) : toolId;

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
    if (explicitType === 'llm_node' || raw.prompt || EMBEDDED_NODE_TYPES.has(explicitType)) {
        return structuredClone({ ...raw, node_id: rid, node_type: explicitType || 'llm_node' });
    }
    if (explicitType === 'code' || (typeof raw.code === 'string' && raw.code.length > 0)) {
        const node = toolBindingFromLibrary(rid, raw);
        return {
            ...node,
            node_id: rid,
            node_type: 'code',
            name: asString(node.name) || asString(node.title) || rid,
            description: asString(node.description),
            language: normalizeFlowCodeLanguage(node.language),
        };
    }
    throw new Error('flows-tool-ref: cannot build inline node from ref');
}

const STRIP_NODE_KEYS = new Set(['position', 'layout']);

const PROGRAM_FIELDS = [
    'tool_exception_as_response',
    'output_schema',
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
    'input_mapping',
    'output_mapping',
    'state_mapping',
] as const;

/** Project only program fields at every level. Schema and argument keys are user data. */
function programDocument(id: string, source: Record<string, unknown>): Record<string, unknown> {
    if (!id || typeof source.code !== 'string' || !source.code.trim() || !isPlainObject(source.parameters_schema)) {
        throw new Error('flows-tool-ref: a complete program and parameters_schema are required');
    }
    const result: Record<string, unknown> = { tool_id: id };
    for (const key of PROGRAM_FIELDS) {
        if (source[key] != null) result[key] = source[key];
    }
    if (source.tools != null) {
        if (!Array.isArray(source.tools)) throw new Error('flows-tool-ref: invalid dependencies');
        result.tools = source.tools.map(item => {
            const child = normalizeToolRef(item);
            return programDocument(child.tool_id, child.raw);
        });
    }
    return result;
}

export function nodeConfigToToolRef(node: unknown, binding?: unknown): Record<string, unknown> {
    const ref = toolDefinitionFromNode(node);
    if (isPlainObject(binding) && typeof binding.tool_exception_as_response === 'boolean') {
        ref.tool_exception_as_response = binding.tool_exception_as_response;
    }
    return structuredClone(ref);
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
    if (nodeType === 'code' || (typeof node.code === 'string' && node.code.length > 0 && nodeType.length === 0)) {
        return programDocument(nid, node);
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
