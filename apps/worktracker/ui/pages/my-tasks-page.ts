/**
 * MyTasksPage — задачи текущего пользователя (thin host над platform-work-item-row).
 */

import { html, css, type PropertyValues } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { browserTimeZone, calendarToday } from '@platform/lib/utils/format-platform-date.js';
import { calendarDay, isCalendarDay, dayLimitUTC, instantMilliseconds } from '@platform/lib/utils/instant.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/layout/page-header.js';
import { renderEmptyWorkItems } from '@platform/lib/components/platform-work-item-row.js';

const sections = ['overdue', 'today', 'tomorrow', 'later', 'unscheduled'] as const;

export class WorktrackerMyTasksPage extends PlatformPage {
    static i18nNamespace = 'worktracker';

    static override properties = {
        ...PlatformPage.properties,
        selectedId: { type: String, attribute: 'selected-id' },
    };
    declare selectedId: string;
    private midnight?: number;

    static override styles = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                flex: 1;
                width: 100%;
            }
            section + section { margin-block-start: var(--space-5); }
            h2 {
                margin: var(--space-2) var(--space-3);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }
            section[data-group="overdue"] h2 { color: var(--error); }
            platform-work-item-row { --task-row-divider: transparent; }
        `,
    ];

    private _workItems: ResourceController;
    private _userSel: SelectController<AuthUser | null>;

    constructor() {
        super();
        this.selectedId = '';
        this._workItems = this.useResource('worktracker/work_items');
        this._userSel = this.select((s) => s.auth.user);
    }

    override connectedCallback() {
        super.connectedCallback();
        this._reload();
        this.scheduleMidnight();
    }

    override disconnectedCallback() {
        window.clearTimeout(this.midnight);
        super.disconnectedCallback();
    }

    private scheduleMidnight() {
        const zone = browserTimeZone();
        const tomorrow = calendarToday(zone).add({ days: 1 }).toString();
        const next = instantMilliseconds(dayLimitUTC(tomorrow, zone, 'first'));
        this.midnight = window.setTimeout(() => {
            this.requestUpdate();
            this.scheduleMidnight();
        }, Math.max(1000, next - Date.now()));
    }

    protected override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        const previous = changed.get('selectedId');
        if (previous && !this.selectedId) {
            const rows = this.renderRoot.querySelectorAll<HTMLElement>('platform-work-item-row');
            for (const row of rows) {
                if (row.dataset.id === previous) row.focus({ preventScroll: true });
            }
        }
    }

    private renderSections(items: readonly Record<string, unknown>[]) {
        const zone = browserTimeZone();
        const today = calendarToday(zone);
        const start = today.toString();
        const tomorrow = today.add({ days: 1 }).toString();
        const groups = new Map(sections.map(key => [key, new Array<Record<string, unknown>>()]));
        for (const item of items) {
            const due = item.due_date;
            const day = typeof due !== 'string' || !due ? '' : isCalendarDay(due) ? due : calendarDay(due, zone);
            const key = !day ? 'unscheduled' : day < start ? 'overdue' : day === start ? 'today'
                : day === tomorrow ? 'tomorrow' : 'later';
            groups.get(key)?.push(item);
        }
        return repeat([...groups].filter(([, rows]) => rows.length), ([key]) => key, ([key, rows]) => html`
            <section data-group=${key} aria-labelledby=${key}>
                <h2 id=${key}>${this.t('my_page.' + key)}</h2>
                ${repeat(rows, item => item.work_item_id, item => html`
                    <platform-work-item-row .item=${item} hide-assignee
                        ?relative-day=${key === 'today' || key === 'tomorrow'}
                        data-id=${item.work_item_id} ?selected=${item.work_item_id === this.selectedId}
                    ></platform-work-item-row>
                `)}
            </section>
        `);
    }

    private _reload() {
        const user = this._userSel.value;
        if (user === null || typeof user.user_id !== 'string' || user.user_id.length === 0) {
            throw new Error('WorktrackerMyTasksPage: auth user required');
        }
        this._workItems.load({ assignee_user_id: user.user_id, exclude_terminal: true });
    }

    _openCreateTask() {
        this.openModal('worktracker.work_item_create', {});
    }

    override render() {
        const { loading, error, items } = this._workItems;
        const ready = !loading && error === null;
        return html`
            <page-header
                .title=${this.t('my_page.title')}
                .count=${ready ? items.length : undefined}
            >
                <platform-button slot="actions" icon="plus" variant="primary"
                    aria-label=${this.t('my_page.create_task')}
                    @click=${() => this._openCreateTask()}
                ></platform-button>
            </page-header>
            ${ready && items.length > 0 ? this.renderSections(items) : renderEmptyWorkItems(this, this._workItems, this.t('my_page.empty'), () => this._reload())}
        `;
    }
}

customElements.define('worktracker-my-tasks-page', WorktrackerMyTasksPage);
