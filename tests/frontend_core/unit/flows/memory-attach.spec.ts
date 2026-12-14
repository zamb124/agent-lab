/**
 * @vitest-environment node
 */

import { isPlainRecord } from '@platform/lib/events/payload.js';
import { describe, expect, it } from 'vitest';
import {
    attachMemoryToNode,
    collectMemoryNamespaces,
    detachMemoryFromNode,
    flowMemoryEntries,
    memoryNamespaceForNode,
    memorySlug,
    memoryAddress,
    uniqueMemoryNamespace,
} from '../../../../apps/flows/ui/_helpers/flows-memory-attach.js';
import { defaultResourceConfigForType } from '../../../../apps/flows/ui/_helpers/flows-resource-defaults.js';

function branchData() {
    const nodeResources: Record<string, Record<string, unknown>> = {};
    const resources: Record<string, { resource_type: string; config: { namespace: string } }> = {};
    return {
        nodes: {
            n1: { node_type: 'llm_node', name: 'Иван Ассистент', resources: nodeResources },
            n2: { node_type: 'llm_node', name: 'Second' },
        },
        edges: [],
        entry: 'n1',
        variables: {},
        resources,
    };
}

describe('memorySlug', () => {
    it('транслитерирует кириллицу и чистит символы', () => {
        expect(memorySlug('Иван Ассистент')).toBe('ivan-assistent');
        expect(memorySlug('My Agent!')).toBe('my-agent');
        expect(memorySlug('уже slug-ified_2')).toBe('uzhe-slug-ified_2');
    });

    it('memoryNamespaceForNode строит семантический namespace', () => {
        expect(memoryNamespaceForNode('Иван Ассистент')).toBe('ivan-assistent-memory');
        expect(memoryNamespaceForNode('Support')).toBe('support-memory');
    });

    it('memoryNamespaceForNode падает без имени', () => {
        expect(() => memoryNamespaceForNode('')).toThrow();
        expect(() => memoryNamespaceForNode(null)).toThrow();
    });
});

describe('attachMemoryToNode', () => {
    it('создаёт inline agent_memory ресурс в resources ноды с семантическим namespace', () => {
        const data = branchData();
        const result = attachMemoryToNode({ data, nodeId: 'n1', nodeName: 'Иван Ассистент' });
        expect(result.alreadyAttached).toBe(false);
        expect(result.resourceKey).toBe('memory');
        expect(result.namespace).toBe('ivan-assistent-memory');
        expect(result.data).toHaveProperty('nodes.n1.resources.memory', {
            resource_type: 'agent_memory',
            name: 'Память Иван Ассистент',
            permission: [],
            config: { namespace: 'ivan-assistent-memory' },
        });
        // вход не мутируется
        expect(data.nodes.n1.resources).toEqual({});
    });

    it('создаёт отдельную рабочую память рядом со справочником и пропускает имена компании', () => {
        const data = branchData();
        const read = { resource_type: 'agent_memory', config: { namespace: 'team', capture_enabled: false } };
        data.nodes.n1.resources = { team: read };
        const result = attachMemoryToNode({
            data, nodeId: 'n1', nodeName: 'Assistant',
            reservedNamespaces: ['assistant-memory', 'assistant-memory-2'],
        });
        expect(result.namespace).toBe('assistant-memory-3');
        expect(result.data).toHaveProperty('nodes.n1.resources.team', read);
    });

    it('custom resourceName перекрывает дефолт', () => {
        const result = attachMemoryToNode({
            data: branchData(), nodeId: 'n1', nodeName: 'A', resourceName: 'Agent memory · A',
        });
        expect(result.data).toHaveProperty('nodes.n1.resources.memory.name', 'Agent memory · A');
    });

    it('идемпотентен: повторный attach возвращает уже существующий ресурс', () => {
        const first = attachMemoryToNode({ data: branchData(), nodeId: 'n1', nodeName: 'A' });
        const second = attachMemoryToNode({ data: first.data, nodeId: 'n1', nodeName: 'A' });
        expect(second.alreadyAttached).toBe(true);
        expect(second.resourceKey).toBe('memory');
        expect(second.namespace).toBe('a-memory');
        expect(second.data).toBe(first.data);
    });

    it('dedupe namespace при коллизии внутри flow — суффикс -2', () => {
        const first = attachMemoryToNode({ data: branchData(), nodeId: 'n1', nodeName: 'Twin' });
        const second = attachMemoryToNode({ data: first.data, nodeId: 'n2', nodeName: 'Twin' });
        expect(second.namespace).toBe('twin-memory-2');
        expect(second.data).toHaveProperty('nodes.n2.resources.memory.config.namespace', 'twin-memory-2');
    });

    it('dedupe учитывает flow-level память', () => {
        const data = branchData();
        data.resources = {
            shared: { resource_type: 'agent_memory', config: { namespace: 'twin-memory' } },
        };
        const result = attachMemoryToNode({ data, nodeId: 'n1', nodeName: 'Twin' });
        expect(result.namespace).toBe('twin-memory-2');
    });

    it('свободный ключ memory-2 когда memory занят другим ресурсом', () => {
        const data = branchData();
        data.nodes.n1.resources = { memory: { resource_id: 'catalog-llm' } };
        const result = attachMemoryToNode({ data, nodeId: 'n1', nodeName: 'A' });
        expect(result.resourceKey).toBe('memory-2');
    });

    it('падает на отсутствующей ноде и битых аргументах', () => {
        expect(() => attachMemoryToNode({ data: branchData(), nodeId: 'nope', nodeName: 'A' })).toThrow();
        expect(() => attachMemoryToNode({ data: branchData(), nodeId: '', nodeName: 'A' })).toThrow();
        expect(() => attachMemoryToNode({ data: branchData(), nodeId: 'n1', nodeName: '' })).toThrow();
        expect(() => attachMemoryToNode({ nodeId: 'n1', nodeName: 'A' })).toThrow();
    });
});

describe('detachMemoryFromNode', () => {
    it('удаляет memory ключ из resources ноды', () => {
        const attached = attachMemoryToNode({ data: branchData(), nodeId: 'n1', nodeName: 'A' });
        const result = detachMemoryFromNode({ data: attached.data, nodeId: 'n1', resourceKey: 'memory' });
        expect(result.detached).toBe(true);
        expect(result.data).toHaveProperty('nodes.n1.resources');
        expect(result.data).not.toHaveProperty('nodes.n1.resources.memory');
    });

    it('отсутствующий ключ — честный no-op', () => {
        const data = branchData();
        const result = detachMemoryFromNode({ data, nodeId: 'n1', resourceKey: 'memory' });
        expect(result.detached).toBe(false);
        expect(result.data).toBe(data);
    });

    it('не-memory ресурс по ключу — ошибка', () => {
        const data = branchData();
        data.nodes.n1.resources = { memory: { resource_id: 'catalog-llm' } };
        expect(() => detachMemoryFromNode({ data, nodeId: 'n1', resourceKey: 'memory' })).toThrow();
    });
});

describe('memory scanners', () => {
    it('публичный справочник и созданная рабочая память сохраняются рядом', () => {
        const data = branchData();
        const published = { resource_type: 'agent_memory', config: { publication_id: 'a-memory' } };
        const n1 = { ...data.nodes.n1, resources: { memory: published } };
        const attached = attachMemoryToNode({
            data: { ...data, nodes: { ...data.nodes, n1 } }, nodeId: 'n1', nodeName: 'A',
        });
        const nodes = attached.data.nodes;
        if (!isPlainRecord(nodes)) throw new Error('Missing graph nodes');
        const entries = flowMemoryEntries(nodes.n1);
        expect(entries.map(entry => entry.key)).toEqual(['memory', 'memory-2']);
        expect(entries.map(entry => memoryAddress(entry.resource))).toEqual(['publication:a-memory', 'a-memory']);
        expect(flowMemoryEntries(nodes.n2)).toEqual([]);
        expect(flowMemoryEntries(null)).toEqual([]);
    });

    it('flowMemoryEntries и collectMemoryNamespaces видят flow-level память', () => {
        const data = branchData();
        data.resources = {
            shared: { resource_type: 'agent_memory', config: { namespace: 'flow-brain' } },
            rag: { resource_type: 'rag', config: { namespace: 'kb-1' } },
        };
        const entries = flowMemoryEntries(data);
        expect(entries.length).toBe(1);
        expect(entries[0]!.key).toBe('shared');
        const taken = collectMemoryNamespaces(data);
        expect(taken.has('flow-brain')).toBe(true);
        expect(taken.has('kb-1')).toBe(false);
    });

    it('uniqueMemoryNamespace не трогает свободное имя', () => {
        expect(uniqueMemoryNamespace(branchData(), 'free-memory')).toBe('free-memory');
    });
});

describe('defaultResourceConfigForType agent_memory', () => {
    it('больше не пустой namespace — fallback memory-{slug(key)}', () => {
        const cfg = defaultResourceConfigForType('agent_memory', 'rAb12');
        expect(cfg).toEqual({ namespace: 'memory-rab12' });
    });
});
