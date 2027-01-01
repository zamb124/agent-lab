import { css, html, nothing, type PropertyDeclarations } from 'lit';
import type { ExecutionFrame, ExecutionFailure } from '@platform/lib/events/wire/flows.gen.js';
import { isOptionKey, nextOption } from '@platform/lib/components/combobox-navigation.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { ExecutionIssues } from '../../_helpers/node-test-run-registry.js';
import type { PlatformButton } from '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

function position(frame?: ExecutionFrame) {
    if (!frame || frame.scope !== 'user') return;
    const loc = frame.location;
    if (loc.kind === 'unavailable') return;
    if (loc.kind === 'line') return {line: loc.line, column: undefined, end: undefined};
    return {line: loc.start[0]!, column: loc.start[1], end: loc.kind === 'range' ? loc.end : undefined};
}

function coordinates(frame: ExecutionFrame) {
    const pos = position(frame);
    return pos ? [pos.line, pos.column].filter(Boolean).join(':') : '—';
}

/** The frame index is significant for recursion and repeated calls from the same line. */
export class StackSelection {
    readonly failure: ExecutionFailure;
    readonly first: number;
    readonly index: number;
    constructor(readonly issues: ExecutionIssues, readonly item = 0, readonly cause = -1, index?: number) {
        this.failure = issues.failures![item]!;
        this.first = this.frames.findIndex(frame => position(frame) !== undefined);
        this.index = index ?? this.first;
    }

    get diagnostic() { return this.failure.error.diagnostic; }
    get exception() { return this.diagnostic?.causes[this.cause] ?? this.failure.error; }
    get frames() { return (this.diagnostic?.causes[this.cause] ?? this.diagnostic)?.frames ?? []; }
    get origin() { return position(this.frames[this.first]); }
    get selected() { return position(this.frames[this.index]); }

    summary() {
        const d = this.diagnostic;
        const stack = (type: string, frames: ExecutionFrame[]) =>
            [type, ...frames.map(frame => '  ' + frame.function + '  ' + coordinates(frame))].join('\n');
        return [d?.source.language, stack(this.failure.error.exception_type, d?.frames ?? []),
            ...(d?.causes.map(c => stack(c.exception_type, c.frames)) ?? [])].filter(Boolean).join('\n');
    }
}

export class FlowsExceptionInspector extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        selection: {attribute: false}, current: {type: Boolean}, canReview: {type: Boolean}, assistant: {type: Boolean},
    };
    declare selection: StackSelection;
    declare current: boolean;
    declare canReview: boolean;
    declare assistant: boolean;

    static override styles = [PlatformElement.styles, css`
        :host {
            display: block;
            color: var(--text-primary);
            font-size: var(--text-sm);
            overscroll-behavior: contain;
        }
        header, .row, .actions, .title, summary {
            display: flex;
            align-items: center;
            gap: var(--space-1);
        }
        header {
            position: sticky;
            top: 0;
            z-index: 1;
            padding: var(--space-1) var(--space-2);
            border-bottom: 1px solid var(--border-subtle);
            background: var(--bg-secondary);
        }
        .title {
            color: var(--error);
            font-weight: 600;
            margin-inline-end: auto;
            min-width: 0;
        }
        .title span, .row .function {
            text-overflow: ellipsis;
            white-space: nowrap;
            overflow: hidden;
        }
        .body { padding: var(--space-2) var(--space-3); overflow-wrap: anywhere; }
        .message { font-weight: 550; line-height: 1.45; white-space: pre-wrap; }
        .type, .position, .function, .id {
            font: var(--text-xs)/1.55 var(--font-mono);
            font-variant-numeric: tabular-nums;
        }
        .type { color: var(--error); margin-block-start: var(--space-1); }
        .label, summary, .hint {
            font-size: var(--text-xs);
            color: var(--text-secondary);
            margin-block: var(--space-2) var(--space-1);
        }
        .label { font-weight: 600; }
        .hint { line-height: 1.5; }
        .stale { color: var(--warning); }
        .row {
            width: 100%;
            min-width: 0;
            border: 0;
            border-radius: var(--radius-sm);
            background: transparent;
            color: inherit;
            text-align: start;
            cursor: pointer;
            min-height: var(--control-height-compact);
            scroll-margin-block: calc(var(--toolbar-action-height) + var(--space-3)) var(--space-2);
        }
        .row:hover:not([disabled]) { background: var(--glass-tint-strong); }
        .row[disabled] { cursor: default; color: var(--text-secondary); }
        .row[aria-current=true] { color: var(--accent); background: var(--accent-subtle); }
        .row.origin[aria-current=true] { color: var(--error); background: var(--error-bg); }
        .row.origin .position { color: var(--error); }
        .row .position { margin-inline-start: auto; }
        .row platform-icon { visibility: hidden; }
        .row[aria-current=true] platform-icon { visibility: visible; }
        .actions { justify-content: space-between; flex-wrap: wrap; }
        summary { cursor: pointer; }
        .position, .origin-point { flex: none; white-space: nowrap; }
        .origin-point { margin-inline-start: auto; font: var(--text-xs)/1.4 var(--font-mono); color: var(--error); }
        @container debugger (max-width: 46rem) {
            .body { padding-block-start: var(--space-1); }
            .message, .type { display: inline; }
            .message { margin-inline-end: var(--space-2); }
            .label { margin-block: var(--space-1); }
        }
        .id { display: block; user-select: all; }
        @media (pointer: coarse) { .row { min-height: 44px; } }
    `];

    async focusSelection() {
        await this.updateComplete;
        const frame = this.renderRoot.querySelector<PlatformButton>('[data-frame][aria-current=true]:not([disabled])');
        const target = frame ?? this.renderRoot.querySelector<PlatformButton>('[icon=x]');
        if (!target) return;
        await target.updateComplete;
        target.focus();
    }

    private onRowKeydown(event: KeyboardEvent) {
        if (!isOptionKey(event, true) || event.altKey || !(event.currentTarget instanceof HTMLElement)) return;
        event.preventDefault();
        event.stopPropagation();
        const selector = event.currentTarget.hasAttribute('data-frame') ? '[data-frame]' : '[data-cause]';
        const rows = [...this.renderRoot.querySelectorAll<HTMLElement>(selector + ':not([disabled])')];
        rows[nextOption(event.key, rows.indexOf(event.currentTarget), rows.length)]?.focus();
    }

    private choose(item: number, cause = -1, index?: number) {
        this.emit('select-frame', new StackSelection(this.selection.issues, item, cause, index));
    }

    private copy() {
        void this.copyToClipboard(this.selection.summary(), {
            success_i18n_key: 'flows:logs_modal.toast_copied', error_i18n_key: 'flows:logs_modal.toast_copy_failed',
        });
    }

    private frame(frame: ExecutionFrame, index: number) {
        const s = this.selection;
        return html`<platform-button block density="compact" variant="ghost" class="row ${index === s.first ? 'origin' : ''}"
            @keydown=${this.onRowKeydown} data-frame=${index} aria-current=${String(index === s.index)} aria-pressed=${String(index === s.index)}
            ?disabled=${!this.current || !position(frame)} @click=${() => this.choose(s.item, s.cause, index)}>
            <platform-icon name="chevron-right" size="14"></platform-icon>
            <span class="function" title=${frame.function}>${frame.function || s.diagnostic?.source.language}</span>
            <span class="position">${coordinates(frame)}</span>
        </platform-button>`;
    }

    override render() {
        const s = this.selection;
        if (!s) return nothing;
        const d = s.diagnostic;
        const error = s.failure.error;
        const count = s.issues.failures!.length;
        const type = s.exception.exception_type;
        const message = type === 'ZeroDivisionError' || type === 'DivideByZeroException' ? this.t('code_editor.divide_zero') : s.exception.message;
        const label = d?.kind === 'build' || error.stage === 'build' ? 'build_error'
            : error.stage === 'timeout' ? 'timeout' : 'runtime_error';
        return html`
            <header>
                <div class="title" role="status" aria-label=${this.t('code_editor.' + label)}><platform-icon name="alert-circle" size="16"></platform-icon>
                    <span title=${this.t('code_editor.' + label)}>${this.t('code_editor.' + label)}</span></div>
                ${s.origin ? html`<span class="origin-point">${coordinates(s.frames[s.first]!)}</span>` : nothing}
                <platform-button toolbar icon-only density="compact" variant="ghost" icon="copy"
                    aria-label=${this.t('code_editor.copy_stack')} title=${this.t('code_editor.copy_stack')} @click=${this.copy}></platform-button>
                <platform-button toolbar icon-only density="compact" variant="ghost" icon="x"
                    aria-label=${this.t('code_editor.close_stack')} title=${this.t('code_editor.close_stack')}
                    @click=${() => this.emit('close-stack', {})}></platform-button>
            </header>
            <div class="body">
                ${s.failure.item_index != null ? html`<div class="actions">
                    <platform-button toolbar icon-only density="compact" variant="ghost" icon="chevron-left"
                        aria-label=${this.t('code_editor.previous_failure')} ?disabled=${!s.item} @click=${() => this.choose(s.item - 1)}></platform-button>
                    <span>${this.t('code_editor.map_item')} ${s.failure.item_index + 1} · ${s.item + 1}/${s.issues.failure_count ?? count}</span>
                    <platform-button toolbar icon-only density="compact" variant="ghost" icon="chevron-right"
                        aria-label=${this.t('code_editor.next_failure')} ?disabled=${s.item + 1 >= count} @click=${() => this.choose(s.item + 1)}></platform-button>
                </div>` : nothing}
                <div class="message">${message}</div>
                ${type !== message ? html`<div class="type">${type}</div>` : nothing}
                ${d && !this.current ? html`<div class="hint stale" role="status">${this.t('code_editor.stale_code')}</div>
                    ${this.canReview ? html`<platform-button toolbar density="compact" variant="secondary" data-review-source
                        @click=${() => this.emit('review-source', {})}>
                        <platform-icon name="history" size="16"></platform-icon>${this.t('code_editor.view_revision')}
                    </platform-button>` : nothing}` : nothing}
                ${d?.causes.length ? html`<div class="label">${this.t('code_editor.causes')}</div>
                    ${[error, ...d.causes].map((cause, i) => html`<platform-button block density="compact" variant="ghost" class="row"
                        @keydown=${this.onRowKeydown} data-cause aria-current=${i - 1 === s.cause ? 'true' : 'false'} @click=${() => this.choose(s.item, i - 1)}>
                        <platform-icon name="chevron-right" size="14"></platform-icon>
                        <span class="function">${cause.exception_type}</span></platform-button>`)}` : nothing}
                ${s.frames.length && d?.kind !== 'build' ? html`<div class="label">${this.t('code_editor.call_stack')}</div>` : nothing}
                ${!s.origin ? html`<div class="hint">${this.t(d?.kind === 'returned_error' ? 'code_editor.returned_error' : 'code_editor.no_position')}</div>`
                    : s.first > 0 ? html`<div class="hint">${this.t('code_editor.user_call')}</div>`
                    : s.frames[0]?.role === 'creation' ? html`<div class="hint">${this.t('code_editor.created_here')}</div>` : nothing}
                ${s.frames.map((frame, i) => frame.scope === 'user' ? this.frame(frame, i) : nothing)}
                ${s.frames.some(f => f.scope === 'library') ? html`<details><summary>${this.t('code_editor.libraries')}</summary>
                    ${s.frames.map((frame, i) => frame.scope === 'library' ? this.frame(frame, i) : nothing)}</details>` : nothing}
                ${d?.truncated || count < (s.issues.failure_count ?? count)
                    ? html`<div class="hint">${this.t('code_editor.partial_stack')}</div>` : nothing}
                ${this.current && s.index !== s.first ? html`<platform-button toolbar density="compact" variant="ghost"
                    @click=${() => this.choose(s.item, s.cause)}>${this.t('code_editor.back_to_error')}</platform-button>` : nothing}
                <details><summary>${this.t('code_editor.technical_details')}</summary>
                    ${s.exception.message !== message ? s.exception.message : nothing}
                    ${[d?.source.language, d?.source.revision, error.trace_id, error.request_id].map(id =>
                        id ? html`<span class="id">${id}</span>` : nothing)}
                </details>
                ${this.assistant ? html`<platform-button toolbar density="compact" variant="secondary"
                    @click=${() => this.emit('node-ai-helper-toggle', {open: true, draft: this.t('code_editor.lara_prompt') + '\n' + s.summary()})}>
                    <platform-icon name="sparkle" size="16"></platform-icon>${this.t('code_editor.discuss_error')}
                </platform-button>` : nothing}
            </div>`;
    }
}

customElements.define('flows-exception-inspector', FlowsExceptionInspector);
