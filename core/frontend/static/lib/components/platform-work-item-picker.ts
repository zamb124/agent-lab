/** Список остаётся в личном клиенте. Получателю передаётся только выбранный ключ. */
import { platformAbsoluteUrl } from '../events/effects/embed-request-helpers.js';
import { css, html, nothing } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import type { PropertyValues } from 'lit';
import type { TaskLookup, TaskWorkspace } from '../utils/created-task-catalog.js';
import { workItemLabels } from '../utils/work-item-display.js';
import { formatPlatformDateTime } from '../utils/format-platform-date.js';
import './platform-button.js';
import './platform-icon.js';
import './platform-work-item-row.js';

type TaskPage = Awaited<ReturnType<TaskWorkspace['catalog']['list']>>;

export class PlatformWorkItemPicker extends PlatformElement {
    static override properties = {
        choose: { attribute: false }, workspace: { attribute: false },
        displayLocale: { attribute: false }, platformOrigin: { attribute: false },
        actionLabel: { attribute: false }, hint: { attribute: false }, busy: { type: Boolean },
        result: { state: true },
    };
    declare workspace: TaskWorkspace;
    declare actionLabel: string;
    declare hint: string;
    declare busy: boolean;
    declare displayLocale: string;
    declare platformOrigin: string;
    private declare result: TaskPage | 'loading' | 'error';
    declare choose: (id: string) => void;

    static override styles = [
        PlatformElement.styles,
        css`
            :host { display: block; min-width: 0; }
            section { display: grid; gap: var(--space-3); max-width: 40rem; margin-inline: auto; }
            .list { background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: var(--radius-lg); }
            .list > * + * { border-top: 1px solid var(--border-subtle); }
            p { margin: 0; font-size: var(--text-sm); line-height: 1.5; color: var(--text-secondary); }
            h3:focus { outline: none; }
            .heading { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); }
            .position { color: var(--text-secondary); font-size: var(--text-xs); font-weight: var(--font-medium); white-space: nowrap; }
            nav platform-button { min-height: 44px; }
            .next { margin-inline-start: auto; }
            h3 { font-size: var(--text-sm); font-weight: var(--font-semibold); margin: 0; }
            nav { display: flex; gap: var(--space-2); flex-wrap: wrap; }
            .placeholder { min-height: 60px; border-radius: var(--radius-md); }
            .date { color: var(--text-secondary); }
        `,
    ];

    private pending?: AbortController;
    // Храним ключи границ, но не сами задачи. Возврат всегда перечитывает страницу.
    private boundaries: readonly string[] = [];
    private selectedId: string | null = null;

    private clearPosition() {
        this.boundaries = [];
        this.selectedId = null;
    }

    override connectedCallback() {
        super.connectedCallback();
        if (this.hasUpdated) void this.load([], null, false);
    }

    override disconnectedCallback() {
        this.pending?.abort();
        this.clearPosition();
        this.result = 'loading';
        super.disconnectedCallback();
    }

    protected override willUpdate(changed: PropertyValues<this>) {
        const previous = changed.get('workspace');
        if (changed.has('workspace') && (previous?.catalog !== this.workspace.catalog
            || previous.userId !== this.workspace.userId || previous.companyId !== this.workspace.companyId)) {
            void this.load([], null, false);
        }
    }

    private async load(boundaries: readonly string[], selectedId: string | null = null, focus = true) {
        this.pending?.abort();
        this.pending = new AbortController();
        const { signal } = this.pending;
        this.boundaries = boundaries;
        this.selectedId = selectedId;
        const boundary = boundaries.at(-1);
        const lookup: TaskLookup = selectedId === null
            ? { before_work_item_id: boundary === undefined ? null : boundary }
            : { work_item_id: selectedId };
        this.result = 'loading';
        const { catalog, userId, companyId } = this.workspace;
        try {
            const result = await catalog.list(userId, companyId, lookup, signal);
            if (signal.aborted) return;
            if (result === 'forbidden') this.clearPosition();
            this.result = result;
        } catch {
            if (!signal.aborted) this.result = 'error';
        }
        if (focus && !signal.aborted) {
            await this.updateComplete;
            if (!signal.aborted) this.renderRoot.querySelector<HTMLElement>('h3')?.focus();
        }
    }

    override render() {
        const { work_item_picker: labels, work_item_badge: badge } = workItemLabels(this.displayLocale);
        const { result, boundaries, selectedId } = this;
        const detail = selectedId !== null;
        const page = boundaries.length + 1;
        if (result === 'loading') {
            return html`<section role="status" aria-label=${badge.loading}>
                <div class="motion-skeleton placeholder"></div>
            </section>`;
        }
        const back = html`<platform-button variant="ghost" ?disabled=${this.busy}
            @click=${() => this.load(boundaries)}>${labels.another}</platform-button>`;
        if (result === 'forbidden') {
            return html`<section>
                <h3 tabindex="-1" role="alert">${labels.denied}</h3>
                <p>${labels.denied_hint}</p>
                <nav><platform-button @click=${() => this.load(boundaries, selectedId)}>${labels.check_access}</platform-button></nav>
            </section>`;
        }
        if (result === 'error') {
            return html`<section><h3 tabindex="-1" role="alert">${labels.error}</h3>
                <nav><platform-button @click=${() => this.load(boundaries, selectedId)}>${labels.retry}</platform-button>
                ${detail ? back : nothing}</nav></section>`;
        }
        const { items, total } = result;
        if (detail) {
            const item = items[0];
            if (!item) return html`<section><h3 tabindex="-1" role="alert">${labels.unavailable}</h3>${back}</section>`;
            return html`<section aria-label=${labels.status}>
                <h3 tabindex="-1">${labels.status}</h3>
                <platform-work-item-row snapshot .item=${item}
                    .displayLocale=${this.displayLocale} .platformOrigin=${this.platformOrigin}></platform-work-item-row>
                ${this.hint ? html`<p>${this.hint}</p>` : nothing}
                <nav>
                    <platform-button .loading=${this.busy} @click=${() => this.choose(item.work_item_id)}>
                        ${this.actionLabel}
                    </platform-button>
                    ${back}
                </nav>
            </section>`;
        }
        const titles = items.map(item => item.title);
        const last = items.at(-1);
        const more = last && total > items.length;
        return html`<section aria-label=${labels.title}>
            <h3 class="heading" tabindex="-1">
                ${labels.title}
                ${page > 1 || more ? html`<span class="position">${labels.page} ${page}</span>` : nothing}
            </h3>
            ${!last ? html`
                <p role="status">${page > 1 ? labels.end : labels.empty}</p>
                ${page === 1 ? html`<a href=${platformAbsoluteUrl('/worktracker', this.platformOrigin)}
                    target="_blank" rel="noopener noreferrer">${labels.open}</a>` : nothing}
            ` : html`<div class="list">${items.map(item => html`
                <platform-work-item-row data-no-default-nav hide-assignee .displayLocale=${this.displayLocale} .item=${item}
                    @work-item-open=${() => this.load(boundaries, item.work_item_id)}>
                    <time class="date" slot="meta" datetime=${item.created_at}>
                        ${formatPlatformDateTime(item.created_at, this.displayLocale)}
                    </time>
                    ${titles.indexOf(item.title) !== titles.lastIndexOf(item.title)
                        ? html`<span slot="meta">№ ${item.work_item_id.slice(-8)}</span>` : nothing}
                </platform-work-item-row>
            `)} </div>`}
            ${page > 1 || more ? html`<nav aria-label=${labels.pages}>
                ${page > 1 ? html`<platform-button variant="secondary" ?disabled=${this.busy}
                    @click=${() => this.load(boundaries.slice(0, -1))}>
                    <platform-icon name="chevron-left" size="16" aria-hidden="true"></platform-icon>
                    ${labels.previous}
                </platform-button>` : nothing}
                ${page > 2 ? html`<platform-button variant="ghost" ?disabled=${this.busy}
                    @click=${() => this.load([])}>${labels.first}</platform-button>` : nothing}
                ${more ? html`<platform-button class="next" variant="secondary" ?disabled=${this.busy}
                    @click=${() => this.load([...boundaries, last.work_item_id])}>
                    ${labels.next}
                    <platform-icon name="chevron-right" size="16" aria-hidden="true"></platform-icon>
                </platform-button>` : nothing}
            </nav>` : nothing}
        </section>`;
    }
}

customElements.define('platform-work-item-picker', PlatformWorkItemPicker);
