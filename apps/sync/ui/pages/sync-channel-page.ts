/**
 * sync-channel-page — главный экран чата (по `/sync/c/:channelId`).
 *
 * Состав: <sync-chat-header>, <sync-pin-strip>, <sync-selection-bar>,
 * <sync-message-list>, <sync-message-composer>, <sync-thread-drawer>,
 * <sync-message-context-menu>.
 *
 * Mount-логика: при смене channelId — `useOp('sync/messages').run({ channel_id })`,
 * `useResource('sync/channels').selectChannel({ channelId })` (channel_selected)
 * + `useOp('sync/channel_mark_read').run` для обнуления unread.
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/platform-spinner.js';
import '../components/sync-chat-header.js';
import '../components/sync-pin-strip.js';
import '../components/sync-selection-bar.js';
import { SyncMessageList } from '../components/sync-message-list.js';
import '../components/sync-message-composer.js';
import '../components/sync-message-context-menu.js';
import '../components/sync-thread-drawer.js';
import { SYNC_MESSAGE_CREATED } from '../events/types.js';

export class SyncChannelPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
    };
    declare channelId: string;

    static override styles: CSSResultGroup = css`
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
        .body-main {
            flex: 1;
            min-height: 0;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }
        .read-status,
        .read-error {
            margin: 0;
            padding: 6px var(--space-4);
            font-size: var(--text-xs);
            line-height: 1.35;
            text-align: center;
        }
        .read-status {
            color: var(--text-tertiary);
            background: var(--glass-tint-subtle);
        }
        .read-error {
            color: var(--error);
            background: color-mix(in srgb, var(--error) 14%, transparent);
        }
    `;
    private _channels: ControllerFor<'sync/channels'>;
    private _messages: OpController;
    private _messagesStore: ControllerFor<'sync/messages_store'>;
    private _markRead: OpController;
    private _authSel: SelectController<AuthUser | null>;
    private _lastLoadedChannel: string;
    private _loadSeq: number;

    constructor() {
        super();
        this.channelId = '';
        this._channels = this.useResource('sync/channels', { autoload: true });
        this._messages = this.useOp('sync/messages');
        this._messagesStore = this.useSlice('sync/messages_store');
        this._markRead = this.useOp('sync/channel_mark_read');
        this._authSel = this.select((s) => s.auth.user);
        this._lastLoadedChannel = '';
        this._loadSeq = 0;
        this.useEvent(SYNC_MESSAGE_CREATED, (event) => this._onMessageCreated(event));
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.addEventListener('jump-to-message', this._onJumpToMessageFromPinStrip);
    }

    override disconnectedCallback(): void {
        this.removeEventListener('jump-to-message', this._onJumpToMessageFromPinStrip);
        super.disconnectedCallback();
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

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (this.channelId && this._lastLoadedChannel !== this.channelId) {
            const channelId = this.channelId;
            this._lastLoadedChannel = channelId;
            this._channels.selectChannel({ channelId });
            this._loadMessagesForChannel(channelId);
            void this._markRead.run({ channel_id: channelId });
        }
    }

    async _loadMessagesForChannel(channelId: string) {
        const seq = ++this._loadSeq;
        this._messagesStore.startInitial({ channelId });
        await this._messages.run({ channel_id: channelId, limit: 50 });
        if (seq !== this._loadSeq || this.channelId !== channelId) return;
        const result = this._messages.lastResult;
        if (!isPlainRecord(result) || !Array.isArray(result.items)) {
            const error = this._messages.error;
            if (error === null || error === '') {
                throw new Error('sync channel: message list failure message required');
            }
            this._messagesStore.failInitial({ channelId, message: error });
            return;
        }
        this._messagesStore.loadedInitial({ channelId, result });
    }

    _onMessageCreated(event: PlatformEvent) {
        if (!isPlainRecord(event.payload)) return;
        if (event.payload.channel_id !== this.channelId) return;
        this._markRead.run({ channel_id: this.channelId });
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

    _resolveMyUserId() {
        const me = this._authSel.value;
        if (me === null) return '';
        const userId = me.user_id;
        if (typeof userId !== 'string') return '';
        return userId;
    }

    _channel() {
        return this._channels.items.find((c) => c.channel_id === this.channelId);
    }

    override render(): TemplateResult {
        const channel = this._channel();
        const channelType = channel && typeof channel.type === 'string' ? channel.type : '';
        const myUserId = this._resolveMyUserId();
        const failure = this._markReadFailure();
        const marking = this._markRead.busy && this._markReadChannelId() === this.channelId;
        return html`
            <sync-chat-header .channelId=${this.channelId}></sync-chat-header>
            ${marking ? html`<p class="read-status" role="status">${this.t('channel_page.read_pending')}</p>` : ''}
            ${failure !== null ? html`<p class="read-error" role="alert">${this.t('channel_page.read_failed', { error: failure })}</p>` : ''}
            <sync-pin-strip .channelId=${this.channelId}></sync-pin-strip>
            <sync-selection-bar .channelId=${this.channelId}></sync-selection-bar>
            <div class="body">
                <div class="body-main">
                    <sync-message-list
                        .channelId=${this.channelId}
                        my-user-id=${myUserId}
                        channel-type=${channelType}
                    ></sync-message-list>
                    <sync-message-composer .channelId=${this.channelId}></sync-message-composer>
                </div>
                <sync-thread-drawer .channelId=${this.channelId}></sync-thread-drawer>
            </div>
            <sync-message-context-menu .channelId=${this.channelId}></sync-message-context-menu>
        `;
    }
}

customElements.define('sync-channel-page', SyncChannelPage);
