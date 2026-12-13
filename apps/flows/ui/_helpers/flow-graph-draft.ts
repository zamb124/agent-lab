import { isPlainRecord } from '@platform/lib/events/payload.js';
import { readTabDocument, writeTabDocument } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';

const GRAPH_KEY = platformStorageKey('flows', 'graph_draft');

type Graph = Record<string, unknown>;
type Recovered = { status: 'missing' } | { status: 'conflict' } | { status: 'ready'; data: Graph; name: string; excludedSecrets: boolean };

export function readGraphDraft(id: string, version: string, server: Graph): Recovered {
    const saved = readTabDocument(GRAPH_KEY, id);
    if (saved === null) return { status: 'missing' };
    if (!isPlainRecord(saved) || !isPlainRecord(saved.data) || !isPlainRecord(saved.data.nodes)
        || !Array.isArray(saved.data.edges) || !isPlainRecord(saved.data.variables)
        || !isPlainRecord(saved.data.resources) || typeof saved.version !== 'string') {
        throw new Error('flows/editor: invalid graph draft');
    }
    if (saved.version !== version) return { status: 'conflict' };
    const variables = { ...saved.data.variables };
    if (!Array.isArray(saved.secretKeys)) throw new Error('flows/editor: invalid variable list');
    for (const key of saved.secretKeys) {
        if (typeof key !== 'string') throw new Error('flows/editor: invalid variable name');
        if (isPlainRecord(server.variables) && Object.hasOwn(server.variables, key)) {
            variables[key] = server.variables[key];
        }
    }
    return { status: 'ready', name: typeof saved.name === 'string' ? saved.name : '', data: { ...saved.data, variables }, excludedSecrets: saved.secretKeys.length > 0 };
}

/** Only graph fields. Never cache the response, execution input or preview snapshot. */
export function writeGraphDraft(id: string, version: string, graph: Graph, name = ''): void {
    if (!version) throw new Error('flows/editor: graph version required');
    const { nodes, edges, entry, variables, resources } = graph;
    if (!isPlainRecord(variables)) throw new Error('flows/editor: graph variables required');
    const visible = { ...variables };
    const secretKeys: string[] = [];
    for (const [name, field] of Object.entries(variables)) {
        if (isPlainRecord(field) && field.secret === true) {
            secretKeys.push(name);
            delete visible[name];
        }
    }
    writeTabDocument(GRAPH_KEY, id, { version, name, secretKeys, data: { nodes, edges, entry, variables: visible, resources } });
}

export function clearGraphDraft(id: string): void {
    writeTabDocument(GRAPH_KEY, id, null);
}
