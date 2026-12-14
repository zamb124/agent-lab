import { isPlainRecord } from '../../events/payload.js';
import { firstDataFromParts } from '../../a2a/parts.js';
import type { FlowUiTask } from './conversation.js';

export interface MemoryBankInfo {
    namespace: string;
    name: string;
}

export interface MemoryActivityEvent {
    id: string;
    kind: 'recall' | 'retain';
    namespace: string;
    namespaces: string[];
    hitCount: number;
    writtenCount: number;
    entities: Array<{ name: string; entityType: string; id?: string; sourceUrl?: string }>;
    channels: string[];
}

/** Банки памяти из interface-ответа: показываются мозгом в шапке каждого чата. */
export function memoryBanksOfInterface(iface: unknown): MemoryBankInfo[] {
    if (!isPlainRecord(iface) || !Array.isArray(iface.memory_banks)) return [];
    return iface.memory_banks.flatMap(entry => {
        if (!isPlainRecord(entry) || typeof entry.namespace !== 'string' || !entry.namespace) return [];
        const name = typeof entry.name === 'string' && entry.name.trim() ? entry.name : entry.namespace;
        return [{ namespace: entry.namespace, name }];
    });
}

/** Все memory-события сессии в порядке задач — пульс мозга и живая лента панели. */
export function memoryActivityOfTasks(tasks: readonly FlowUiTask[]): MemoryActivityEvent[] {
    const events: MemoryActivityEvent[] = [];
    for (const task of tasks) {
        const artifacts = Array.isArray(task.artifacts) ? task.artifacts : [];
        for (const artifact of artifacts) {
            if (!isPlainRecord(artifact) || typeof artifact.name !== 'string') continue;
            const name = artifact.name;
            const isRecall = name.startsWith('memory:recall:');
            const isRetain = name.startsWith('memory:retain:');
            if (!isRecall && !isRetain) continue;
            const payload = firstDataFromParts(artifact.parts);
            if (!isPlainRecord(payload)) continue;
            const entities: MemoryActivityEvent['entities'] = [];
            for (const item of Array.isArray(payload.top) ? payload.top : []) {
                if (!isPlainRecord(item) || typeof item.name !== 'string' || !item.name) continue;
                const hit: MemoryActivityEvent['entities'][number] = {
                    name: item.name, entityType: typeof item.entity_type === 'string' ? item.entity_type : '',
                };
                if (typeof item.entity_id === 'string' && item.entity_id) hit.id = item.entity_id;
                if (typeof item.source_url === 'string' && /^https?:\/\//i.test(item.source_url)) hit.sourceUrl = item.source_url;
                entities.push(hit);
            }
            const namespaces = Array.isArray(payload.namespaces)
                ? payload.namespaces.filter((entry): entry is string => typeof entry === 'string' && !!entry) : [];
            events.push({
                id: typeof artifact.artifactId === 'string' ? artifact.artifactId : name,
                kind: isRecall ? 'recall' : 'retain',
                namespace: typeof payload.namespace === 'string' ? payload.namespace : '',
                namespaces,
                hitCount: typeof payload.hit_count === 'number' ? payload.hit_count : 0,
                writtenCount: typeof payload.written_count === 'number' ? payload.written_count : 0,
                entities,
                channels: isPlainRecord(payload.channels) ? Object.keys(payload.channels) : [],
            });
        }
    }
    return events;
}
