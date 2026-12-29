/**
 * Декодер A2A Parts по ``mediaType`` и применение RFC 6902 к проекции state.
 *
 * ``text`` → текст; ``url`` → файл; ``data`` без mediaType → произвольный JSON
 * платформенного артефакта (tool_call, node_start, operator_files, …);
 * ``application/json`` → snapshot state; ``application/json-patch+json`` → патч;
 * ``application/vnd.platform.ui+json`` → событие интерфейса. Любой другой
 * mediaType у ``data`` Part — ошибка протокола.
 */

import {
    FLOW_UI_ACTION_MEDIA_TYPE,
    FLOW_UI_MEDIA_TYPE,
    JSON_MEDIA_TYPE,
    JSON_PATCH_MEDIA_TYPE,
} from './constants.js';

export type A2aPartObject = Record<string, unknown>;

export interface A2aDecodedFile {
    url: string;
    mediaType: string;
    filename: string;
}

/** Allow only public compaction counters through the A2A boundary. */
export function decodeCompaction(data: A2aPartObject) {
    const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : 0;
    const running = data.running === true;
    const percent = count(data.percent);
    return {
        running,
        ...(running && percent > 0 && percent < 100 ? { percent } : {}),
        summarized: count(data.summarized_messages),
        retained: count(data.retained_messages),
        omitted: count(data.omitted_messages),
        changed: count(data.changed_tool_results),
    };
}

export type A2aDecodedPart =
    | { kind: 'text'; text: string }
    | { kind: 'file'; file: A2aDecodedFile }
    | { kind: 'raw'; raw: unknown; mediaType: string }
    | { kind: 'data'; value: unknown }
    | { kind: 'json'; value: Record<string, unknown> }
    | { kind: 'json_patch'; operations: unknown[] }
    | { kind: 'ui'; event: Record<string, unknown> }
    | { kind: 'ui_action'; action: Record<string, unknown> };

export interface A2aJsonPatchOperation extends Record<string, unknown> {
    op: string;
    path: string;
    value?: unknown;
}

function isObject(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function decodePart(part: unknown): A2aDecodedPart {
    if (!isObject(part)) throw new Error('flow-ui: Part must be an object');
    if (typeof part.text === 'string') return { kind: 'text', text: part.text };
    if (typeof part.url === 'string') {
        return {
            kind: 'file',
            file: {
                url: part.url,
                mediaType: typeof part.mediaType === 'string' ? part.mediaType : '',
                filename: typeof part.filename === 'string' ? part.filename : '',
            },
        };
    }
    if (part.raw !== undefined) {
        return {
            kind: 'raw',
            raw: part.raw,
            mediaType: typeof part.mediaType === 'string' ? part.mediaType : '',
        };
    }
    if (!('data' in part)) throw new Error('flow-ui: Part has neither text, url, raw nor data');
    const mediaType = typeof part.mediaType === 'string' ? part.mediaType : '';
    if (mediaType === '') return { kind: 'data', value: part.data };
    if (mediaType === JSON_MEDIA_TYPE) {
        if (!isObject(part.data)) throw new Error('flow-ui: state snapshot must be an object');
        return { kind: 'json', value: part.data };
    }
    if (mediaType === JSON_PATCH_MEDIA_TYPE) {
        if (!Array.isArray(part.data)) throw new Error('flow-ui: json patch must be an array');
        return { kind: 'json_patch', operations: part.data };
    }
    if (mediaType === FLOW_UI_MEDIA_TYPE) {
        if (!isObject(part.data) || (part.data.kind !== 'render' && part.data.kind !== 'navigate')) {
            throw new Error('flow-ui: ui event must be render or navigate');
        }
        return { kind: 'ui', event: part.data };
    }
    if (mediaType === FLOW_UI_ACTION_MEDIA_TYPE) {
        if (!isObject(part.data) || typeof part.data.action !== 'string') {
            throw new Error('flow-ui: ui action part requires action');
        }
        return { kind: 'ui_action', action: part.data };
    }
    throw new Error(`flow-ui: unsupported Part mediaType ${JSON.stringify(mediaType)}`);
}

export function decodeParts(parts: unknown): A2aDecodedPart[] {
    return (Array.isArray(parts) ? parts : []).map(decodePart);
}

export function textFromParts(parts: unknown): string {
    let text = '';
    for (const part of Array.isArray(parts) ? parts : []) {
        if (isObject(part) && typeof part.text === 'string') text += part.text;
    }
    return text;
}

export function filesFromParts(parts: unknown): A2aDecodedFile[] {
    return decodeParts(parts)
        .filter((decoded): decoded is { kind: 'file'; file: A2aDecodedFile } => decoded.kind === 'file')
        .map((decoded) => decoded.file);
}

export function firstDataFromParts(parts: unknown): unknown {
    for (const part of Array.isArray(parts) ? parts : []) {
        if (isObject(part) && 'data' in part) return part.data;
    }
    return null;
}

function pointerSegments(pointer: string): string[] {
    if (pointer === '') return [];
    if (!pointer.startsWith('/')) throw new Error(`flow-ui: invalid JSON pointer ${JSON.stringify(pointer)}`);
    return pointer.slice(1).split('/').map((segment) => segment.replace(/~1/g, '/').replace(/~0/g, '~'));
}

function cloneJson(value: unknown): unknown {
    if (value === undefined) return undefined;
    const parsed: unknown = JSON.parse(JSON.stringify(value));
    return parsed;
}

function setJsonField(parent: Record<string, unknown>, key: string, value: unknown): void {
    // All JSON pointer segments are data, including "__proto__".
    Object.defineProperty(parent, key, { value, writable: true, enumerable: true, configurable: true });
}

/** Persistent JSON state. Only the ancestors of a changed path need new identities. */
export function applyJsonPatch(target: Record<string, unknown>, operations: unknown): Record<string, unknown> {
    if (!isObject(target)) throw new Error('flow-ui: json patch target must be an object');
    if (!Array.isArray(operations)) throw new Error('flow-ui: json patch operations must be an array');
    let result = { ...target };
    const owned = new WeakSet<object>();
    for (const operation of operations) {
        if (!isObject(operation) || typeof operation.path !== 'string') {
            throw new Error('flow-ui: json patch operation requires path');
        }
        if (operation.op !== 'add' && operation.op !== 'replace' && operation.op !== 'remove') {
            throw new Error(`flow-ui: unsupported json patch op ${JSON.stringify(operation.op)}`);
        }
        const segments = pointerSegments(operation.path);
        if (segments.length === 0) {
            if (operation.op === 'remove') throw new Error('flow-ui: json patch cannot remove document root');
            const root = cloneJson(operation.value);
            if (!isObject(root)) throw new Error('flow-ui: json patch root value must be an object');
            result = root;
            continue;
        }
        let parent = result;
        for (const segment of segments.slice(0, -1)) {
            const child = Object.prototype.hasOwnProperty.call(parent, segment) ? parent[segment] : undefined;
            if (isObject(child) && owned.has(child)) {
                parent = child;
                continue;
            }
            if (!isObject(child) && operation.op === 'remove') {
                throw new Error(`flow-ui: json patch path ${operation.path} does not exist`);
            }
            const branch = isObject(child) ? { ...child } : {};
            owned.add(branch);
            setJsonField(parent, segment, branch);
            parent = branch;
        }
        const key = segments[segments.length - 1];
        if (key === undefined) throw new Error(`flow-ui: json patch path ${operation.path} is empty`);
        if (operation.op === 'remove') {
            if (!Object.prototype.hasOwnProperty.call(parent, key)) {
                throw new Error(`flow-ui: json patch path ${operation.path} does not exist`);
            }
            delete parent[key];
        } else {
            setJsonField(parent, key, cloneJson(operation.value));
        }
    }
    return result;
}


/** Apply one state delta from the shared A2A wire format. */
export function applyStateParts(state: Record<string, unknown>, parts: unknown): Record<string, unknown> {
    for (const part of Array.isArray(parts) ? parts : []) {
        const decoded = decodePart(part);
        if (decoded.kind === 'json') state = decoded.value;
        else if (decoded.kind === 'json_patch') state = applyJsonPatch(state, decoded.operations);
        else throw new Error('flow-ui: state artifact accepts only json snapshot or json patch');
    }
    return state;
}
