/**
 * sync-message-list — лента сообщений канала.
 *
 * Источник: slice `sync/messages_store.byChannelId[channelId]`
 * через общий контроллер с чатом звонка.
 * Группировка: по дням (sync-day-grouping helper) + по отправителю
 * (window 120s) — `position` прокидывается в каждый bubble.
 *
 * Прилипание к низу: при добавлении новых сообщений лента скроллится вниз,
 * если пользователь не отскроллил вверх вручную.
 *
 * Дозагрузка по курсору сохраняет положение первого сообщения.
 *
 * Скрытое API для родителя: scrollToMessageId(id) — листает
 * до сообщения, при необходимости подгружает историю циклом, диспатчит
 * `flash` action slice'а.
 */

import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { renderConversationSkeleton } from '@platform/lib/components/loading-skeleton.js';
import { peerPosition } from '../_helpers/read-position.js';
import { mentionParticipants } from '../_helpers/sync-mention-text.js';
import { MessageViewport, messageViewportStyles } from '../_helpers/message-viewport.js';
import { loadInitial, loadOlder, messageLane } from '../_helpers/message-actions.js';
import { isOutboxMessage } from './sync-message-delivery.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { skeletonStyles } from '@platform/lib/styles/shared/motion.styles.js';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { prefersReducedMotion } from '@platform/lib/utils/motion.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import './sync-message-bubble.js';
import { groupMessagesForRender } from '../_helpers/sync-day-grouping.js';


export class SyncMessageList extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
        threadId: { type: String, attribute: 'thread-id' },
        threadLoaded: {attribute: false},
        myUserId: { type: String, attribute: 'my-user-id' },
        channelType: { type: String, attribute: 'channel-type' },
    };
    declare channelId: string;
    declare threadId: string;
    declare threadLoaded?: boolean;
    declare myUserId: string;
    declare channelType: string;

    static override styles: CSSResultGroup = css`
        ${changeStyles}
        ${skeletonStyles}
        ${messageViewportStyles}
        :host {
            font-family: var(--font-sans);
            display: flex;
            flex-direction: column;
            flex: 1;
            min-height: 0;
            position: relative;
        }
        .scroll {
            flex: 1;
            min-height: 0;
            overflow-y: auto;
            overscroll-behavior: contain;
            touch-action: pan-y;
            padding: var(--island-page-inset);
            display: flex;
            flex-direction: column;
            justify-content: flex-start;
            align-items: stretch;
            gap: var(--space-3);
        }
        /* The desktop lane reaches the right edge. A left-docked panel can also cover the sidebar. */
        @media (min-width: 768px) {
            .scroll {
                --free-space: max(0px, 100% - 18rem);
                padding-right: calc(var(--island-page-inset) + min(var(--free-space), var(--platform-drawer-right-inset, 0px)));
                padding-left: calc(var(--island-page-inset) + clamp(0px,
                    100% - 100vw + var(--platform-drawer-left-inset, 0px), var(--free-space)));
            }
        }
        .unread-jump { margin-block: var(--space-1); }
        .scroll > sync-message-bubble {
            flex: 0 0 auto;
            width: 100%;
            height: auto;
        }
        @media (max-width: 767px) {
            .scroll { padding: var(--space-4); }
        }
        .day {
            display: flex;
            justify-content: center;
            margin: var(--space-3) 0;
        }
        .day-pill {
            font-size: var(--text-xs);
            color: var(--text-secondary);
            background: var(--glass-tint-subtle);
            border: 1px solid var(--glass-border-medium);
            padding: 4px 12px;
            border-radius: var(--radius-full);
            font-weight: var(--font-medium);
        }
        platform-empty-state { margin: auto; }
        .initial-error {
            overflow-wrap: anywhere;
            margin: auto;
            max-width: 28rem;
            padding: var(--space-4);
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: var(--space-2);
            text-align: center;
            color: var(--error);
            font-size: var(--text-sm);
            line-height: 1.4;
        }
        .retry-history {
            padding: var(--space-1) var(--space-2);
            border: 0;
            border-radius: var(--radius-sm);
            background: transparent;
            color: inherit;
            font: inherit;
            font-weight: 600;
            text-decoration: underline;
            cursor: pointer;
        }
        .initial-error platform-icon { color: var(--error); }
        .older-error {
            color: var(--error);
            font-size: var(--text-xs);
            line-height: 1.35;
            text-align: center;
            padding: 0 var(--space-3);
        }
        .loading-banner {
            margin: 0;
            text-align: center;
            padding: var(--space-2);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            display: flex;
            align-items: center;
            justify-content: center;
            gap: var(--space-2);
        }
        .skeleton-conversation {
            min-height: 0;
            overflow: clip;
            padding: var(--space-3);
        }
    `;
    private _store: ControllerFor<'sync/messages_store'>;
    private readonly _channels = this.useResource('sync/channels');
    private _members: ResourceController;
    private _history: OpController;
    private readonly _viewport = new MessageViewport(() => this.requestUpdate(), () => void this._maybeLoadOlder(), this.useOp('sync/channel_mark_read'));
    private readonly _callUi = this.useSlice('sync/call_ui');

    private get _laneKey() { return JSON.stringify([this.channelId, this.threadId]); }

    private readonly changes = new ChangedEntries(this);

    constructor() {
        super();
        this.channelId = '';
        this.threadId = '';
        this.myUserId = '';
        this.channelType = '';
        this._store = this.useSlice('sync/messages_store');
        this._members = this.useResource('sync/company_members');
        this._history = this.useOp('sync/messages');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.addEventListener('jump-to-message', this._onJumpToMessage);
    }

    override disconnectedCallback(): void {
        this.removeEventListener('jump-to-message', this._onJumpToMessage);
        this._viewport.disconnect();
        super.disconnectedCallback();
    }

    _items() {
        return messageLane(this._channelData(), this.threadId);
    }

    _channelData() {
        return this._store.value.byChannelId[this.channelId];
    }

    async _maybeLoadOlder() {
        if (this.threadId) return;
        const scroll = this._viewport.scroll;
        if (scroll) await loadOlder(this._store, this._history, this.channelId, scroll, () => this.updateComplete);
    }

    /** Закрепы хранятся на канале (`pinned_message_ids`), не в теле MessageRead. */
    _pinnedIdsSet(): Set<string> {
        const slice = this._channels.state;
        if (!slice || !Array.isArray(slice.items)) return new Set<string>();
        const ch = slice.items.find((c: Record<string, unknown>) => c && c.channel_id === this.channelId);
        if (!ch || !Array.isArray(ch.pinned_message_ids)) return new Set<string>();
        return new Set<string>((ch.pinned_message_ids as string[]).filter((id) => typeof id === 'string' && id !== ''));
    }

    _messageForBubble(raw: Record<string, unknown>, pinnedSet: ReadonlySet<string>) {
        const mid = typeof raw.message_id === 'string' ? raw.message_id : '';
        const pinned = mid !== '' && pinnedSet.has(mid);
        return Object.freeze({ ...raw, is_pinned: pinned });
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const {activeCall, overlayMinimized} = this._callUi.value;
        const reading = (!this.threadId || this.threadLoaded) && (!activeCall || overlayMinimized) && this._channelData()?.loadedId;
        this._viewport.bind(this.renderRoot.querySelector<HTMLElement>('.scroll'), this._laneKey, this._items(),
            reading ? this.channelId : '', this._channelData()?.loadedId ?? null, this.threadId, this.myUserId);
    }

    _onJumpToMessage = (e: Event) => {
        if (!(e instanceof CustomEvent)) return;
        const detail = e.detail;
        if (!isPlainRecord(detail)) return;
        const messageId = detail.messageId;
        if (typeof messageId !== 'string') return;
        this.scrollToMessageId(messageId);
    };

    async scrollToMessageId(messageId: string) {
        if (!messageId) return false;
        const lane = this._laneKey;
        const visited = new Set<string>();
        while (this.isConnected && this._laneKey === lane) {
            await this.updateComplete;
            const el = this.renderRoot.querySelector(`sync-message-bubble[data-id="${CSS.escape(messageId)}"]`);
            if (el) {
                if (this.threadId) this._viewport.reveal(el);
                else el.scrollIntoView({ behavior: prefersReducedMotion() ? 'instant' : 'smooth', block: 'center' });
                this._store.flash({ messageId });
                window.setTimeout(() => this._store.clearFlash(null), 1800);
                return true;
            }
            const channelData = this._channelData();
            const cursor = channelData?.pagination.oldestCursor;
            if (this.threadId || !cursor || channelData?.page || visited.has(cursor)) break;
            visited.add(cursor);
            await this._maybeLoadOlder();
        }
        return false;
    }

    override render(): TemplateResult {
        const channelData = this._channelData();
        const items = this._items();
        if (!channelData || (channelData.page && items.length === 0)) {
            return html`
                <p class="loading-banner" role="status">${this.t('message_list.loading_messages')}</p>
                ${renderConversationSkeleton()}
            `;
        }
        const initialError = typeof channelData.error === 'string' && channelData.error !== ''
            ? channelData.error
            : null;
        const retry = html`<button type="button" class="retry-history"
            @click=${() => loadInitial(this._store, this._history, this.channelId)}>${this.t('message_list.retry')}</button>`;
        if (items.length === 0 && initialError !== null) {
            return html`
                <div class="scroll">
                    <div class="initial-error" role="alert">
                        <platform-icon name="alert-circle" size="28"></platform-icon>
                        <p>${this.t('message_list.load_failed', { error: initialError })}</p>
                        ${retry}
                    </div>
                </div>
            `;
        }
        // Older history and the first load of a thread are baselines, not incoming messages.
        if (channelData.loadedId && (!this.threadId || this.threadLoaded)) {
            this.changes.observe(JSON.stringify([this._laneKey, channelData.loadedId]),
                items.filter(row => !isOutboxMessage(row)), row => row.message_id, row => String(!!row.thread_anchor));
        }
        const notice = this.changes.removalNotice(this.t('list_removed', null, 'platform'));
        if (items.length === 0) {
            return html`${notice}<div class="scroll"><platform-empty-state icon="chat" title=${this.t('message_list.empty')}></platform-empty-state></div>`;
        }
        const grouped = groupMessagesForRender(items, (k: string) => this.t(k), this.platformLocale);
        const participants = mentionParticipants(this._members.items, channelData.items);
        if (this.myUserId) participants.set(this.myUserId, {user_id: this.myUserId, name: this.t('composer.you')});
        const members = [...participants.values()];
        const pinnedSet = this._pinnedIdsSet();
        const peerRead = peerPosition(this._channels.state, this.channelId);
        const loadingOlder = channelData.page?.older;
        const olderError = typeof channelData.olderError === 'string' && channelData.olderError !== ''
            ? channelData.olderError
            : null;
        return html`
            ${notice}
            <div class="scroll">
                ${loadingOlder ? html`<div class="loading-banner" role="status"><platform-spinner size="xs"></platform-spinner><span>${this.t('message_list.loading_history')}</span></div>` : ''}
                ${initialError ? html`<div class="older-error" role="alert">${this.t('message_list.load_failed', {error: initialError})} ${retry}</div>` : ''}
                ${olderError ? html`<div class="older-error" role="alert">
                    ${this.t('message_list.older_failed', {error: olderError})}
                    <button type="button" class="retry-history" @click=${this._maybeLoadOlder}>${this.t('message_list.retry')}</button>
                </div>` : ''}
                ${grouped.map((entry) => entry.kind === 'day'
                    ? html`<div class="day" data-day-key=${entry.key}><span class="day-pill">${entry.label}</span></div>`
                    : html`<sync-message-bubble
                        .message=${this._messageForBubble(entry.message, pinnedSet)}
                        .members=${members}
                        .peerRead=${peerRead}
                        .arrival=${this.changes.has(entry.message.message_id)}
                        .insideThread=${!!this.threadId}
                        my-user-id=${this.myUserId}
                        channel-type=${this.channelType}
                        data-position=${entry.position}
                        data-id=${entry.message.message_id}
                    ></sync-message-bubble>`
                )}
            </div>
            ${this._viewport.button(items, this._laneKey, count => count
                ? this.t('message_list.unread_jump_title', {count}) : this.t('message_list.jump_latest'))}
        `;
    }
}

customElements.define('sync-message-list', SyncMessageList);
