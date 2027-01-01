import { css, html, nothing, type PropertyValues } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { changeLineStyles, codeBlock } from '../styles/shared/code.styles.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { buildLineDiff, type LineDiffRow } from '../utils/line-diff.js';
import './platform-button.js';
import './platform-icon.js';

export interface DraftChange {
    label: string;
    description?: string;
    before?: string;
    after?: string;
    sourceCode?: boolean;
}

export interface CodePreview {
    rows: readonly LineDiffRow[];
    /** One-based line in the original document. lines + 1 denotes an insertion at EOF. */
    line: number;
}

function changeLines(rows: readonly LineDiffRow[]): number[] {
    const lines: number[] = [];
    let line = 1;
    for (const [index, row] of rows.entries()) {
        if (row.kind !== 'same' && (!index || rows[index - 1]?.kind === 'same')) lines.push(line);
        if (row.kind !== 'added') line++;
    }
    return lines;
}

type Decision = 'accepted' | 'rejected' | 'cancelled' | 'stale';
type Comparison = DraftChange & { rows: LineDiffRow[] };
const hosts = new WeakMap<object, PlatformDraftReview>();

/** One visible editor owns one immutable revision. Closing or replacing it invalidates a pending decision. */
export function reviewChanges(revision: object, changes: readonly DraftChange[], signal: AbortSignal) {
    const host = hosts.get(revision);
    if (!host?.isConnected || host.revision !== revision) throw new Error('Reopen the selected editor to review changes.');
    return host.present(changes, signal);
}

export class PlatformDraftReview extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        revision: { attribute: false },
        previewCode: { attribute: false },
        active: { type: Boolean, reflect: true },
    };
    declare revision?: object;
    declare previewCode?: (preview?: CodePreview) => void;
    private lines: number[] = [];
    private current = 0;
    declare active: boolean;
    private finish: ((result: Decision) => void) | undefined;
    private changes: Comparison[] = [];
    static override styles = [
        PlatformElement.styles, surfaceActionStyles, changeLineStyles,
        css`
            :host { display: none; }
            :host([active]) {
                display: block;
                container-type: inline-size;
                min-width: 0;
                flex: none;
                border-radius: var(--radius-md);
                background: color-mix(in oklab, var(--accent) 6%, var(--bg-primary));
                border: 1px solid color-mix(in oklab, var(--accent) 30%, var(--border-subtle));
                margin-block-end: var(--space-2);
            }
            :host([slot="review"][active]) {
                margin: 0;
                flex: 1 1 100%;
                border: 0;
                border-radius: 0;
                background: transparent;
            }
            .bar, .heading, .actions, .navigation, .command {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                white-space: nowrap;
            }
            .bar {
                padding: var(--space-1);
                font: var(--font-semibold) var(--text-sm)/1.2 var(--font-sans);
                font-variant-numeric: tabular-nums;
                justify-content: space-between;
            }
            :host([slot="review"]) .bar { padding: 0; }
            .heading { padding-inline-start: var(--space-2); gap: var(--space-2); color: var(--text-primary); }
            .heading platform-icon { color: var(--accent); }
            .navigation {
                gap: 0;
                color: var(--text-secondary);
                font-size: var(--text-xs);
                background: var(--glass-tint-medium);
                border-radius: var(--radius-full);
            }
            .navigation span { min-inline-size: 4ch; text-align: center; }
            .value-pair {
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: var(--space-2);
                min-width: 0;
                padding-inline: var(--space-3);
                color: var(--text-secondary);
                white-space: pre-wrap;
                overflow-wrap: anywhere;
                font-weight: normal;
                line-height: 1.5;
            }
            .value-pair del { color: var(--text-secondary); text-decoration-color: var(--error); }
            .value-pair ins {
                color: var(--text-primary);
                background: color-mix(in oklab, var(--success) 14%, transparent);
                padding-inline: var(--space-2);
                border-radius: var(--radius-sm);
                text-decoration: none;
                font-weight: var(--font-semibold);
            }
            @container (max-width: 48rem) {
                .bar:has(.value-pair) { flex-wrap: wrap; }
                .value-pair { order: 1; flex-basis: 100%; padding-block: var(--space-1); }
            }
            .actions { margin-inline-start: auto; }
            .actions platform-button { font-weight: var(--font-semibold); }
            [data-action=apply] {
                --platform-btn-accent-bg: var(--accent);
                --platform-btn-accent-text: var(--bg-primary);
            }
            .review { max-height: min(36vh, 360px); overflow: auto; overscroll-behavior: contain; }
            .review:not(:empty) { padding-inline: var(--space-3); }
            @container (max-width: 43rem) {
                .heading .caption { display: none; }
                .heading { gap: var(--space-1); }
            }
            @container (max-width: 32rem) {
                .bar:has(.navigation) .count, .bar:has(.navigation) [data-action=reject] .command > span { display: none; }
                .heading { padding-inline-start: var(--space-1); }
            }
            @container (max-width: 24rem) {
                [data-action=reject] .command > span, .bar:has(.navigation) .heading { display: none; }
            }
            @container (max-width: 20rem) {
                .heading .count, .bar:has(.navigation) [data-action=apply] .command > span { display: none; }
            }
            .review {
                margin: 0;
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
            }
            .review details {
                padding-block: var(--space-3);
                border-top: 1px solid var(--border-default);
            }
            .review .description {
                display: block;
                margin-block-start: var(--space-1);
                color: var(--text-secondary);
                font-weight: normal;
                white-space: pre-line;
                line-height: 1.5;
            }
            .review summary {
                list-style: none;
                display: flex;
                gap: var(--space-2);
                align-items: center;
                cursor: pointer;
                text-align: start;
                min-height: 40px;
            }
            .review summary::-webkit-details-marker { display: none; }
            .review summary > span:first-child { flex: 1; min-width: 0; }
            .review summary::after {
                content: '';
                width: 7px;
                height: 7px;
                border-inline-end: 2px solid currentColor;
                border-bottom: 2px solid currentColor;
                transform: rotate(45deg);
                margin: var(--space-2);
            }
            .review details[open] summary::after { transform: rotate(225deg); }
            .review .diff {
                ${codeBlock}
                margin: var(--space-2) 0 0;
                padding-block: var(--space-2);
                background: var(--bg-secondary);
                border: 1px solid var(--border-subtle);
                color: var(--text-primary);
                line-height: 1.65;
                white-space: pre-wrap;
                tab-size: 4;
            }
            .review .line {
                display: grid;
                grid-template-columns: minmax(3ch, max-content) 2ch minmax(0, 1fr);
                gap: var(--space-2);
                padding-inline: var(--space-3);
                border-inline-start: 3px solid transparent;
            }
            .review .number { text-align: end; color: var(--text-tertiary); user-select: none; }
            .count, .review .sign {
                color: var(--change-tone, var(--text-secondary));
                font-weight: var(--font-semibold);
                font-variant-numeric: tabular-nums;
                user-select: none;
            }
            .count {
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-sm);
                background: color-mix(in oklab, var(--change-tone) 10%, transparent);
            }
        `,
    ];

    override connectedCallback() {
        super.connectedCallback();
        if (this.revision) hosts.set(this.revision, this);
    }

    private release(key?: object) {
        if (key && hosts.get(key) === this) hosts.delete(key);
        this.finish?.('stale');
    }

    override disconnectedCallback() {
        this.release(this.revision);
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (!changed.has('revision')) return;
        this.release(changed.get('revision'));
        if (this.revision && this.isConnected) hosts.set(this.revision, this);
    }

    present(changes: readonly DraftChange[], signal: AbortSignal): Promise<Decision> {
        if (this.finish || !changes.length) throw new Error('Review unavailable for this draft.');
        if (signal.aborted) return Promise.resolve('cancelled');
        this.changes = changes.map(change => ({ ...change, rows: buildLineDiff(change.before ?? '', change.after ?? '') }));
        const code = this.changes.find(change => change.sourceCode);
        this.lines = changeLines(code?.rows ?? []);
        this.current = 0;
        this.previewCode?.({ rows: code?.rows ?? [], line: this.lines[0] ?? 1 });
        this.active = true;
        this.emit('draft-review-start');
        return new Promise(resolve => {
            const cancel = () => this.finish?.('cancelled');
            this.finish = result => {
                signal.removeEventListener('abort', cancel);
                this.finish = undefined;
                this.previewCode?.();
                this.lines = [];
                this.active = false;
                this.changes = [];
                resolve(result);
            };
            signal.addEventListener('abort', cancel, { once: true });
        });
    }

    private _counts(rows: readonly LineDiffRow[]) {
        const added = rows.filter(row => row.kind === 'added').length;
        const removed = rows.filter(row => row.kind === 'removed').length;
        return html`${removed ? html`<span class="count" data-kind="removed" dir="ltr">−${removed}</span>` : nothing}
            ${added ? html`<span class="count" data-kind="added" dir="ltr">+${added}</span>` : nothing}`;
    }

    private _reviewChange(change: Comparison) {
        const rows = change.rows;
        return html`<details ?open=${!change.description && this.changes.length < 4}>
            <summary class="surface-action">
                <span>${change.label}${change.description ? html`<span class="description">${change.description}</span>` : nothing}</span>
                ${this._counts(rows)}
            </summary>
            ${rows.length ? html`<pre class="diff" dir="ltr">${rows.map(row => html`<span class="line" data-kind=${row.kind}>
                <span class="number" aria-hidden="true">${row.line}</span>
                <span class="sign">${row.kind === 'added' ? '+' : row.kind === 'removed' ? '−' : ''}</span>
                <span>${row.text}</span>
            </span>`)}</pre>` : nothing}
        </details>`;
    }

    private navigateChange(rows: readonly LineDiffRow[], delta: number) {
        this.current = (this.current + delta + this.lines.length) % this.lines.length;
        this.previewCode?.({ rows, line: this.lines[this.current]! });
        this.requestUpdate();
    }

    override render() {
        if (!this.active) return nothing;
        const code = this.previewCode && this.changes.find(change => change.sourceCode);
        const item = this.changes.length === 1 ? this.changes[0] : undefined;
        const pair = item && !item.sourceCode && !item.description && item.before && item.after
            && item.before.length + item.after.length <= 96 && !/[\r\n]/.test(item.before + item.after) ? item : undefined;
        const remaining = this.changes.filter(change => change !== code && change !== pair);
        const multiple = this.lines.length > 1 || this.changes.length > 1;
        const apply = this.t(multiple ? 'draft_review.apply_all' : 'draft_review.apply');
        const reject = this.t('draft_review.reject');
        return html`<div class="bar" role="group" aria-label=${this.t('draft_review.title')}>
            <div class="heading" role="status">
                <platform-icon name="sparkles" size="18"></platform-icon>
                <span class="caption">${this.t('draft_review.title')}</span>
                ${code ? this._counts(code.rows) : nothing}
            </div>
            ${pair ? html`<div class="value-pair">
                <span>${pair.label}</span>
                <del dir="auto">${pair.before}</del>
                <platform-icon name="arrow-right" size="16" aria-hidden="true"></platform-icon>
                <ins dir="auto">${pair.after}</ins>
            </div>` : nothing}
            ${code && this.lines.length > 1 ? html`<div class="navigation">
                <platform-button toolbar icon-only variant="ghost" density="compact" icon="chevron-up"
                    aria-label=${this.t('draft_review.previous')} data-action="previous"
                    @click=${() => this.navigateChange(code.rows, -1)}></platform-button>
                <span dir="ltr" role="status">${this.current + 1} / ${this.lines.length}</span>
                <platform-button toolbar icon-only variant="ghost" density="compact" icon="chevron-down"
                    aria-label=${this.t('draft_review.next')} data-action="next"
                    @click=${() => this.navigateChange(code.rows, 1)}></platform-button>
            </div>` : nothing}
            <div class="actions">
                <platform-button toolbar density="compact" variant="ghost" data-action="reject" aria-label=${reject}
                    @click=${() => this.finish?.('rejected')}>
                    <span class="command"><platform-icon name="close" size="16"></platform-icon><span>${reject}</span></span>
                </platform-button>
                <platform-button toolbar density="compact" variant="accent" data-action="apply" aria-label=${apply}
                    title=${this.t('draft_review.hint')} @click=${() => this.finish?.('accepted')}>
                    <span class="command"><platform-icon name="check" size="16"></platform-icon><span>${apply}</span></span>
                </platform-button>
            </div>
        </div>${remaining.length ? html`<div class="review">${remaining.map(item => this._reviewChange(item))}</div>` : nothing}`;
    }
}

customElements.define('platform-draft-review', PlatformDraftReview);
