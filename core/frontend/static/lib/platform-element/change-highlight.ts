import { html, nothing, type ReactiveControllerHost, type TemplateResult } from 'lit';
import type { ResourceCollectionSlice } from '../events/factories/resource-collection.js';
import { AsyncDirective, directive } from 'lit/async-directive.js';

const CHANGE_MS = 20_000;

// One visibility listener and one clock per UI, regardless of how many rows changed.
// Callbacks are ordered by deadline because all highlights have the same lifetime.
const pending = new Map<() => void, number>();
let timer: number | undefined;
let pausedAt: number | undefined;

function schedule() {
    window.clearTimeout(timer);
    timer = undefined;
    if (!pending.size) {
        document.removeEventListener('visibilitychange', visibility);
        pausedAt = undefined;
        return;
    }
    if (pausedAt !== undefined) return;
    const deadline = pending.values().next().value;
    if (deadline !== undefined) timer = window.setTimeout(expire, Math.max(0, deadline - performance.now()));
}

function expire() {
    const now = performance.now();
    for (const [finish, deadline] of pending) {
        if (deadline > now) break;
        pending.delete(finish);
        finish();
    }
    schedule();
}

function visibility() {
    if (document.hidden) {
        pausedAt ??= performance.now();
    } else if (pausedAt !== undefined) {
        const elapsed = performance.now() - pausedAt;
        for (const [finish, deadline] of pending) pending.set(finish, deadline + elapsed);
        pausedAt = undefined;
    }
    schedule();
}

function highlightUntilTimeout(finish: () => void) {
    if (!pending.size) {
        document.addEventListener('visibilitychange', visibility);
        if (document.hidden) pausedAt = performance.now();
    }
    pending.set(finish, (pausedAt ?? performance.now()) + CHANGE_MS);
    if (pending.size === 1) schedule();
    return () => {
        if (pending.delete(finish) && !pending.size) schedule();
    };
}

/** Keep highlights by resource identity, including arrivals in lists and virtualized rows. */
export class ChangedEntries {
    private readonly timers = new Map<string, () => void>();
    private readonly reveal = new Set<string>();
    private readonly missing = new Set<string>();
    private stopNotice: (() => void) | undefined;

    get removedCount() { return this.missing.size; }

    /** Only report a change in membership. Losing visibility does not prove deletion. */
    removalNotice(label: string) {
        return this.removedCount ? html`<span role="status" data-list-removal data-remote-change>
            ${label} · ${this.removedCount}
        </span>` : nothing;
    }

    private clearNotice() {
        this.stopNotice?.();
        this.stopNotice = undefined;
        this.missing.clear();
    }

    constructor(private readonly host: ReactiveControllerHost) {
        host.addController(this);
    }

    private scope: string | undefined;
    private previous: Map<string, string> | undefined;
    private source: readonly unknown[] | undefined;

    /** List queries include the active filter. A refresh uses a new request ID, but keeps its scope. */
    observeList<T>(tenant: string, state: ResourceCollectionSlice<T>, key: keyof T, fields: readonly (keyof T)[]) {
        const {lastListQuery, loading, refreshing, error, items} = state;
        if (!lastListQuery || loading || refreshing || error) return;
        this.observe(JSON.stringify([tenant, lastListQuery.payload]), items,
            row => String(row[key]), row => JSON.stringify(fields.map(field => row[field])));
    }

    /** Compare complete, immutable snapshots before filtering or virtualization.
     * Skip pending loads. A different tenant, query or parent starts a fresh baseline.
     * Call during rendering, so no additional subscriptions or update cycle are needed.
     */
    observe<T>(scope: string, rows: readonly T[], keyOf: (row: T) => string, valueOf: (row: T) => string) {
        if (scope !== this.scope) {
            this.clear();
            this.scope = scope;
        }
        if (rows === this.source) return;
        const next = new Map<string, string>();
        let freshBatch = true;
        for (const row of rows) {
            const key = keyOf(row);
            const value = valueOf(row);
            next.set(key, value);
            if (this.previous && this.previous.get(key) !== value) {
                if (freshBatch) this.reveal.clear();
                freshBatch = false;
                this.highlight(key);
            }
        }
        for (const key of this.timers.keys()) {
            if (next.has(key)) continue;
            this.timers.get(key)?.();
            this.timers.delete(key);
            this.reveal.delete(key);
        }
        if (this.previous) {
            for (const key of this.missing) if (next.has(key)) this.missing.delete(key);
            const retained = this.missing.size;
            for (const key of this.previous.keys()) if (!next.has(key)) this.missing.add(key);
            if (!this.missing.size) this.clearNotice();
            else if (this.missing.size > retained) {
                this.stopNotice?.();
                this.stopNotice = highlightUntilTimeout(() => {
                    this.clearNotice();
                    this.host.requestUpdate();
                });
            }
        }
        this.previous = next;
        this.source = rows;
    }

    mark(key: string) {
        this.reveal.clear();
        this.highlight(key);
        this.host.requestUpdate();
    }

    private highlight(key: string) {
        this.timers.get(key)?.();
        this.reveal.add(key);
        this.timers.set(key, highlightUntilTimeout(() => {
            this.timers.delete(key);
            this.reveal.delete(key);
            this.host.requestUpdate();
        }));
    }

    has(key: string) { return this.timers.has(key); }

    /** Reveal one rendered row from the latest batch. Filters can hide other matches. */
    revealOnce(find: (key: string) => HTMLElement | null | undefined, expand?: (key: string) => void) {
        for (const key of this.reveal) {
            const entry = find(key);
            if (!entry) continue;
            this.reveal.clear();
            entry.scrollIntoView({block: 'nearest', inline: 'nearest'});
            return;
        }
        const first = this.reveal.values().next().value;
        if (first !== undefined) expand?.(first);
    }

    clear() {
        for (const cancel of this.timers.values()) cancel();
        this.timers.clear();
        this.clearNotice();
        this.scope = this.source = this.previous = undefined;
        this.reveal.clear();
    }

    hostDisconnected() { this.clear(); }
}

interface Snapshot {
    label: string;
    version: string | undefined;
    restore: (expectedVersion: string) => Promise<boolean>;
}

type ChangeView = (highlight: boolean, undo: TemplateResult | typeof nothing) => TemplateResult;

/** Keep one visible revision. A reused list row or a detached editor cannot undo another record. */
class ChangeHighlight extends AsyncDirective {
    private owner: string | undefined;
    private current: string | undefined;
    private before: {text: string; snapshot: Snapshot} | undefined;
    private snapshot: Snapshot | undefined;
    private timer: (() => void) | undefined;
    private view: ChangeView | undefined;
    private pending: string | undefined;

    override render(id: string | undefined, value: string, view?: ChangeView, snapshot?: Snapshot) {
        const sameRecord = !!id && id === this.owner;
        if (!sameRecord || value !== this.current) {
            this.timer?.();
            this.timer = undefined;
            this.before = sameRecord && this.snapshot && this.current && this.pending !== value
                ? {text: this.current, snapshot: this.snapshot} : undefined;
            this.pending = undefined;
            this.owner = id;
            this.current = value;
            if (sameRecord) {
                this.timer = highlightUntilTimeout(() => {
                    this.timer = undefined;
                    if (this.isConnected) this.setValue(this.content());
                });
            }
        }
        this.view = view;
        this.snapshot = snapshot;
        if (!snapshot) this.before = undefined;
        return this.content();
    }

    private content(): TemplateResult | boolean {
        const highlight = this.timer !== undefined;
        if (!this.view) return highlight;
        const previous = this.before;
        const version = this.snapshot?.version;
        const undo = previous && version ? html`<button type="button" class="restore-change"
            aria-label=${previous.snapshot.label} title=${previous.snapshot.label + ' · ' + previous.text}
            ?disabled=${this.pending !== undefined}
            @click=${async (event: Event) => {
                event.stopPropagation();
                if (this.pending !== undefined || previous !== this.before || version !== this.snapshot?.version) return;
                this.pending = previous.text;
                this.setValue(this.content());
                try {
                    const ok = await previous.snapshot.restore(version);
                    if (ok && this.isConnected && this.before === previous) {
                        this.before = undefined;
                        this.setValue(this.content());
                    }
                } finally {
                    if (this.isConnected && this.before === previous) {
                        this.pending = undefined;
                        this.setValue(this.content());
                    }
                }
            }}><platform-icon name="rotate-ccw" size="15"></platform-icon></button>` : nothing;
        return this.view(highlight, undo);
    }

    protected override disconnected() {
        this.timer?.();
        this.timer = undefined;
        this.owner = this.pending = undefined;
        this.before = this.snapshot = undefined;
    }

    protected override reconnected() { this.setValue(this.content()); }
}

export const changeHighlight = directive(ChangeHighlight);
