import type { MemoryBankPolicy, MemoryPublication, MemoryRecallRequest, PublicationRecallRequest } from '@platform/lib/events/wire/networkle.gen.js';
import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';

type Config = Readonly<Record<string, unknown>>;

export function isPublication(bank: MemoryPublication | MemoryBankPolicy): bank is MemoryPublication {
    return typeof bank.publication_id === 'string';
}

/** Selection follows the publication across releases. A preview pins the displayed revision. */
export function memoryBankAddress(config: Config): string {
    if (typeof config.publication_id === 'string') return `publication:${config.publication_id}`;
    return typeof config.namespace === 'string' ? config.namespace : '';
}

export type MemorySearch = { operation: 'recall'; payload: MemoryRecallRequest }
    | { operation: 'read'; payload: PublicationRecallRequest };

export function memoryReadScope(config: Config): NonNullable<MemoryRecallRequest['read_scope']> {
    const scope = config.read_scope;
    if (scope === 'bank' || scope === 'company' || scope === 'bank_and_personal') return scope;
    return config.capture_scope === 'user' ? 'bank_and_personal' : 'bank';
}

/** Shared by the copied HTTP command and the interactive WS request. */
export function memorySearch(config: Config, query: string, now = Date.now()): MemorySearch {
    const bank = typeof config.namespace === 'string' ? config.namespace.trim() : '';
    const publication = typeof config.publication_id === 'string' ? config.publication_id.trim() : '';
    if (Boolean(bank) === Boolean(publication)) throw new Error('Expected a single memory destination');
    const options: Pick<MemoryRecallRequest, 'query' | 'budget' | 'max_tokens'> = { query };
    const budget = config.recall_budget;
    if (budget === 'narrow' || budget === 'standard' || budget === 'wide') options.budget = budget;
    if (typeof config.max_tokens === 'number') options.max_tokens = config.max_tokens;
    if (publication) {
        const payload: PublicationRecallRequest = { publication_id: publication, ...options };
        if (typeof config.revision === 'number') payload.revision = config.revision;
        return { operation: 'read', payload };
    }
    const payload: MemoryRecallRequest = {
        namespace: bank, ...options, read_scope: memoryReadScope(config), include_source: config.include_sources !== false,
    };
    if (typeof config.freshness_days === 'number' && config.freshness_days >= 1) {
        payload.occurred_start = utcFromMilliseconds(now - Math.round(config.freshness_days * 86_400_000));
        payload.occurred_end = utcFromMilliseconds(now);
    }
    return { operation: 'recall', payload };
}

export function memoryCurl(origin: string, request?: MemorySearch): string {
    const { operation, payload } = request ?? { operation: 'catalog', payload: {} };
    // The payload is a single quoted shell argument. Keep apostrophes inside JSON.
    const data = JSON.stringify(payload).replaceAll("'", '\\u0027');
    const url = new URL('/networkle/api/v1/memory/' + operation, origin);
    return [
        `curl --fail-with-body -sS '${url.href}'`,
        '  -H "Authorization: Bearer ${PLATFORM_TOKEN:?Set PLATFORM_TOKEN}"',
        "  -H 'Content-Type: application/json'",
        `  --data '${data}'`,
    ].join(' \\' + '\n');
}

/** The params object of an MCP tools/call. The client owns transport, auth and request IDs. */
export function memoryToolCall(request: MemorySearch): string {
    return JSON.stringify({ name: 'networkle_memory_' + request.operation, arguments: request.payload }, null, 2);
}
