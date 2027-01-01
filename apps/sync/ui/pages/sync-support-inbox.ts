import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { statusDot } from '@platform/lib/styles/shared/badge.styles.js';
import { CreatedTaskCatalog } from '@platform/lib/utils/created-task-catalog.js';
import '@platform/lib/components/platform-work-item-picker.js';
import { isPlainRecord, isPlatformEventType } from '@platform/lib/events/payload.js';
import { openMailMessage } from '@platform/lib/utils/mail-deeplink.js';
import { readInstantMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { serviceObjectUrl } from '@platform/lib/utils/linked-objects.js';
import { openUrlSameWindowOrTab } from '@platform/lib/utils/native-app-shell.js';
import { isOwnQuestion, isSupportQueue, isTerminalWorkItemState, queueMemberUserIds, responseVersion } from '@platform/lib/utils/work-item-state.js';
import { css, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import type {ThreadActivity} from '@platform/lib/events/wire/sync.gen.js';
import {questionSearchStyles, SupportQuestionSearch} from '../_helpers/support-question-search.js';
import type { PropertyValues } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { WorkItem } from '@platform/lib/events/wire/worktracker.gen.js';
import {PlatformModalSearchField} from '@platform/lib/components/platform-modal-search-field.js';
import {PlatformButton} from '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-work-item-row.js';
import '@platform/lib/components/platform-spinner.js';
import { supportIdentity } from '../_helpers/sync-id-resolvers.js';

const quickViews = ['all', 'free', 'mine'] as const;
const responseViews = ['waiting', 'customer', 'answered', 'overdue', 'closed'] as const;
type InboxView = typeof quickViews[number] | typeof responseViews[number];

export class SyncSupportInbox extends PlatformPage {
    static i18nNamespace = 'sync';
    static override styles = [PlatformPage.styles, questionSearchStyles, css`
        :host { display: block; min-width: 0; }
        .desk {
            box-sizing: border-box; max-width: 60rem; margin-inline: auto;
            padding: var(--space-4); container: support-inbox / inline-size;
        }
        header, .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        h1 { font-size: var(--text-xl); margin: 0 auto 0 0; }
        .filters .toggle { margin-inline-start: auto; }
        .filters .extra { flex-basis: 100%; gap: var(--space-1); display: grid; ${responsiveColumns('auto-fit', 9, 'rem')} }
        .filters { border-block: 1px solid var(--border-subtle); padding-block: var(--space-1); }
        @container support-inbox (max-width: 34rem) {
            h1 { flex-basis: 100%; }
            header { gap: var(--space-1); justify-content: space-between; }
            .filters { gap: var(--space-1); }
        }
        article {
            margin-top: var(--space-3);
            padding: var(--space-4);
            border-radius: var(--radius-xl);
            border: 1px solid var(--border-subtle);
            background: var(--glass-solid-subtle);
        }
        h2 {
            display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
            font-size: var(--text-base); margin: 0 0 var(--space-2); overflow-wrap: anywhere;
        }
        .audience { display: inline-block; font-size: var(--text-sm); font-weight: var(--font-medium);
            color: var(--accent); background: var(--accent-subtle); padding: var(--space-1) var(--space-2);
            border-radius: var(--radius-md); }
        .actions { margin-top: var(--space-2); }
        .confirm {
            display: grid;
            gap: var(--space-2);
            margin-top: var(--space-3);
            padding: var(--space-3);
            border-radius: var(--radius-lg);
            background: var(--accent-subtle);
            overflow-wrap: anywhere;
        }
        .confirm p { margin: 0; }
        .actions span { font-size: var(--text-sm); color: var(--text-secondary); }
        .notes { margin-inline-start: auto; }
        .status { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin-block: var(--space-2); }
        .status p { margin: 0; }
        .unread { display: inline-flex; align-items: center; gap: var(--space-1);
            color: var(--accent); font-size: var(--text-sm); font-weight: var(--font-medium); }
        .unread::before { ${statusDot} content: ''; background: currentColor; }
        .claim-notice { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        .claim-notice bdi { overflow-wrap: anywhere; }
        .deadline { font-variant-numeric: tabular-nums; }
        .deadline[data-late=true] { color: var(--error); }
        p { color: var(--text-secondary); font-size: var(--text-sm); }
    `];
    private readonly locale = this.select(s => s.i18n.locale);
    private readonly account = this.select(s => s.auth);
    private readonly queues = this.useResource('worktracker/work_queues', {autoload: true});
    private readonly items = this.useResource('worktracker/work_items');
    private readonly channels = this.useResource('sync/channels', {autoload: true});
    private readonly mail = this.useOp('worktracker/resolve_mail');
    private readonly previews = this.useOp('sync/support_previews');
    private previewKey = '';
    private titles = new Map<string, string>();
    private activity = new Map<string, ThreadActivity>();
    private activityTimer = 0;
    private deadlineTimer = 0;
    private nextDeadline = 0;
    private session = 0;
    private failure: {owner?: string; channel?: string; root?: string} | null = null;
    private readonly claim = this.useOp('worktracker/work_item_claim');
    private readonly complete = this.useOp('worktracker/work_item_complete');
    private readonly release = this.useOp('worktracker/work_item_assign');
    private loaded = '';
    private offset = 0;
    private readonly pageSize = 30;
    private filter: InboxView = 'all';
    private showFilters = false;
    private readonly members = this.useOp('worktracker/work_queue_members_list');
    private handingOff = '';
    private successor = '';
    private failedHandoff = '';

    private readonly chat = this.useSlice('sync/chat_ui');
    private focusMessage = '';
    private readonly lookup = new SupportQuestionSearch(this, id => supportIdentity(this.channels.byId[id]),
        (channel, root) => this.openQuestion(channel, root));
    private searchOwner = '';
    private previewRevision = 0;
    private linking = '';
    private readonly catalog = new CreatedTaskCatalog(location.origin, 'include', async () => ({}), () =>
        this.isConnected && !!this.queueId && !!this.linking);

    constructor() {
        super();
        this.useEvent('sync/messages_store/thread_changed', event => {
            const row = event.payload;
            if (isPlainRecord(row) && this.questions.some(q => q.channelId === row.channel_id)) this.refreshActivity();
        });
        for (const type of ['sync/message/updated', 'sync/message/deleted']) {
            this.useEvent(type, event => {
                if (!isPlatformEventType(event, 'sync/message/updated') && !isPlatformEventType(event, 'sync/message/deleted')) return;
                const id = event.payload.message_id;
                if (this.questions.some(q => q.messageId === id)) {
                    this.titles.delete(id);
                    this.previewRevision++;
                    this.requestUpdate();
                }
            });
        }
    }

    private refreshActivity() {
        if (this.activityTimer) return;
        this.activityTimer = window.setTimeout(() => {
            this.activityTimer = 0;
            this.previewRevision++;
            this.requestUpdate();
        }, 120);
    }

    private get queueId() {
        if (!this.account.value.user?.user_id || this.account.value.activeCompanyId !== 'system') return undefined;
        return this.queues.items.find(isSupportQueue)?.work_queue_id;
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const owner = JSON.stringify([this.queueId, this.account.value.user?.user_id]);
        if (this.searchOwner !== owner) {
            this.searchOwner = owner;
            this.session++;
            this.loaded = this.handingOff = this.successor = this.failedHandoff = this.linking = this.focusMessage = '';
            this.failure = null;
            this.offset = 0;
            this.showFilters = false;
            this.filter = 'all';
            this.previewKey = '';
            this.titles.clear();
            this.activity.clear();
            this.lookup.reset();
        }
        if (this.queueId && this.loaded !== this.queueId) {
            const saved = this.chat.value.inboxPosition;
            if (saved && saved.userId === this.account.value.user?.user_id) {
                this.filter = [...quickViews, ...responseViews].find(view => view === saved.filter) ?? 'all';
                this.focusMessage = saved.message;
                this.lookup.find(saved.query, saved.index);
                this.load(saved.offset);
                this.chat.saveInboxPosition(null);
            } else this.load(0);
        }
        else if (this.queueId && this.offset > 0 && !this.items.loading && !this.items.refreshing
            && this.items.listTotal !== null && this.items.listTotal <= this.offset) {
            this.load(this.offset - this.pageSize);
        }
        this.loadPreviews();
        this.scheduleDeadline();
    }

    private scheduleDeadline() {
        const now = Date.now();
        let next = 0;
        if (this.queueId && !this.lookup.query.trim()) {
            for (const {item} of this.questions) {
                if (!item.response?.waiting_since || isTerminalWorkItemState(item.state)) continue;
                const at = readInstantMilliseconds(item.due_date);
                if (at && at > now && (!next || at < next)) next = at;
            }
        }
        if (next === this.nextDeadline) return;
        window.clearTimeout(this.deadlineTimer);
        this.nextDeadline = next;
        if (next) this.deadlineTimer = window.setTimeout(() => {
            this.nextDeadline = 0;
            this.requestUpdate();
        }, Math.min(next - now, 2_147_483_647));
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        if (!this.focusMessage || this.queues.loading || this.items.loading || this.items.refreshing || this.channels.loading
            || (this.lookup.query.trim() && !this.lookup.searchPage) || !this.loaded) return;
        const id = CSS.escape(this.focusMessage);
        const row = this.renderRoot.querySelector<HTMLElement>(`article[data-message="${id}"]`);
        const target = row ?? this.renderRoot.querySelector<HTMLElement>('article');
        const action = target?.querySelector('.reply') ?? this.renderRoot.querySelector('platform-modal-search-field');
        if (action instanceof PlatformButton || action instanceof PlatformModalSearchField) {
            this.focusMessage = '';
            void action.updateComplete.then(() => {
                if (!action.isConnected || this.shadowRoot?.activeElement) return;
                (target ?? action).scrollIntoView({block: 'nearest'});
                action.focus({preventScroll: true});
            });
        }
    }

    private isOverdue(item: WorkItem) {
        const deadline = readInstantMilliseconds(item.due_date);
        return !!item.response?.waiting_since && deadline !== null && deadline <= Date.now();
    }

    private get questions() {
        const queue = this.queueId;
        if (!queue) return [];
        return this.items.items.flatMap<{item: WorkItem; channelId: string | null; messageId: string | null}>(item => {
            if (item.company_id !== 'system' || !item.queue_only || item.assignment?.assignee_kind !== 'queue'
                || item.assignment.work_queue_id !== queue || isTerminalWorkItemState(item.state) !== (this.filter === 'closed')
                || (this.filter === 'answered' && (!item.response || item.response.waiting_since || item.response.waiting_for_customer))
                || (this.filter === 'waiting' && !item.response?.waiting_since)
                || (this.filter === 'customer' && !item.response?.waiting_for_customer)
                || (this.filter === 'overdue' && !this.isOverdue(item))
                || (this.filter === 'free' && item.assignment.claimed_by_user_id)
                || (this.filter === 'mine' && item.assignment.claimed_by_user_id !== this.account.value.user?.user_id)) return [];
            const source = item.links?.[0];
            if (source?.link_kind === 'mail_thread') return [{item, channelId: null, messageId: null}];
            return source?.link_kind === 'sync_message' && source.message_id
                ? [{item, channelId: source.channel_id, messageId: source.message_id}] : [];
        }).slice(0, this.pageSize);
    }

    private loadPreviews() {
        const ids = this.questions.flatMap(question => question.messageId ? [question.messageId] : []);
        const key = JSON.stringify([this.session, ids, this.previewRevision]);
        if (key === this.previewKey) return;
        this.previewKey = key;
        for (const id of this.titles.keys()) if (!ids.includes(id)) this.titles.delete(id);
        for (const id of this.activity.keys()) if (!ids.includes(id)) this.activity.delete(id);
        if (!ids.length || this.items.loading || this.items.refreshing) {
            if (ids.length) this.previewKey = '';
            return;
        }
        void this.previews.run({message_ids: ids}).then(result => {
            if (!this.isConnected || key !== this.previewKey) return;
            this.titles = new Map(result ? Object.entries(result.previews) : []);
            this.activity = new Map(result ? Object.entries(result.activity) : []);
            this.requestUpdate();
        });
    }

    private load(offset = this.offset) {
        const queue = this.queueId;
        if (!queue) return;
        this.loaded = queue;
        this.offset = Math.max(0, offset);
        this.items.load({
            work_queue_id: queue, exclude_terminal: this.filter !== 'closed', queue_unclaimed_only: this.filter === 'free',
            response_filter: this.filter === 'free' || this.filter === 'mine' || this.filter === 'all' ? null : this.filter,
            assignee_user_id: this.filter === 'mine' ? this.account.value.user?.user_id : null,
            limit: this.pageSize, offset: this.offset,
        });
    }

    override disconnectedCallback() {
        this.lookup.reset();
        this.session++;
        this.searchOwner = '';
        window.clearTimeout(this.activityTimer);
        window.clearTimeout(this.deadlineTimer);
        this.nextDeadline = this.activityTimer = 0;
        super.disconnectedCallback();
    }

    private openQuestion(channelId: string, message: string, target = message) {
        const userId = this.account.value.user?.user_id;
        if (!userId || !this.queueId) return;
        this.chat.saveInboxPosition({
            userId, message, filter: this.filter, offset: this.offset, query: this.lookup.query, index: this.lookup.matchOffset,
        });
        this.navigate('channel', {channelId}, {search: '?' + new URLSearchParams({message: target}).toString()});
    }

    private refresh() {
        this.failure = null;
        if (this.lookup.query.trim()) this.lookup.find(this.lookup.query, this.lookup.matchOffset);
        this.previewRevision++;
        this.queues.load();
        this.channels.load();
        this.load();
    }

    private async reassign(item: WorkItem, successor?: string) {
        if (this.release.busy || !this.queueId) return;
        this.failedHandoff = '';
        const session = this.session;
        const result = await this.release.run({
            work_item_id: item.work_item_id,
            assignment: {assignee_kind: 'queue', work_queue_id: this.queueId, claimed_by_user_id: successor ?? null},
        });
        if (session !== this.session || !this.queueId) return;
        if (!result) this.failedHandoff = item.work_item_id;
        else this.handingOff = this.successor = '';
        this.load();
    }

    private toggleHandoff(id: string) {
        this.successor = this.failedHandoff = '';
        this.handingOff = this.handingOff === id ? '' : id;
        if (this.handingOff && this.queueId) void this.members.run({work_queue_id: this.queueId});
        this.requestUpdate();
    }

    private handoff(item: WorkItem, destination: string, title: string) {
        if (this.handingOff !== item.work_item_id || !this.queueId) return nothing;
        if (this.members.busy) return html`<platform-spinner></platform-spinner>`;
        if (this.members.error) return html`<platform-button variant="ghost"
            @click=${() => this.members.run({work_queue_id: this.queueId})}>${this.t('support.retry')}</platform-button>`;
        const choices = queueMemberUserIds(this.members.lastResult, this.queueId)
            .filter(id => id !== this.account.value.user?.user_id && !isOwnQuestion(item, id));
        if (!choices.length) return html`<p role="status">${this.t('support.no_peer')}</p>`;
        if (choices.includes(this.successor)) return html`<div class="confirm" role="group">
            <strong>${this.t('support.confirm_transfer')}</strong>
            <bdi>${destination}</bdi>
            <p>${title}</p>
            <platform-user-chip user-id=${this.successor} size="sm" .interactive=${false}></platform-user-chip>
            <div class="actions">
                <platform-button class="confirm-transfer" ?disabled=${this.release.busy}
                    @click=${() => this.reassign(item, this.successor)}>${this.t('support.handoff')}</platform-button>
                <platform-button class="keep" variant="ghost" ?disabled=${this.release.busy}
                    @click=${() => this.toggleHandoff(item.work_item_id)}>${this.t('support.keep_owner')}</platform-button>
            </div>
        </div>`;
        return html`<div class="actions">
            ${choices.map(id => html`<platform-button class="peer" variant="ghost" ?disabled=${this.release.busy}
                @click=${() => { this.successor = id; this.requestUpdate(); }}>
                <platform-user-chip user-id=${id} size="sm" .interactive=${false}></platform-user-chip>
            </platform-button>`)}
        </div>`;
    }

    private relatedTasks(item: WorkItem, mine: boolean) {
        const links = item.links ?? [];
        const related = links.flatMap(link => link.link_kind === 'work_item' ? [link.work_item_id] : []);
        const userId = this.account.value.user?.user_id;
        const showPicker = this.linking === item.work_item_id;
        const busy = !!this.items.busyIds[item.work_item_id];
        return html`
            ${related.map(id => html`<div class="actions">
                <platform-button variant="ghost" @click=${() => this.openLinkedObject({kind: 'work_item', id})}>
                    ${this.t('support.related')} #${id.slice(-8)}
                </platform-button>
                ${mine ? html`<platform-button variant="ghost" ?disabled=${busy}
                    @click=${() => this.items.update(item.work_item_id, {
                        links: links.filter(link => link.link_kind !== 'work_item' || link.work_item_id !== id),
                    })}>${this.t('support.unlink')}</platform-button>` : nothing}
            </div>`)}
            ${mine && userId ? html`
                <platform-button class="link-task" variant="ghost" ?disabled=${busy} aria-expanded=${String(showPicker)}
                    @click=${() => {
                        this.linking = showPicker ? '' : item.work_item_id;
                        this.requestUpdate();
                    }}>${this.t(showPicker ? 'support.close_picker' : 'support.attach_task')}</platform-button>
                ${showPicker ? html`<platform-work-item-picker
                    .displayLocale=${this.locale.value} .platformOrigin=${location.origin}
                    .workspace=${{catalog: this.catalog, userId, companyId: item.company_id}}
                    .actionLabel=${this.t('support.attach_task')} .hint=${this.t('support.related_hint')}
                    .busy=${busy} .choose=${(id: string) => {
                        if (this.linking !== item.work_item_id || this.account.value.user?.user_id !== userId || !this.queueId) return;
                        this.linking = '';
                        if (!related.includes(id)) {
                            this.items.update(item.work_item_id, {links: [...links, {link_kind: 'work_item', work_item_id: id}]});
                        }
                        this.requestUpdate();
                    }}></platform-work-item-picker>` : nothing}
            ` : nothing}
        `;
    }

    private async change(item: WorkItem, action: 'claim' | 'complete') {
        const operation = action === 'claim' ? this.claim : this.complete;
        if (operation.busy || !this.queueId) return;
        const session = this.session;
        this.failure = null;
        const result = await operation.run({work_item_id: item.work_item_id, suppressErrorToast: true,
            ...(action === 'complete' && responseVersion(item.response))});
        if (session !== this.session || !this.queueId) return;
        const source = item.links?.[0];
        const params = operation.failureParams;
        if (!result) {
            this.failure = operation.failureCode === 'conflict' && params?.work_item_id === item.work_item_id
                && params.can_open === true && typeof params.claimed_by_user_id === 'string'
                && source?.link_kind === 'sync_message' && source.message_id
                ? {owner: params.claimed_by_user_id, channel: source.channel_id, root: source.message_id} : {};
        }
        this.load();
    }

    private failureNotice() {
        const failure = this.failure;
        if (!failure || !this.queueId) return nothing;
        const {owner, channel, root} = failure;
        const company = channel && supportIdentity(this.channels.byId[channel]);
        return html`<div role="alert" class="confirm claim-notice">
            ${owner && channel && root && company ? html`
                <bdi>${company.title} · #${root.slice(0, 8)}</bdi>
                <span>${this.t('support.claim_race')}</span>
                <platform-user-chip user-id=${owner} size="sm" .interactive=${false}></platform-user-chip>
                <platform-button @click=${() => this.openQuestion(channel, root)}>${this.t('support.replies')}</platform-button>
            ` : this.t('support.action_failed')}
            <platform-button variant="ghost" @click=${this.refresh}>${this.t('support.refresh')}</platform-button>
        </div>`;
    }

    private responseTime(item: WorkItem) {
        if (!item.response || isTerminalWorkItemState(item.state)) return nothing;
        if (!item.response.waiting_since) return html`<p>${this.t(item.response.waiting_for_customer ? 'support.waiting_customer' : 'support.answered')}</p>`;
        if (!item.due_date) return html`<p>${this.t('support.waiting_team')}</p>`;
        const overdue = this.isOverdue(item);
        return html`<p class="deadline" data-late=${String(overdue)}>
            ${this.t(overdue ? 'support.overdue' : 'support.reply_by')}
            <time datetime=${item.due_date}>${formatPlatformDateTime(item.due_date, this.locale.value)}</time>
        </p>`;
    }

    private async openMail(item: WorkItem) {
        const actor = this.account.value.user?.user_id;
        if (!actor || this.mail.busy || !this.queueId) return;
        const address = await this.mail.run({work_item_id: item.work_item_id});
        if (address && this.isConnected && this.queueId && actor === this.account.value.user?.user_id
            && address.work_item_id === item.work_item_id) {
            openMailMessage(this, address.mailbox_binding_id, String(address.uid));
        }
    }

    private card(item: WorkItem, channelId: string | null, messageId: string | null) {
        const company = channelId ? supportIdentity(this.channels.byId[channelId]) : null;
        if (channelId && !company) {
            return html`<article><p role="status">${this.t('support.unavailable')}</p>
                <platform-button variant="ghost" @click=${this.refresh}>${this.t('support.refresh')}</platform-button>
            </article>`;
        }
        const source = item.links?.[0];
        const activity = messageId ? this.activity.get(messageId) : undefined;
        const previous = source?.link_kind === 'sync_message' ? source.continues_message_id : null;
        const own = isOwnQuestion(item, this.account.value.user?.user_id);
        const closed = isTerminalWorkItemState(item.state);
        const owner = item.assignment?.assignee_kind === 'queue' ? item.assignment.claimed_by_user_id : null;
        const title = messageId ? this.titles.get(messageId) || `${this.t('support.open_question')} · #${messageId.slice(0, 8)}` : item.title;
        return html`
            <article data-channel=${channelId ?? nothing} data-message=${messageId ?? nothing}>
                <h2>
                    <span class="audience">${this.t(!company ? 'support.mail' : company.requester ? 'support.private' : 'support.open_shared')}</span>
                    <bdi>${company ? company.title : this.t('support.mail_role')}</bdi>
                </h2>
                <platform-work-item-row .item=${{...item, title, due_date: null}}></platform-work-item-row>
                <div class="status">
                    ${activity?.unread_count ? html`<span class="unread">${activity.mention_count
                        ? this.t('support.mentioned_you') : this.t('support.reply_unread')} · ${activity.unread_count}</span>` : nothing}
                    ${this.responseTime(item)}
                </div>
                <div class="actions">
                    ${channelId && messageId ? html`
                        <platform-button class="reply" icon="message-square"
                            aria-label=${this.t(activity?.mention_count ? 'support.go_mention' : activity?.unread_count ? 'support.go_reply' : 'support.to_chat')}
                            @click=${() => this.openQuestion(channelId, messageId, activity?.unread_message_id ?? messageId)}>
                        </platform-button>`
                        : html`<platform-button class="reply" ?disabled=${this.mail.busy}
                            @click=${() => this.openMail(item)}>${this.t('support.to_mail')}</platform-button>`}
                    ${previous && channelId ? html`<platform-button variant="ghost" class="earlier"
                        @click=${() => this.openQuestion(channelId, previous)}>
                        ${this.t('support.earlier')}</platform-button>` : nothing}
                    ${closed ? nothing : item.reply_intent ? html`
                        <span class="confirming" role="status">${this.t('support.desk_busy')}</span>
                        <platform-button variant="ghost" @click=${this.refresh}>${this.t('support.refresh')}</platform-button>
                    ` : own ? html`<span class="own-question">${this.t('support.own_question')}</span>` : !owner ? html`
                        <platform-button class="claim" variant="ghost" ?disabled=${this.claim.busy} @click=${() => this.change(item, 'claim')}>
                            ${this.t('support.claim')}
                        </platform-button>` : owner === this.account.value.user?.user_id ? html`
                        <platform-button class="release" variant="ghost" ?disabled=${this.release.busy || this.complete.busy}
                            @click=${() => this.reassign(item)}>${this.t('support.release')}</platform-button>
                        <platform-button class="handoff" variant="ghost" ?disabled=${this.release.busy || this.complete.busy}
                            aria-expanded=${String(this.handingOff === item.work_item_id)}
                            @click=${() => this.toggleHandoff(item.work_item_id)}>${this.t('support.handoff')}</platform-button>
                        <platform-button class="resolve" variant="ghost" ?disabled=${this.complete.busy || this.release.busy} @click=${() => this.change(item, 'complete')}>
                            ${this.t('support.resolve')}
                        </platform-button>` : html`<span>${this.t('support.taken')}</span>`}
                    ${own ? nothing : html`<platform-button variant="ghost" class="notes"
                        @click=${() => this.openLinkedObject({kind: 'work_item', id: item.work_item_id})}>
                        ${this.t('support.notes_hint')}
                    </platform-button>`}
                </div>
                ${this.failedHandoff === item.work_item_id ? html`<p role="alert">${this.t('support.transfer_failure')}</p>` : nothing}
                ${!closed && !item.reply_intent && owner === this.account.value.user?.user_id
                    ? this.handoff(item, company ? company.title : this.t('support.mail_role'), title) : nothing}
                ${this.relatedTasks(item, !closed && !item.reply_intent && !!owner && owner === this.account.value.user?.user_id)}
            </article>
        `;
    }

    private chooseView(value: InboxView) {
        this.filter = value;
        this.failure = null;
        this.handingOff = '';
        this.linking = '';
        this.showFilters = false;
        this.load(0);
        this.requestUpdate();
    }

    private viewButton(value: InboxView) {
        return html`<platform-button toolbar density="compact" variant=${this.filter === value ? 'primary' : 'ghost'}
            aria-pressed=${String(this.filter === value)} @click=${() => this.chooseView(value)}>
            ${this.t('support.show_' + value)}
        </platform-button>`;
    }

    override render() {
        const queue = this.queueId;
        const cards = this.questions;
        const searching = queue && this.lookup.query.trim();
        const busy = this.queues.loading || this.channels.loading || this.items.loading;
        const error = this.queues.error || this.channels.error || this.items.error;
        const total = this.items.listTotal ?? 0;
        return html`
            <section class="desk" aria-labelledby="queue-title">
            <header>
                <h1 id="queue-title">${this.t('support.queue')}</h1>
                ${queue ? html`<platform-button toolbar density="compact" variant="ghost" @click=${() =>
                    openUrlSameWindowOrTab(serviceObjectUrl({kind: 'work_queue', id: queue}))}>
                    ${this.t('support.team')}
                </platform-button>` : nothing}
                <platform-button toolbar density="compact" variant="ghost" @click=${this.refresh}>${this.t('support.refresh')}</platform-button>
                <platform-button toolbar density="compact" variant="ghost" @click=${() => this.navigate('shell')}>${this.t('sidebar.section_chats')}</platform-button>
            </header>
            ${queue ? this.lookup.field() : nothing}
            ${searching ? this.lookup.results(() => this.channels.load()) : html`
            ${queue ? html`<div class="actions filters">
                ${quickViews.map(value => this.viewButton(value))}
                <platform-button toolbar density="compact" class="toggle" icon="filter" icon-only variant=${this.showFilters ? 'secondary' : 'ghost'}
                    aria-label=${this.t('support.more_filters')} title=${this.t('support.more_filters')}
                    aria-expanded=${String(this.showFilters)}
                    @click=${() => { this.showFilters = !this.showFilters; this.requestUpdate(); }}></platform-button>
                ${this.showFilters ? html`<div class="extra">${responseViews.map(value => this.viewButton(value))}</div>`
                    : responseViews.map(value => value === this.filter ? html`
                        <platform-button toolbar density="compact" class="current" variant="secondary" @click=${() => this.chooseView('all')}
                            aria-label=${this.t('support.show_' + value) + ' · ' + this.t('support.reset_filters')}>
                            ${this.t('support.show_' + value)}<platform-icon name="x" size="16"></platform-icon>
                        </platform-button>
                    ` : nothing)}
                ${total > this.pageSize ? html`
                    <platform-button toolbar density="compact" variant="ghost" ?disabled=${busy || !this.offset}
                        @click=${() => this.load(this.offset - this.pageSize)}>${this.t('support.previous')}</platform-button>
                    <span aria-live="polite">${this.offset + 1}–${Math.min(this.offset + this.pageSize, total)} / ${total}</span>
                    <platform-button toolbar density="compact" variant="ghost" ?disabled=${busy || this.offset + this.pageSize >= total}
                        @click=${() => this.load(this.offset + this.pageSize)}>${this.t('support.next')}</platform-button>
                ` : nothing}
            </div>` : nothing}
            ${this.failureNotice()}
            ${queue && this.previews.error ? html`<p role="status">${this.t('support.preview_failed')}</p>` : nothing}
            ${busy ? html`<platform-spinner></platform-spinner>` : error ? html`<p role="alert">${this.t('support.queue_failed')}</p>`
                : !queue ? html`<p role="status">${this.account.value.activeCompanyId === 'system'
                    ? this.t('work_item.support_access', null, 'platform') : this.t('support.operators_only')}</p>`
                : cards.length ? repeat(cards, row => row.item.work_item_id,
                    ({item, channelId, messageId}) => this.card(item, channelId, messageId)) : html`
                    <p role="status">${this.t(this.filter === 'all' ? 'support.no_work' : 'support.no_matches')}</p>
                    ${this.filter !== 'all' ? html`<platform-button variant="ghost" @click=${() => this.chooseView('all')}>${this.t('support.reset_filters')}</platform-button>` : nothing}`}
            `}
            </section>
        `;
    }
}

customElements.define('sync-support-inbox', SyncSupportInbox);
