export const SEARCH_MODES = [
    { key: 'quick', icon: 'search', label: 'landing.search_page.mode_quick' },
    { key: 'deep', icon: 'layers', label: 'landing.search_page.mode_deep' },
    { key: 'research', icon: 'sparkle', label: 'landing.search_page.mode_research' },
] as const;

export type PublicSearchMode = typeof SEARCH_MODES[number]['key'];
export interface SearchTurn {
    query: string;
    mode: PublicSearchMode;
}

export const SEARCH_QUERY_LIMIT = 500;
export const SEARCH_HISTORY_LIMIT = 4;

export function isPublicSearchMode(value: unknown): value is PublicSearchMode {
    return SEARCH_MODES.some(({ key }) => key === value);
}

// Only user questions belong in shareable URLs. Answers and attachments never do.
export function publicSearchUrl(turn: SearchTurn, trail: readonly SearchTurn[] = []): string {
    const params = new URLSearchParams({ q: turn.query, mode: turn.mode });
    for (const item of trail) params.append('prev', item.mode + ':' + item.query);
    return '?' + params.toString();
}

export function parseSearchRoute(search: string) {
    const params = new URLSearchParams(search);
    const query = params.get('q');
    const mode = params.get('mode');
    const turn: SearchTurn = {
        query: query === null ? '' : query.trim().slice(0, SEARCH_QUERY_LIMIT),
        mode: isPublicSearchMode(mode) ? mode : 'quick',
    };
    const trail: SearchTurn[] = [];
    for (const item of params.getAll('prev').slice(-SEARCH_HISTORY_LIMIT)) {
        const separator = item.indexOf(':');
        const priorMode = item.slice(0, separator);
        const question = item.slice(separator + 1).trim();
        if (separator > 0 && isPublicSearchMode(priorMode) && question && question.length <= SEARCH_QUERY_LIMIT) {
            trail.push({ query: question, mode: priorMode });
        }
    }
    return { turn, trail };
}

export function extendSearchTrail(trail: readonly SearchTurn[], current: SearchTurn, target: SearchTurn): SearchTurn[] {
    return fitSearchTrail([...trail, { query: current.query, mode: current.mode }], target);
}

export function fitSearchTrail(trail: readonly SearchTurn[], target: SearchTurn): SearchTurn[] {
    const next = [...trail];
    // Keep the topic and the latest refinements within a single request line.
    while (next.length > SEARCH_HISTORY_LIMIT || (next.length > 1 && publicSearchUrl(target, next).length > 7000)) {
        next.splice(next.length === 2 ? 0 : 1, 1);
    }
    return next;
}

// The visible trail is bounded. Preserve each exact parent URL in memory so an
// omitted intermediate step never changes the identity of a saved answer.
export function parentSearchRoutes(
    turn: SearchTurn, trail: readonly SearchTurn[], previous: string, parents: readonly string[],
): string[] {
    const defaults = trail.map((item, index) => publicSearchUrl(item, trail.slice(0, index)));
    if (!previous || !trail.length) return defaults;
    const prior = parseSearchRoute(previous);
    const route = publicSearchUrl(turn, trail);
    // Both an edit and a follow-up can shorten the trail. Match the same projection
    // as the URL builder, keeping the original topic and the latest parents.
    const editing = route === publicSearchUrl(turn, fitSearchTrail(prior.trail, turn));
    if (!editing && route !== publicSearchUrl(turn, extendSearchTrail(prior.trail, prior.turn, turn))) return defaults;
    const urls = editing ? parents : [...parents, previous];
    if (trail.length === 1) return urls.slice(-1);
    return urls.slice(0, 1).concat(urls.slice(1 - trail.length));
}
