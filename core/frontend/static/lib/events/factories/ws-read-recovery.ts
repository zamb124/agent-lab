import { CoreEvents, type EffectCtx, type PlatformEvent } from '../contract.js';
import { WsConnectionError } from '../effects/ws.effect.js';
import { isPlainRecord } from '../payload.js';
import { freeze } from './_internal.js';

interface Read {
    readonly id: string;
    readonly type: string;
    readonly payload: unknown;
    readonly key: string | undefined;
    readonly failed: boolean;
    readonly reconnected: boolean;
}

export interface WsReadSlice {
    readonly wsReads?: readonly Read[];
}

interface ReadSpec {
    requested: string;
    outcomes: readonly string[];
    key?: (event: PlatformEvent) => string | undefined;
}

const scopeChanges = new Set<string>([
    CoreEvents.AUTH_LOGGED_OUT, CoreEvents.AUTH_UNAUTHORIZED, CoreEvents.AUTH_ASSUMED_ANONYMOUS,
    CoreEvents.AUTH_LOGIN_SUCCEEDED, CoreEvents.AUTH_COMPANY_SWITCHED, CoreEvents.UI_NAMESPACE_CHANGED,
    CoreEvents.ROUTER_ROUTE_CHANGED, CoreEvents.ROUTER_NOT_FOUND,
]);

// A server failure can have the same code as a local transport error.
export function readFailure(error: unknown) {
    return error instanceof WsConnectionError ? { retryOnConnect: true } : {};
}

/** The bus owns the pending reads. Factory definitions may be shared by several buses. */
export function wsReadRecovery(
    select: (state: Record<string, unknown>) => WsReadSlice,
    specs: readonly ReadSpec[],
    invalidate: readonly string[] = [],
) {
    const requests = new Map(specs.map(spec => [spec.requested, spec]));
    const outcomes = new Map(specs.flatMap(spec => spec.outcomes.map(type => [type, spec] as const)));

    function reduce<S extends WsReadSlice>(state: S, event: PlatformEvent): S {
        const previous = state.wsReads;
        const spec = requests.get(event.type);
        if (spec) {
            const key = spec.key?.(event);
            const reads = previous ? previous.filter(read => read.type !== event.type || read.key !== key) : [];
            reads.push(freeze({ id: event.id, type: event.type, payload: event.payload, key, failed: false, reconnected: false }));
            return freeze({ ...state, wsReads: freeze(reads) });
        }
        if (!previous?.length) return state;
        if (scopeChanges.has(event.type) || invalidate.includes(event.type)) {
            return freeze({ ...state, wsReads: freeze([]) });
        }
        if (event.type === CoreEvents.WS_TERMINAL_LOOKUP_STARTED) {
            // Connecting to send a queued RPC does not count as recovery after its delivery.
            const sent = previous.find(read => read.id === event.meta.causation_id);
            if (!sent?.reconnected) return state;
            const reads = previous.map(read => read === sent ? freeze({ ...read, reconnected: false }) : read);
            return freeze({ ...state, wsReads: freeze(reads) });
        }
        if (event.type === CoreEvents.WS_CONNECTED || event.type === CoreEvents.WS_DISCONNECTED) {
            // Reconnection may precede the failure (suspended tab or terminal lookup).
            const reconnected = event.type === CoreEvents.WS_CONNECTED;
            return freeze({ ...state, wsReads: freeze(previous.map(read => freeze({ ...read, reconnected }))) });
        }
        const outcome = outcomes.get(event.type);
        if (!outcome) return state;
        // An external update without a request ID supersedes a failure for the same key.
        const cause = event.meta.causation_id;
        const key = cause === null ? outcome.key?.(event) : undefined;
        const current = previous.find(read => read.type === outcome.requested
            && (cause === null ? read.failed && read.key === key : read.id === cause));
        if (!current) return state;
        const reads = previous.filter(read => read !== current);
        if (cause !== null && isPlainRecord(event.payload) && event.payload.retryOnConnect === true) {
            reads.push(freeze({ ...current, failed: true }));
        }
        return freeze({ ...state, wsReads: freeze(reads) });
    }

    // Run after domain-specific resync. A new request replaces its predecessor synchronously.
    function resume(event: PlatformEvent, ctx: EffectCtx): void {
        if (event.type !== CoreEvents.WS_CONNECTED
            && !(outcomes.has(event.type) && isPlainRecord(event.payload) && event.payload.retryOnConnect === true)) return;
        const root = ctx.getState();
        if (!isPlainRecord(root)) return;
        const reads = select(root).wsReads;
        if (!reads) return;
        for (const read of reads) {
            if (read.failed && read.reconnected) {
                ctx.dispatch(read.type, read.payload, { source: 'system', causation_id: read.id });
            }
        }
    }

    return { reduce, resume };
}
