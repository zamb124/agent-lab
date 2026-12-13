/**
 * 1-click память агента: attach/detach inline agent_memory ресурса в ресурсах ноды.
 *
 * Backend-канон (apps/flows/src/models/resource.py ResourceReference, integration-тесты
 * test_agent_memory_resource_provisioning): память ноды — inline-определение
 * ``{resource_type: 'agent_memory', config: {namespace}}`` прямо в ``nodes[id].resources``.
 * ``ensure_flow_shape`` материализует namespace при сохранении flow, runtime резолвит
 * склейкой flow/skill/node карт по ключам. Пин ``{resource_id}`` на flow-level ключ —
 * dangling shared-ref: provisioner падает при save, runtime не резолвит банк. Поэтому
 * helper пишет inline-определение в карту ресурсов самой ноды.
 *
 * Все функции бросают на отсутствии обязательных аргументов и не мутируют вход.
 */

import { asObject, isPlainObject } from './flows-resolvers.js';

export const AGENT_MEMORY_RESOURCE_TYPE = 'agent_memory';

const CYRILLIC_TRANSLIT: Record<string, string> = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
};

/**
 * Slug из имени ноды: lowercase, кириллица транслитерируется, небезопасные
 * символы — в дефис, повторные дефисы схлопываются. Может вернуть пустую строку,
 * если в имени нет ни одного значимого символа.
 */
export function memorySlug(value: unknown): string {
    if (typeof value !== 'string') {
        throw new Error('memorySlug: value string required');
    }
    let out = '';
    for (const ch of value.trim().toLowerCase()) {
        if (ch >= 'a' && ch <= 'z') {
            out += ch;
            continue;
        }
        if (ch >= '0' && ch <= '9') {
            out += ch;
            continue;
        }
        if (ch === '_' || ch === '-') {
            out += ch;
            continue;
        }
        const translit = CYRILLIC_TRANSLIT[ch];
        if (typeof translit === 'string') {
            out += translit;
            continue;
        }
        out += '-';
    }
    return out
        .replace(/-{2,}/g, '-')
        .replace(/^[-_]+|[-_]+$/g, '');
}

/**
 * Базовый namespace банка памяти ноды: ``{slug(nodeName)}-memory``.
 * Имя без значимых символов даёт базу ``agent-memory``.
 */
export function memoryNamespaceForNode(nodeName: unknown): string {
    if (typeof nodeName !== 'string' || nodeName.trim().length === 0) {
        throw new Error('memoryNamespaceForNode: nodeName required');
    }
    const slug = memorySlug(nodeName);
    const base = slug.length > 0 ? slug : 'agent';
    return `${base}-memory`;
}

function isMemoryResource(ref: unknown): ref is Record<string, unknown> {
    return isPlainObject(ref) && ref.resource_type === AGENT_MEMORY_RESOURCE_TYPE;
}

/**
 * Namespace inline agent_memory ресурса; пустая строка, если конфиг без namespace.
 */
export function memoryNamespaceOf(resource: unknown): string {
    if (!isPlainObject(resource)) {
        throw new Error('memoryNamespaceOf: resource object required');
    }
    const config = isPlainObject(resource.config) ? resource.config : {};
    return typeof config.namespace === 'string' ? config.namespace : '';
}

/**
 * Первый agent_memory ресурс ноды (по ключу в ``nodeConfig.resources``) или null.
 * Каталожные shared-refs здесь не различаются — только inline-определения.
 */
export function nodeMemoryEntry(nodeConfig: unknown): { key: string; resource: Record<string, unknown> } | null {
    if (!isPlainObject(nodeConfig)) {
        return null;
    }
    const resources = asObject(nodeConfig.resources);
    for (const [key, ref] of Object.entries(resources)) {
        if (isMemoryResource(ref)) {
            return { key, resource: ref };
        }
    }
    return null;
}

/**
 * Flow-level agent_memory ресурсы ветки (наследуются всеми нодами без своей памяти).
 */
export function flowMemoryEntries(data: unknown): Array<{ key: string; resource: Record<string, unknown> }> {
    if (!isPlainObject(data)) {
        return [];
    }
    const out: Array<{ key: string; resource: Record<string, unknown> }> = [];
    for (const [key, ref] of Object.entries(asObject(data.resources))) {
        if (isMemoryResource(ref)) {
            out.push({ key, resource: ref });
        }
    }
    return out;
}

/**
 * Все namespace памяти, занятые внутри flow: flow-level ресурсы + ресурсы каждой ноды.
 * Совпадение namespace двух capture-enabled банков в одном flow — runtime-ошибка,
 * поэтому attach обязан обходить занятые имена.
 */
export function collectMemoryNamespaces(data: unknown): Set<string> {
    if (!isPlainObject(data)) {
        throw new Error('collectMemoryNamespaces: branch data object required');
    }
    const out = new Set<string>();
    const collect = (resources: unknown) => {
        for (const ref of Object.values(asObject(resources))) {
            if (!isMemoryResource(ref)) {
                continue;
            }
            const namespace = memoryNamespaceOf(ref);
            if (namespace.length > 0) {
                out.add(namespace);
            }
        }
    };
    collect(data.resources);
    for (const node of Object.values(asObject(data.nodes))) {
        if (isPlainObject(node)) {
            collect(node.resources);
        }
    }
    return out;
}

/**
 * Свободный namespace внутри flow: base, при коллизии — суффикс ``-2``, ``-3``…
 */
export function uniqueMemoryNamespace(data: unknown, baseNamespace: unknown): string {
    if (!isPlainObject(data)) {
        throw new Error('uniqueMemoryNamespace: branch data object required');
    }
    if (typeof baseNamespace !== 'string' || baseNamespace.length === 0) {
        throw new Error('uniqueMemoryNamespace: baseNamespace required');
    }
    const taken = collectMemoryNamespaces(data);
    if (!taken.has(baseNamespace)) {
        return baseNamespace;
    }
    for (let index = 2; index < 1000; index += 1) {
        const candidate = `${baseNamespace}-${index}`;
        if (!taken.has(candidate)) {
            return candidate;
        }
    }
    throw new Error('uniqueMemoryNamespace: no free namespace suffix');
}

function requireBranchNode(data: Record<string, unknown>, nodeId: string): Record<string, unknown> {
    const nodes = asObject(data.nodes);
    const node = nodes[nodeId];
    if (!isPlainObject(node)) {
        throw new Error(`flows-memory-attach: node '${nodeId}' not found in branch data`);
    }
    return node;
}

function freeResourceKey(resources: Record<string, unknown>): string {
    if (!Object.prototype.hasOwnProperty.call(resources, 'memory')) {
        return 'memory';
    }
    for (let index = 2; index < 1000; index += 1) {
        const candidate = `memory-${index}`;
        if (!Object.prototype.hasOwnProperty.call(resources, candidate)) {
            return candidate;
        }
    }
    throw new Error('flows-memory-attach: no free memory resource key');
}

/**
 * Подключить память к ноде за один клик: inline agent_memory ресурс в
 * ``nodes[nodeId].resources`` с семантическим namespace ``{slug(nodeName)}-memory``.
 *
 * Идемпотентно: если у ноды уже есть agent_memory ресурс, branch data возвращается
 * без изменений с ``alreadyAttached: true``. Имя ресурса по умолчанию — «Память {nodeName}»,
 * ресурс живёт в ноде (собственность агента), а не в flow-level карте: flow-level
 * память наследуется всеми нодами и является advanced-паттерном.
 */
export function attachMemoryToNode(args: unknown): {
    data: Record<string, unknown>;
    resourceKey: string;
    namespace: string;
    alreadyAttached: boolean;
} {
    if (!isPlainObject(args)) {
        throw new Error('attachMemoryToNode: args object required');
    }
    const data = args.data;
    const nodeId = args.nodeId;
    const nodeName = args.nodeName;
    if (!isPlainObject(data)) {
        throw new Error('attachMemoryToNode: data object required');
    }
    if (typeof nodeId !== 'string' || nodeId.length === 0) {
        throw new Error('attachMemoryToNode: nodeId required');
    }
    if (typeof nodeName !== 'string' || nodeName.trim().length === 0) {
        throw new Error('attachMemoryToNode: nodeName required');
    }
    const node = requireBranchNode(data, nodeId);
    const existing = nodeMemoryEntry(node);
    if (existing !== null) {
        return {
            data,
            resourceKey: existing.key,
            namespace: memoryNamespaceOf(existing.resource),
            alreadyAttached: true,
        };
    }
    const resources = asObject(node.resources);
    const resourceKey = freeResourceKey(resources);
    const namespace = uniqueMemoryNamespace(data, memoryNamespaceForNode(nodeName));
    const resourceName = typeof args.resourceName === 'string' && args.resourceName.length > 0
        ? args.resourceName
        : `Память ${nodeName}`;
    const resource = {
        resource_type: AGENT_MEMORY_RESOURCE_TYPE,
        name: resourceName,
        permission: [],
        config: { namespace },
    };
    const nextNode = {
        ...node,
        resources: { ...resources, [resourceKey]: resource },
    };
    const nextData = {
        ...data,
        nodes: { ...asObject(data.nodes), [nodeId]: nextNode },
    };
    return { data: nextData, resourceKey, namespace, alreadyAttached: false };
}

/**
 * Отключить память от ноды: удалить ключ из ``nodes[nodeId].resources``.
 * Ресурс node-local, поэтому шаринга между нодами нет и подчистки flow-level
 * карты не требуется. Отсутствующий ключ — честный no-op (``detached: false``);
 * ключ не-memory ресурса — ошибка вызова.
 */
export function detachMemoryFromNode(args: unknown): {
    data: Record<string, unknown>;
    detached: boolean;
} {
    if (!isPlainObject(args)) {
        throw new Error('detachMemoryFromNode: args object required');
    }
    const data = args.data;
    const nodeId = args.nodeId;
    const resourceKey = args.resourceKey;
    if (!isPlainObject(data)) {
        throw new Error('detachMemoryFromNode: data object required');
    }
    if (typeof nodeId !== 'string' || nodeId.length === 0) {
        throw new Error('detachMemoryFromNode: nodeId required');
    }
    if (typeof resourceKey !== 'string' || resourceKey.length === 0) {
        throw new Error('detachMemoryFromNode: resourceKey required');
    }
    const node = requireBranchNode(data, nodeId);
    const resources = asObject(node.resources);
    const existing = resources[resourceKey];
    if (existing === undefined) {
        return { data, detached: false };
    }
    if (!isMemoryResource(existing)) {
        throw new Error(`detachMemoryFromNode: resource '${resourceKey}' is not agent_memory`);
    }
    const nextResources = { ...resources };
    delete nextResources[resourceKey];
    const nextNode = { ...node, resources: nextResources };
    const nextData = {
        ...data,
        nodes: { ...asObject(data.nodes), [nodeId]: nextNode },
    };
    return { data: nextData, detached: true };
}

/** Only a confirmed empty aggregate means an empty memory bank. */
export function memoryCounts(result: unknown): Record<string, number> | null {
    if (!isPlainObject(result) || !isPlainObject(result.by_type)) return null;
    const counts: Record<string, number> = {};
    for (const [kind, count] of Object.entries(result.by_type)) {
        if (typeof count !== 'number' || !Number.isSafeInteger(count) || count < 0) return null;
        counts[kind] = count;
    }
    return counts;
}
