import { html, nothing, type ReactiveControllerHost, type TemplateResult } from 'lit';
import { AsyncDirective, directive } from 'lit/async-directive.js';

const CHANGE_MS = 20_000;

/** Keep highlights by resource identity, including arrivals in lists and virtualized rows. */
export class ChangedEntries {
    private readonly timers = new Map<string, number>();
    private reveal: string | undefined;

    constructor(private readonly host: ReactiveControllerHost) {
        host.addController(this);
    }

    private scope: string | undefined;
    private previous: Map<string, string> | undefined;
    private source: readonly unknown[] | undefined;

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
        for (const row of rows) {
            const key = keyOf(row);
            const value = valueOf(row);
            next.set(key, value);
            if (this.previous && this.previous.get(key) !== value) this.highlight(key);
        }
        for (const key of this.timers.keys()) {
            if (next.has(key)) continue;
            window.clearTimeout(this.timers.get(key));
            this.timers.delete(key);
            if (this.reveal === key) this.reveal = undefined;
        }
        this.previous = next;
        this.source = rows;
    }

    mark(key: string) {
        this.highlight(key);
        this.host.requestUpdate();
    }

    private highlight(key: string) {
        window.clearTimeout(this.timers.get(key));
        this.reveal = key;
        this.timers.set(key, window.setTimeout(() => {
            this.timers.delete(key);
            if (this.reveal === key) this.reveal = undefined;
            this.host.requestUpdate();
        }, CHANGE_MS));
    }

    has(key: string) { return this.timers.has(key); }

    revealOnce(find: (key: string) => HTMLElement | null | undefined) {
        const entry = this.reveal && find(this.reveal);
        if (!entry) return;
        this.reveal = undefined;
        entry.scrollIntoView({block: 'nearest', inline: 'nearest'});
    }

    clear() {
        for (const timer of this.timers.values()) window.clearTimeout(timer);
        this.timers.clear();
        this.scope = this.source = this.previous = undefined;
        this.reveal = undefined;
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
    private timer: number | undefined;
    private view: ChangeView | undefined;
    private pending: string | undefined;

    override render(id: string | undefined, value: string, view?: ChangeView, snapshot?: Snapshot) {
        const sameRecord = !!id && id === this.owner;
        if (!sameRecord || value !== this.current) {
            window.clearTimeout(this.timer);
            this.timer = undefined;
            this.before = sameRecord && this.snapshot && this.current && this.pending !== value
                ? {text: this.current, snapshot: this.snapshot} : undefined;
            this.pending = undefined;
            this.owner = id;
            this.current = value;
            if (sameRecord) {
                this.timer = window.setTimeout(() => {
                    this.timer = undefined;
                    if (this.isConnected) this.setValue(this.content());
                }, CHANGE_MS);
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
        window.clearTimeout(this.timer);
        this.timer = undefined;
        this.owner = this.pending = undefined;
        this.before = this.snapshot = undefined;
    }

    protected override reconnected() { this.setValue(this.content()); }
}

export const changeHighlight = directive(ChangeHighlight);
