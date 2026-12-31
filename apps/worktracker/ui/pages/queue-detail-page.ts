/**
 * QueueDetailPage — inbox очереди и участники.
 *
 * Участники добавляются из `state.team.members` (поиск по имени/email), не по raw user_id.
 */

import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { isSupportQueue, queueMemberUserIds } from '@platform/lib/utils/work-item-state.js';
import type { TeamMemberRecord } from '@platform/lib/events/reducers/team.js';
import { TEAM_EVENTS } from '@platform/lib/events/index.js';
import { worktrackerSurfacesStyles } from '../styles/worktracker-surfaces.styles.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-empty-state.js';
import '../components/worktracker-work-item-card.js';
import '../components/worktracker-list-section.js';
import '../components/worktracker-response-policy.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import type { PropertyValues } from 'lit';

type Candidate = TeamMemberRecord & {user_id: string};

export class WorktrackerQueueDetailPage extends PlatformPage {
    static i18nNamespace = 'worktracker';
    declare workQueueId: string;
    declare _membersFilter: string;


    static override properties = {
        workQueueId: { type: String, attribute: 'work-queue-id' },
        _membersFilter: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
        worktrackerSurfacesStyles,
        css`
            :host { display: flex; flex-direction: column; min-height: 0; flex: 1; width: 100%; }
            .sections { display: flex; flex-direction: column; gap: var(--space-6); }
            .members { display: flex; flex-direction: column; gap: var(--space-2); }
            .member-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-tint-subtle);
            }
            .add-block {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                margin-bottom: var(--space-3);
            }
            .candidates {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                max-height: 16rem;
                overflow-y: auto;
            }
            .candidate-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border: none;
                border-radius: var(--radius-md);
                background: var(--bg-primary);
                cursor: pointer;
                text-align: left;
                width: 100%;
                color: inherit;
            }
            .candidate-row:hover {
                background: var(--glass-tint-subtle);
            }
            .member-row platform-user-chip { min-width: 0; }
            .hint { font-size: var(--text-sm); color: var(--text-secondary); margin: 0; }
        `,
    ];

    private readonly _workItems = this.useResource('worktracker/work_items');
    private readonly _queues = this.useResource('worktracker/work_queues', {autoload: true});
    private readonly actor = this.select(s => s.auth.user?.user_id);
    private readonly _membersOp = this.useOp('worktracker/work_queue_members_list');
    private readonly _addMemberOp = this.useOp('worktracker/work_queue_member_add');
    private readonly _removeMemberOp = this.useOp('worktracker/work_queue_member_remove');
    private readonly _teamMembersSel = this.select(s => s.team.members);
    private readonly _teamLoadingSel = this.select(s => s.team.loading);
    private loadedQueue = '';

    constructor() {
        super();
        this.workQueueId = '';
        this._membersFilter = '';
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        const id = this._queue()?.work_queue_id ?? '';
        if (this.loadedQueue === id) return;
        this.loadedQueue = id;
        this._membersFilter = '';
        if (!id) return;
        this._ensureTeamMembers();
        this._reload();
    }

    private _ensureTeamMembers() {
        const members = this._teamMembersSel.value;
        const loading = this._teamLoadingSel.value;
        if (members.length === 0 && loading === false) {
            this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
        }
    }

    private _reload() {
        if (!this.workQueueId) {
            return;
        }
        this._workItems.load({
            work_queue_id: this.workQueueId,
            queue_unclaimed_only: true,
            exclude_terminal: true,
        });
        this._membersOp.run({ work_queue_id: this.workQueueId });
    }

    private _queue() {
        return this._queues.items.find(row => row.work_queue_id === this.workQueueId);
    }

    private _memberUserIds(): Set<string> {
        return new Set(queueMemberUserIds(this._membersOp.lastResult, this.workQueueId));
    }

    private _ownerIds() {
        return new Set(queueMemberUserIds(this._membersOp.lastResult, this.workQueueId, 'owner'));
    }

    private _canManage() {
        const actor = this.actor.value;
        return !!this._queue() && typeof actor === 'string' && this._ownerIds().has(actor);
    }

    private _candidateMembers(): Candidate[] {
        const team = this._teamMembersSel.value;
        const already = this._memberUserIds();
        const support = isSupportQueue(this._queue());
        const q = this._membersFilter.trim().toLowerCase();
        return team
            .filter((m): m is Candidate => typeof m.user_id === 'string' && m.user_id.length > 0
                && !already.has(m.user_id) && !(support && m.is_flow_employee === true))
            .filter((m) => {
                if (q.length === 0) {
                    return true;
                }
                const name = typeof m.name === 'string' ? m.name.toLowerCase() : '';
                const email = typeof m.email === 'string' ? m.email.toLowerCase() : '';
                return name.includes(q) || email.includes(q) || m.user_id.toLowerCase().includes(q);
            });
    }

    private _addMember(userId: string) {
        if (!userId || !this._canManage() || this._addMemberOp.busy) {
            return;
        }
        this._addMemberOp.run({
            work_queue_id: this.workQueueId,
            member: { actor_kind: 'user', user_id: userId },
            role: 'member',
        });
    }

    private _removeMember(userId: string) {
        if (!userId || !this._canManage() || this._ownerIds().has(userId) || this._removeMemberOp.busy) {
            return;
        }
        this._removeMemberOp.run({
            work_queue_id: this.workQueueId,
            member: { actor_kind: 'user', user_id: userId },
        });
    }

    private _renderMembers() {
        const members = [...this._memberUserIds()];
        const owners = this._ownerIds();
        const manage = this._canManage();
        if (members.length === 0) {
            return html`<platform-empty-state icon="users" title=${this.t('queue_detail_page.empty_members')}></platform-empty-state>`;
        }
        return html`
            <div class="members">
                ${members.map((userId) => html`
                    <div class="member-row">
                        <platform-user-chip user-id=${userId} size="sm"></platform-user-chip>
                        ${owners.has(userId) ? html`<span class="hint">${this.t('queue_detail_page.owner')}</span>`
                        : manage ? html`<platform-button
                            ?disabled=${this._removeMemberOp.busy}
                            variant="ghost"
                            danger
                            icon-only
                            density="dense"
                            title=${this.t('queue_detail_page.remove_member')}
                            aria-label=${this.t('queue_detail_page.remove_member')}
                            @click=${() => this._removeMember(userId)}
                        ><platform-icon name="x" size="16"></platform-icon></platform-button>` : null}
                    </div>
                `)}
            </div>
        `;
    }

    private _renderCandidates() {
        const candidates = this._candidateMembers();
        const teamLoading = this._teamLoadingSel.value;
        if (teamLoading && candidates.length === 0) {
            return html`<p class="hint"><platform-spinner size="xs"></platform-spinner> ${this.t('queue_detail_page.members_loading')}</p>`;
        }
        if (candidates.length === 0) {
            return html`<p class="hint">${this.t('queue_detail_page.no_candidates')}</p>`;
        }
        return html`
            <div class="candidates">
                ${candidates.map(m => html`
                    <button
                        type="button"
                        class="candidate-row"
                        ?disabled=${this._addMemberOp.busy}
                        @click=${() => this._addMember(m.user_id)}
                    >
                        <platform-user-chip user-id=${m.user_id} size="sm" .interactive=${false}></platform-user-chip>
                        <span>${this.t('queue_detail_page.add_member')}</span>
                    </button>
                `)}
            </div>
        `;
    }

    override render() {
        const queue = this._queue();
        if (!queue) {
            if (this._queues.loading || this._queues.refreshing) return html`<platform-empty-state loading></platform-empty-state>`;
            return html`<page-header .title=${this.t('queues_page.title')}></page-header>
                <section class="wt-page wt-section" role="status">
                    <p>${this.t(this._queues.error ? 'queue_detail_page.load_failed' : 'queue_detail_page.unavailable')}</p>
                    <platform-button @click=${() => this.navigate('queues')}>${this.t('queues_page.title')}</platform-button>
                    <platform-button variant="ghost" @click=${() => this._queues.load({})}>
                        ${this.t('work_item.retry', null, 'platform')}
                    </platform-button>
                </section>`;
        }
        const items = this._workItems.items.filter(item => item.assignment?.assignee_kind === 'queue'
            && item.assignment.work_queue_id === this.workQueueId);
        const ready = this.loadedQueue === this.workQueueId && this._membersOp.lastResult !== null && !this._membersOp.busy;
        const queueLabel = queue.name;
        const manage = this._canManage();
        return html`
            <page-header
                .title=${this.t('queue_detail_page.title', { name: queueLabel })}
                .breadcrumbLabel=${queueLabel}
            ></page-header>
            <div class="wt-page sections">
                ${ready && manage && isSupportQueue(queue) ? html`
                    <worktracker-response-policy .queue=${queue} .members=${[...this._memberUserIds()]}
                        .busy=${this._queues.isBusy(queue.work_queue_id)}
                        @save=${(event: CustomEvent) => this._queues.update(queue.work_queue_id, {response_policy: event.detail})}>
                    </worktracker-response-policy>` : null}
                ${this._workItems.loading && items.length === 0
                    ? html`<platform-empty-state loading></platform-empty-state>`
                : items.length > 0 ? html`
                    <worktracker-list-section title=${this.t('queue_detail_page.inbox')} .count=${items.length}>
                        ${items.map((item) => html`
                            <div class="wt-list-row">
                                <worktracker-work-item-card
                                    .item=${item}
                                    variant="row"
                                    ?show-preview=${false}
                                    @changed=${() => this._reload()}
                                ></worktracker-work-item-card>
                            </div>
                        `)}
                    </worktracker-list-section>
                ` : html`<platform-empty-state icon="inbox" title=${this.t('queue_detail_page.empty_inbox')}></platform-empty-state>`}
                <section class="wt-section">
                    <h2 class="wt-section-title">${this.t('queue_detail_page.members')}</h2>
                    ${this._membersOp.error ? html`<platform-button variant="ghost"
                        @click=${() => this._membersOp.run({work_queue_id: this.workQueueId})}>
                        ${this.t('work_item.retry', null, 'platform')}
                    </platform-button>` : !ready ? html`<platform-empty-state loading></platform-empty-state>` : html`
                        ${manage ? html`<p class="hint">${this.t('queue_detail_page.members_hint')}</p>
                        <div class="add-block">
                            <platform-field
                                type="string"
                                mode="edit"
                                input-type="search"
                                .label=${this.t('queue_detail_page.members_filter')}
                                .placeholder=${this.t('queue_detail_page.members_filter_placeholder')}
                                .value=${this._membersFilter}
                                @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                    if (!e.detail || typeof e.detail.value !== 'string') {
                                        throw new Error('queue-detail: members filter expects detail.value string');
                                    }
                                    this._membersFilter = e.detail.value;
                                }}
                            ></platform-field>
                            ${this._renderCandidates()}
                        </div>` : html`<p class="hint">${this.t('queue_detail_page.owner_only')}</p>`}
                        ${this._renderMembers()}
                    `}
                </section>
            </div>
        `;
    }
}

customElements.define('worktracker-queue-detail-page', WorktrackerQueueDetailPage);
