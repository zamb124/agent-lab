/**
 * Живая память сессии: банки из interface.memory_banks и поток memory-событий
 * (recall/retain артефакты всех задач) — самодостаточные данные для мозга чата
 * в любом варианте: internal, drawer, embed. Ничего кроме A2A-стрима не нужно.
 */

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
    /** Recall — один логический на сессию, компани-вайд: все банки разделяют событие. */
    namespaces: string[];
    hitCount: number;
    writtenCount: number;
    entities: Array<{ name: string; entityType: string }>;
    channels: string[];
}

/** Банки памяти из interface-ответа: показываются мозгом в шапке каждого чата. */
export function memoryBanksOfInterface(iface: unknown): MemoryBankInfo[] {
    if (!isPlainRecord(iface)) return [];
    const raw = iface.memory_banks;
    if (!Array.isArray(raw)) return [];
    const banks: MemoryBankInfo[] = [];
    for (const entry of raw) {
        if (!isPlainRecord(entry)) continue;
        const namespace = typeof entry.namespace === 'string' ? entry.namespace : '';
        if (namespace === '') continue;
        const name = typeof entry.name === 'string' && entry.name.trim() !== '' ? entry.name : namespace;
        banks.push({ namespace, name });
    }
    return banks;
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
            const entities: Array<{ name: string; entityType: string }> = [];
            if (Array.isArray(payload.top)) {
                for (const item of payload.top) {
                    if (!isPlainRecord(item) || typeof item.name !== 'string' || item.name === '') continue;
                    entities.push({
                        name: item.name,
                        entityType: typeof item.entity_type === 'string' ? item.entity_type : '',
                    });
                }
            }
            const namespaces: string[] = [];
            if (Array.isArray(payload.namespaces)) {
                for (const entry of payload.namespaces) {
                    if (typeof entry === 'string' && entry !== '') namespaces.push(entry);
                }
            }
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
