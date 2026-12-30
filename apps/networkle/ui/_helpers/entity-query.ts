/** Entities and the notebook share the same query endpoint and filter grammar. */
export const SEARCH_MODES = ['text', 'semantic', 'hybrid'];

/** Both hybrid and semantic modes run search_similar, text uses only the database. */
export function entitySearchStages(mode: string) {
    return { semantic: mode !== 'text', rerank: mode !== 'text' };
}

function buildEntityQueryFilters(filters: Record<string, unknown>, dateField: string): Record<string, unknown> | null {
    const leaves: Record<string, unknown>[] = [];
    if (typeof filters.status === 'string' && filters.status.length > 0) {
        leaves.push({ field: 'status', op: '$eq', value: filters.status });
    }
    if (Array.isArray(filters.tags) && filters.tags.length > 0) {
        for (const tag of filters.tags) {
            if (typeof tag === 'string' && tag.length > 0) {
                leaves.push({ field: 'tags', op: '$contains', value: tag });
            }
        }
    }
    if (typeof filters.date_from === 'string' && filters.date_from.length > 0) {
        leaves.push({ field: dateField, op: '$gte', value: filters.date_from });
    }
    if (typeof filters.date_to === 'string' && filters.date_to.length > 0) {
        leaves.push({ field: dateField, op: '$lte', value: filters.date_to });
    }
    const [first, ...rest] = leaves;
    if (first === undefined) return null;
    return rest.length === 0 ? first : { $and: leaves };
}

export function buildEntityQuery(
    filters: Record<string, unknown>, dateField: 'note_date' | 'created_at',
): Record<string, unknown> {
    if (!filters || typeof filters !== 'object') {
        throw new Error('buildEntityQuery: filters required');
    }
    const body: Record<string, unknown> = {};
    if (typeof filters.namespace === 'string' && filters.namespace.length > 0) {
        body.namespace = filters.namespace;
    }
    if (typeof filters.entity_type === 'string' && filters.entity_type.length > 0) {
        body.entity_type = filters.entity_type;
    }
    if (typeof filters.entity_subtype === 'string' && filters.entity_subtype.length > 0) {
        body.entity_subtype = filters.entity_subtype;
    }
    if (typeof filters.q === 'string' && filters.q.length > 0) {
        body.query = filters.q;
    }
    if (typeof filters.search_mode === 'string' && filters.search_mode.length > 0) {
        body.search_mode = filters.search_mode;
    }
    const dsl = buildEntityQueryFilters(filters, dateField);
    if (dsl !== null) body.filters = dsl;
    return body;
}
