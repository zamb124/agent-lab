/**
 * sync-channel-page — главный экран чата (по `/sync/c/:channelId`).
 *
 * Состав: <sync-chat-header>, <sync-pin-strip>, <sync-selection-bar>,
 * <sync-message-list>, <sync-message-composer>, <sync-thread-drawer>,
 * <sync-message-context-menu>.
 *
 * Mount-логика: при смене channelId — `useOp('sync/messages').run({ channel_id })`,
 * `useResource('sync/channels').selectChannel({ channelId })` (channel_selected)
 * Отметку чтения отправляет MessageViewport после отображения конца ленты.
 */

import { actionRow } from '@platform/lib/styles/shared/button.styles.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { supportSearch, supportSource, supportTopic } from '@platform/lib/utils/linked-objects.js';
import { supportAudience } from '../components/_helpers/sync-channel-display.js';
import { supportIdentity, supportSide } from '../_helpers/sync-id-resolvers.js';
import { loadInitial } from '../_helpers/message-actions.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '../components/sync-chat-header.js';
import '../components/sync-pin-strip.js';
import '../components/sync-selection-bar.js';
import { SyncMessageList } from '../components/sync-message-list.js';
import {SyncMessageComposer} from '../components/sync-message-composer.js';
import {questionSearchStyles, SupportQuestionSearch} from '../_helpers/support-question-search.js';
import '../components/sync-message-context-menu.js';
import '../components/sync-thread-drawer.js';

export class SyncChannelPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
    };
    declare channelId: string;

    static override styles: CSSResultGroup = [questionSearchStyles, css`
        :host {
            display: flex;
            flex-direction: column;
            flex: 1;
            height: 100%;
            min-height: 0;
            position: relative;
        }
        .body {
            flex: 1;
            min-height: 0;
            overflow: hidden;
            display: flex;
        }
        @media (max-width: 767px) {
            .body:has(sync-thread-drawer[open]) .body-main { display: none; }
        }
        .body-main {
            flex: 1;
            min-height: 0;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }
        .support-audience {
            display: flex;
            gap: var(--space-2);
            align-items: center;
            padding: var(--space-2) var(--space-3);
            margin: var(--space-1) var(--space-3);
            border-radius: var(--radius-md);
            font-size: var(--text-sm);
            line-height: 1.4;
            color: var(--text-secondary);
            background: var(--accent-subtle);
            overflow-wrap: anywhere;
        }
        .support-audience span { flex: 1 1 13rem; min-width: 0; }
        .support-audience { flex-wrap: wrap; }
        .support-audience platform-icon { color: var(--accent); flex: none; }
        .support-audience strong { color: var(--text-primary); }
        .read-error {
            margin: 0;
            padding: 6px var(--space-4);
            font-size: var(--text-xs);
            line-height: 1.35;
            text-align: center;
            color: var(--error);
            background: color-mix(in srgb, var(--error) 14%, transparent);
        }
        .question-tabs, .actions {
            ${actionRow}
            flex-wrap: wrap;
        }
        .question-tabs {
            padding: var(--space-2) var(--space-3);
            border-bottom: 1px solid var(--border-subtle);
        }
        .new-question { margin-inline-start: auto; }
        .history {
            flex: 1;
            overflow: auto;
            padding: 0 var(--space-4) var(--space-4);
            min-height: 0;
        }
        .history > * { max-width: 46rem; margin-inline: auto; }
        .history article {
            margin-top: var(--space-3);
            padding: var(--space-3);
            background: var(--glass-solid-subtle);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-lg);
        }
        .history h2 { font-size: var(--text-sm); }
        .history .audience { color: var(--accent); margin-inline-end: var(--space-2); }
        .history .actions { color: var(--text-secondary); font-size: var(--text-sm); justify-content: space-between; }
        :host([data-history]) .body, :host([data-history]) sync-pin-strip, :host([data-history]) sync-selection-bar { display:none; }
    `];
    private readonly account = this.select(s => s.auth);
    private readonly search = this.select(s => s.router.search);
    private historyView: 'mine' | 'company' | null = null;
    private historyOwner = '';
    private questions?: SupportQuestionSearch;
    private addressed = '';
    private missing = '';
    private _channels: ControllerFor<'sync/channels'>;
    private locate?: ControllerFor<'sync/locate_message'>;
    private previews?: ControllerFor<'sync/support_previews'>;
    private readonly changedThreads = new Set<string>();
    private readonly failedThreads = new Set<string>();
    private activityTimer = 0;
    private refreshingActivity = false;
    private activitySession = 0;
    private _messages: OpController;
    private _messagesStore: ControllerFor<'sync/messages_store'>;
    private _markRead: OpController;

    constructor() {
        super();
        this.channelId = '';
        // The header, feed, composer and thread share this page's data.
        this._channels = this.useResource('sync/channels', { autoload: true });
        this.useResource('sync/company_members', { autoload: true });
        this._messages = this.useOp('sync/messages');
        this._messagesStore = this.useSlice('sync/messages_store');
        this._markRead = this.useOp('sync/channel_mark_read');
        this.useEvent('sync/context/company_cleared', () => this.resetActivity());
        this.useEvent('sync/messages_store/thread_changed', event => {
            const p = event.payload;
            if (!isPlainRecord(p) || p.channel_id !== this.channelId || typeof p.thread_id !== 'string') return;
            this.changedThreads.add(p.thread_id);
            this.scheduleActivity();
        });
        this.useEvent('sync/context/channel_revoked', event => {
            if (!isPlainRecord(event.payload) || event.payload.channel_id !== this.channelId) return;
            this.resetActivity();
            this.addressed = this.missing = '';
            this.navigate('shell', {}, {replace: true, search: ''});
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.addEventListener('jump-to-message', this._onJumpToMessageFromPinStrip);
    }

    override disconnectedCallback(): void {
        this.resetActivity();
        this.questions?.reset();
        this.historyView = null;
        this.removeEventListener('jump-to-message', this._onJumpToMessageFromPinStrip);
        super.disconnectedCallback();
    }

    private resetActivity() {
        this.activitySession++;
        this.changedThreads.clear();
        this.failedThreads.clear();
        window.clearTimeout(this.activityTimer);
        this.activityTimer = 0;
    }

    // History and previews are authoritative snapshots. Wait for in-flight pages
    // and combine deliveries, edits, deletes and receipts for the same roots.
    private scheduleActivity() {
        if (!this.changedThreads.size || this.activityTimer || this.refreshingActivity
            || this._messagesStore.value.byChannelId[this.channelId]?.page) return;
        this.activityTimer = window.setTimeout(() => {
            this.activityTimer = 0;
            void this.refreshActivity();
        }, 120);
    }

    private async refreshActivity() {
        const channel = this.channelId;
        const feed = this._messagesStore.value.byChannelId[channel];
        if (feed?.page) return;
        const roots = (feed?.items ?? []).flatMap(row =>
            typeof row.message_id === 'string' && typeof row.support_thread_id === 'string'
            && this.changedThreads.has(row.support_thread_id)
                ? [{id: row.message_id, thread: row.support_thread_id}] : []);
        this.changedThreads.clear();
        if (!roots.length) return;
        const session = this.activitySession;
        this.refreshingActivity = true;
        this.previews ??= this.useOp('sync/support_previews');
        try {
            while (roots.length) {
                const batch = roots.splice(0, 100);
                const result = await this.previews.run({message_ids: batch.map(row => row.id)});
                if (session !== this.activitySession || channel !== this.channelId || !this.isConnected) return;
                const current = this._messagesStore.value.byChannelId[channel];
                if (!current) return;
                if (current.page || current.loadedId !== feed?.loadedId) {
                    for (const row of [...batch, ...roots]) this.changedThreads.add(row.thread);
                    return;
                }
                const ids = [];
                for (const row of batch) {
                    if (this.changedThreads.has(row.thread)) continue;
                    if (!result) {
                        this.failedThreads.add(row.thread);
                        continue;
                    }
                    this.failedThreads.delete(row.thread);
                    ids.push(row.id);
                }
                if (ids.length && result) this.dispatch('sync/messages_store/thread_activity', {
                    channel_id: channel, message_ids: ids, activity: result.activity,
                });
            }
        } finally {
            this.refreshingActivity = false;
            this.requestUpdate();
            this.scheduleActivity();
        }
    }

    private retryActivity() {
        for (const id of this.failedThreads) this.changedThreads.add(id);
        this.failedThreads.clear();
        this.requestUpdate();
        this.scheduleActivity();
    }

    /**
     * Полоска закрепов — sibling `sync-message-list`, не предок: всплывающее
     * DOM-событие ловим на странице и вызываем публичный API списка (скролл + flash).
     */
    _onJumpToMessageFromPinStrip = (e: Event) => {
        if (!(e instanceof CustomEvent)) return;
        const detail = e.detail;
        if (!isPlainRecord(detail)) return;
        const messageId = detail.messageId;
        if (typeof messageId !== 'string' || messageId === '') return;
        const root = this.shadowRoot;
        if (root === null) return;
        const list = root.querySelector('sync-message-list');
        if (!(list instanceof SyncMessageList)) return;
        e.stopPropagation();
        list.scrollToMessageId(messageId);
    };

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('channelId')) this.resetActivity();
        const owner = JSON.stringify([this.channelId, this.account.value.activeCompanyId, this.account.value.user?.user_id, this.search.value]);
        if (this.historyOwner !== owner || (this.historyView && !this.customerChannel(this.channelId, false))) {
            this.historyOwner = owner;
            this.questions?.reset();
            this.historyView = null;
        }
        this.toggleAttribute('data-history', !!this.historyView);
        if (changed.has('channelId') && this.channelId) {
            const channelId = this.channelId;
            this._channels.selectChannel({ channelId });
            void loadInitial(this._messagesStore, this._messages, channelId);
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this.scheduleActivity();
        if (this.historyView) return;
        const query = new URLSearchParams(this.search.value);
        const message = query.get('message');
        if (!message) {
            this.addressed = '';
            this.missing = '';
            return;
        }
        const channel = this.channelId;
        const key = JSON.stringify([channel, message]);
        const feed = this._messagesStore.value.byChannelId[channel];
        if (!feed?.loadedId || feed.page || this.addressed === key) return;
        const list = this.renderRoot.querySelector('sync-message-list');
        if (!(list instanceof SyncMessageList)) return;
        this.addressed = key;
        void this.openAddress(list, key, channel, message);
    }

    private async openAddress(list: SyncMessageList, key: string, channel: string, message: string) {
        const current = () => this.isConnected && this.addressed === key && this.channelId === channel;
        const row = this._messagesStore.value.byChannelId[channel]?.items.find(item => item.message_id === message);
        let root = message;
        let thread: string | null = null;
        if (!row || row.thread_id) {
            this.locate ??= this.useOp('sync/locate_message');
            const address = await this.locate.run({channel_id: channel, message_id: message});
            if (!current()) return;
            if (!address || address.channel_id !== channel || address.message_id !== message) {
                this.missing = key;
                this.requestUpdate();
                return;
            }
            root = address.root_message_id;
            thread = address.thread_id;
        }
        const found = await list.scrollToMessageId(root);
        if (!current()) return;
        this.missing = found ? '' : key;
        if (found) {
            const source = this._messagesStore.value.byChannelId[channel]?.items.find(item => item.message_id === root);
            const id = thread ?? source?.support_thread_id;
            if (typeof id === 'string') {
                this.dispatch('sync/threads/open_requested', {threadId: id, messageId: thread ? message : null});
            }
        }
        this.requestUpdate();
    }

    _markReadChannelId(): string {
        const request = this._markRead.state.lastRequest;
        const payload = request !== null && isPlainRecord(request.payload) ? request.payload : null;
        return payload !== null && typeof payload.channel_id === 'string' ? payload.channel_id : '';
    }

    _markReadFailure(): string | null {
        const error = this._markRead.error;
        if (error === null || error === '' || this._markReadChannelId() !== this.channelId) return null;
        return error;
    }

    private customerChannel(id: string, match = true) {
        const identity = supportIdentity(this._channels.byId[id]);
        const {activeCompanyId, user} = this.account.value;
        if (supportSide(identity, activeCompanyId, user?.user_id) !== 'customer') return null;
        if (match && this.historyView === 'company' && identity?.requester) return null;
        return identity;
    }

    private showQuestions(view: 'mine' | 'company') {
        if (this.historyView === view) {
            this.closeQuestions();
            return;
        }
        this.historyView = view;
        this.addressed = '';
        this.questions ??= new SupportQuestionSearch(this, id => this.customerChannel(id), (channelId, message) => {
            if (!this.historyView || !this.customerChannel(channelId)) return;
            this.closeQuestions();
            this.navigate('channel', {channelId}, {search: '?' + new URLSearchParams({message}).toString()});
        });
        this.questions.find(this.questions.query, 0, view);
    }

    private closeQuestions() {
        this.historyView = null;
        this.questions?.reset();
        this.requestUpdate();
    }

    private startQuestion() {
        this.closeQuestions();
        this.dispatch('sync/threads/drawer_closed', null);
        const params = new URLSearchParams(this.search.value);
        if (params.has('message')) {
            this.navigate('channel', {channelId: this.channelId}, {search: supportSearch(params.get('from'), false, params.get('topic'))});
        }
        const composer = this.renderRoot.querySelector('sync-message-composer');
        if (composer instanceof SyncMessageComposer) composer.focusRootDraft();
    }

    _channel() {
        return this._channels.items.find((c) => c.channel_id === this.channelId);
    }

    override render(): TemplateResult {
        const channel = this._channel();
        const channelType = channel && typeof channel.type === 'string' ? channel.type : '';
        const myUserId = this.account.value.user?.user_id ?? '';
        const failure = this._markReadFailure();
        const feed = this._messagesStore.value.byChannelId[this.channelId];
        const support = supportIdentity(channel);
        const side = supportSide(support, this.account.value.activeCompanyId, myUserId);
        const isCustomer = side === 'customer';
        const params = new URLSearchParams(this.search.value);
        const source = isCustomer ? supportSource(params.get('from')) : undefined;
        const topic = supportTopic(source?.id, params.get('topic'));
        const unavailable = !channel || Boolean(feed?.error && !feed.items.length)
            || (channelType === 'support' && !support);
        return html`
            <sync-chat-header .channelId=${this.channelId} .supportSource=${source?.id}></sync-chat-header>
            ${failure !== null && !unavailable ? html`<p class="read-error" role="alert">${this.t('channel_page.read_failed', { error: failure })}</p>` : ''}
            ${this.missing && this.missing === JSON.stringify([this.channelId, new URLSearchParams(this.search.value).get('message')])
                ? html`<div role="alert" class="read-error">${this.t('support.message_missing')}
                    <platform-button variant="ghost" @click=${() => {
                        this.missing = '';
                        this.addressed = '';
                        this.requestUpdate();
                    }}>${this.t('support.retry')}</platform-button>
                    <platform-button variant="ghost" @click=${() => this.navigate('channel', {channelId: this.channelId}, {replace: true, search: ''})}>
                        ${this.t('support.to_chat')}
                    </platform-button></div>` : null}
            ${isCustomer && (!unavailable || this.historyView) ? html`
                <div class="question-tabs">
                    ${(['mine','company'] as const).map(view => html`
                        <platform-button density="compact" variant=${this.historyView === view ? 'primary' : 'ghost'}
                            aria-pressed=${String(this.historyView === view)} class=${view}
                            @click=${() => this.showQuestions(view)}>${this.t('support.show_' + view)}</platform-button>
                    `)}
                    <platform-button density="compact" class="new-question" variant="ghost" icon="plus"
                        aria-label=${this.t('support.new_question')} @click=${this.startQuestion}></platform-button>
                </div>
                ${this.historyView && this.questions ? html`
                    <section class="history" @keydown=${(event: KeyboardEvent) => {
                        if (event.key === 'Escape') {
                            event.stopPropagation();
                            this.renderRoot.querySelector<HTMLElement>('.' + this.historyView)?.focus();
                            this.closeQuestions();
                        }
                    }}>
                        ${this.questions.field()}
                        ${this.questions.results(() => this._channels.load())}
                    </section>
                ` : null}
            ` : null}
            <sync-pin-strip .channelId=${this.channelId}></sync-pin-strip>
            <sync-selection-bar .privateSupport=${!!channel?.support_requester_id} .channelId=${this.channelId}></sync-selection-bar>
            <div class="body">
                <div class="body-main">
                    <sync-message-list
                        .channelId=${this.channelId}
                        my-user-id=${myUserId}
                        channel-type=${channelType}
                    ></sync-message-list>
                    ${this.failedThreads.size && feed && !feed.error ? html`
                        <div class="read-error activity-error" role="status">
                            ${this.t('support.activity_failed')}
                            <platform-button variant="ghost" density="compact" @click=${this.retryActivity}>
                                ${this.t('support.retry')}
                            </platform-button>
                        </div>` : null}
                    ${support ? html`
                        <div class="support-audience" role="note">
                            ${supportAudience(support, myUserId, key => this.t(key))}
                            ${isCustomer ? html`
                                <platform-button variant="ghost" density="compact"
                                    @click=${() => this.navigate('support', {}, { search: supportSearch(source?.id, !support.requester, topic?.id) })}>
                                    ${this.t(support.requester ? 'support.open_shared' : 'support.open_private')}
                                </platform-button>` : side && typeof side === 'object' ? html`
                                    <platform-button variant="ghost" @click=${() => this.switchCompany(side.id)}>
                                        ${this.t('support.switch_for_reply', {company: side.name})}
                                    </platform-button>` : html`<span class="choose-question">${this.t('support.choose_question')}</span>`}
                        </div>
                    ` : !feed?.error && (channelType === 'support' || (!channel && !this._channels.loading && !this._channels.refreshing)) ? html`
                        <div role="alert" class="read-error">
                            ${this.t(channelType === 'support' ? 'support.unavailable' : 'support.chat_missing')}
                            <platform-button variant="ghost" @click=${() => this._channels.load()}>${this.t('support.retry')}</platform-button>
                            <platform-button variant="ghost" @click=${() => this.navigate('shell')}>${this.t('sidebar.section_chats')}</platform-button>
                        </div>` : null}
                    ${unavailable || (support && !isCustomer) ? null : html`<sync-message-composer .channelId=${this.channelId}
                        .supportService=${source ? this.t(topic?.nameKey ?? source.nameKey, null, 'platform') : ''}></sync-message-composer>`}
                </div>
                <sync-thread-drawer .channelId=${this.channelId}></sync-thread-drawer>
            </div>
            <sync-message-context-menu .privateSupport=${!!channel?.support_requester_id} .channelId=${this.channelId}></sync-message-context-menu>
        `;
    }
}

customElements.define('sync-channel-page', SyncChannelPage);
