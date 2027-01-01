/**
 * sync-thread-drawer — боковая панель тредов канала.
 *
 * Слайдер справа от чата. Отображается когда `state.syncThreads.selectedThreadId !== null`.
 * Не блокирующая модалка — composer основного чата остаётся доступен.
 *
 * Действия:
 *   - закрыть: dispatch('sync/threads/drawer_closed')
 *   - открыть тред: dispatch('sync/threads/open_requested', { threadId })
 *
 * Внутри:
 *   - <sync-message-list> с props.threadId
 *   - <sync-message-composer> с props.threadId
 */

import { html, css } from 'lit';
import { iconOnlyShape } from '@platform/lib/styles/shared/button.styles.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { SupportDeskRead } from '@platform/lib/events/wire/sync.gen.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { isSupportAccessChange, isTerminalWorkItemState } from '@platform/lib/utils/work-item-state.js';
import '@platform/lib/components/platform-button.js';
import { messageLane } from '../_helpers/message-actions.js';
import '@platform/lib/components/platform-user-chip.js';
import { supportAudience } from './_helpers/sync-channel-display.js';
import { supportIdentity, supportSide, supportStatusKey } from '../_helpers/sync-id-resolvers.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord, isPlatformEventType } from '@platform/lib/events/payload.js';
import '@platform/lib/components/platform-icon.js';
import { SyncMessageList } from './sync-message-list.js';
import './sync-message-composer.js';

export class SyncThreadDrawer extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
    };
    declare channelId: string;
    private focused = '';

    static override styles: CSSResultGroup = css`
        :host {
            display: none;
            width: 360px;
            border-left: 1px solid var(--glass-border-medium);
            background: var(--glass-solid-medium);
            flex-direction: column;
            min-height: 0;
        }
        :host([open]) { display: flex; }
        @media (max-width: 767px) {
            :host([open]) {
                position: absolute;
                inset: 0;
                width: 100%;
                z-index: 5;
            }
        }
        .audience {
            font-size: var(--text-sm);
            color: var(--text-secondary);
            padding: var(--space-3);
            overflow-wrap: anywhere;
            background: var(--accent-subtle);
        }
        .audience[role="note"] { display: flex; align-items: flex-start; gap: var(--space-2); }
        .audience platform-icon { flex: none; color: var(--accent); }
        .audience strong { color: var(--text-primary); }
        .header {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-3);
            border-bottom: 1px solid var(--glass-border-medium);
            font-weight: 600;
        }
        .close {
            background: transparent;
            border: none;
            color: var(--text-primary);
            cursor: pointer;
            ${iconOnlyShape}
            display: grid;
            place-items: center;
            margin-inline-start: auto;
        }
        .assignment {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            flex-wrap: wrap;
            padding: var(--space-2) var(--space-3);
            border-top: 1px solid var(--glass-border-medium);
            font-size: var(--text-sm);
            color: var(--text-secondary);
        }
        .assignment platform-button { margin-inline-start: auto; }
        .body {
            flex: 1;
            min-height: 0;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }
    `;

    private readonly messages = this.useSlice('sync/messages_store');
    private readonly account = this.select(s => s.auth);
    private readonly channels = this.useResource('sync/channels');
    private history?: ControllerFor<'sync/thread_messages'>;
    private loaded = '';
    private desk?: ControllerFor<'sync/support_desk'>;
    private take?: ControllerFor<'worktracker/work_item_claim'>;
    private confirmOp?: ControllerFor<'sync/support_confirm'>;
    private confirmation = '';
    private failedConfirmation = '';
    private deskKey = '';
    private ready = '';
    private deskRevision = 0;
    private assignment: SupportDeskRead | undefined;
    private _threadsSel: SelectController<Record<string, unknown> | undefined>;

    constructor() {
        super();
        this.channelId = '';
        this.useEvent('worktracker/work_queue/access_changed', event => {
            if (!this.deskKey || !isPlatformEventType(event, 'worktracker/work_queue/access_changed')
                || !isSupportAccessChange(event.payload, this.account.value.user?.user_id)) return;
            this.assignment = undefined;
            this.requestUpdate();
            void this.refreshDesk();
        });
        this._threadsSel = this.select((s): Record<string, unknown> | undefined => {
            const threads = s.syncThreads;
            if (threads === undefined) {
                return undefined;
            }
            if (!isPlainRecord(threads)) {
                throw new Error('sync-thread-drawer: threads slice must be an object');
            }
            return threads;
        });
    }

    _selectedThreadId() {
        const slice = this._threadsSel.value;
        return typeof slice?.selectedThreadId === 'string' ? slice.selectedThreadId : '';
    }

    _onClose() {
        this.dispatch('sync/threads/drawer_closed', null);
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const id = this._selectedThreadId();
        this.toggleAttribute('open', Boolean(id));
        // Переподключение заменяет окно сообщений канала. Заново читаем открытую ветку.
        const feed = this.messages.value.byChannelId[this.channelId];
        const key = id ? JSON.stringify([this.channelId, id, feed?.loadedId]) : '';
        if (key !== this.loaded) {
            this.focused = '';
            this.confirmation = this.failedConfirmation = '';
            this.loaded = key;
            this.ready = '';
            if (id) void this.loadReplies();
        }
        const target = this._threadsSel.value?.selectedReplyId;
        if (typeof target === 'string' && target && this.focused !== target && key && this.ready === key
            && feed?.items.some(row => row.thread_id === id && row.message_id === target)) {
            const list = this.renderRoot.querySelector('sync-message-list');
            if (list instanceof SyncMessageList) {
                this.focused = target;
                void list.scrollToMessageId(target);
            }
        }
        const root = id && feed?.items.find(row => row.support_thread_id === id);
        const deskKey = root && !isTerminalWorkItemState(root.support_state)
            && supportSide(supportIdentity(this.channels.items.find(c => c.channel_id === this.channelId)),
                this.account.value.activeCompanyId, this.account.value.user?.user_id,
                isPlainRecord(root.sender) ? root.sender.user_id : undefined) === 'operator'
            ? JSON.stringify([key, root.support_updated_at, this.account.value.user?.user_id]) : '';
        if (this.deskKey !== deskKey) {
            this.deskKey = deskKey;
            this.deskRevision++;
            this.assignment = undefined;
            if (deskKey) void this.refreshDesk();
        }
    }

    private async refreshDesk() {
        const id = this._selectedThreadId();
        if (!this.deskKey || !id) return;
        this.desk ??= this.useOp('sync/support_desk');
        const revision = ++this.deskRevision;
        const result = await this.desk.run({thread_id: id});
        if (revision !== this.deskRevision || !this.isConnected || id !== this._selectedThreadId()) return;
        this.assignment = result?.thread_id === id ? result : undefined;
        this.requestUpdate();
    }

    private async claim(id: string) {
        this.take ??= this.useOp('worktracker/work_item_claim');
        if (this.take.busy) return;
        await this.take.run({work_item_id: id});
        await this.refreshDesk();
    }

    private async confirmSolution(thread: string, last: string, version: string) {
        this.confirmOp ??= this.useOp('sync/support_confirm');
        if (this.confirmOp.busy || this.confirmation !== version) return;
        const result = await this.confirmOp.run({thread_id:thread, after_message_id:last});
        if (this.confirmation !== version || this._selectedThreadId() !== thread) return;
        this.confirmation = '';
        if (!result || result.support_thread_id !== thread) this.failedConfirmation = version;
        this.requestUpdate();
    }

    private solutionControl(thread: string, last: string, statusKey: string) {
        const version = JSON.stringify([thread, last]);
        const busy = this.confirmOp?.busy;
        return html`<div class="assignment">
            ${this.failedConfirmation === version ? html`<span role="alert">${this.t('support.confirm_retry')}</span>
                <platform-button variant="ghost" @click=${() => {
                    this.failedConfirmation = this.ready = '';
                    void this.loadReplies();
                }}>${this.t('support.refresh')}</platform-button>`
            : this.confirmation === version ? html`
                <span>${this.t('support.confirm_prompt')}</span>
                <platform-button variant="ghost" ?disabled=${busy}
                    @click=${() => { this.confirmation = ''; this.requestUpdate(); }}>${this.t('chat_view.cancel')}</platform-button>
                <platform-button class="confirm-done" ?loading=${busy} ?disabled=${busy}
                    @click=${() => this.confirmSolution(thread, last, version)}>${this.t('support.confirm_done')}</platform-button>`
            : html`<span role="status">${this.t(statusKey)}</span>
                <platform-button variant="ghost" icon="check" class="confirm-answer" ?disabled=${busy}
                    aria-label=${this.t('support.confirm_answer')}
                    @click=${() => { this.confirmation = version; this.requestUpdate(); }}></platform-button>`}
        </div>`;
    }

    private operatorBar() {
        const item = this.assignment;
        const owner = item?.claimed_by_user_id;
        const id = item?.work_item_id;
        const mine = owner && owner === this.account.value.user?.user_id;
        return html`<div class="assignment" role="status">
            ${this.desk?.error || item?.confirming ? html`
                ${this.t(item?.confirming ? 'support.desk_busy' : 'support.queue_failed')}
                <platform-button variant="ghost" @click=${this.refreshDesk}>${this.t('support.refresh')}</platform-button>`
            : !item ? this.t('support.desk_loading') : !id ? html`
                <span>${this.t(item.contact_user_id ? 'support.desk_read' : 'support.desk_no_contact')}</span>
                ${item.contact_user_id ? html`<platform-user-chip user-id=${item.contact_user_id} size="sm"></platform-user-chip>` : null}
                <platform-button variant="ghost" class="check-access" ?loading=${this.desk?.busy}
                    @click=${this.refreshDesk}>${this.t('support.check_access')}</platform-button>`
            : !owner ? html`<platform-button class="claim" ?disabled=${this.take?.busy}
                @click=${() => this.claim(id)}>${this.t('support.claim')}</platform-button>`
            : html`<span>${this.t(mine ? 'support.desk_mine' : 'support.desk_peer')}</span>
                ${mine ? null : html`<platform-user-chip user-id=${owner} size="sm" .interactive=${false}></platform-user-chip>`}
                <platform-button variant="ghost" class="notes" @click=${() => this.openLinkedObject({kind:'work_item',id})}>
                    ${this.t('support.notes_hint')}</platform-button>`}
        </div>`;
    }

    private async loadReplies(): Promise<void> {
        this.history ??= this.useOp('sync/thread_messages');
        const thread = this._selectedThreadId();
        const channel = this.channelId;
        const version = this.loaded;
        let offset = 0;
        while (thread && version === this.loaded && channel === this.channelId && thread === this._selectedThreadId() && this.isConnected) {
            const result = await this.history.run({channel_id: channel, thread_id: thread, limit: 200, offset});
            if (!result || version !== this.loaded) return;
            if (!result.items.length || offset + result.items.length >= result.total) {
                this.ready = version;
                this.requestUpdate();
                break;
            }
            offset += result.items.length;
        }
    }

    override render(): TemplateResult {
        const threadId = this._selectedThreadId();
        if (!threadId) return html``;
        const channel = this.channels.items.find(c => c.channel_id === this.channelId);
        const support = supportIdentity(channel);
        const root = this.messages.value.byChannelId[this.channelId]?.items.find(row => row.support_thread_id === threadId);
        const closed = support && root && isTerminalWorkItemState(root.support_state);
        const side = supportSide(support, this.account.value.activeCompanyId, this.account.value.user?.user_id,
            isPlainRecord(root?.sender) ? root.sender.user_id : undefined);
        const customer = side === 'customer';
        const operator = !!root && side === 'operator';
        const mine = this.assignment?.thread_id === threadId && !!this.assignment?.claimed_by_user_id
            && this.assignment.claimed_by_user_id === this.account.value.user?.user_id && !this.assignment.confirming;
        const canCompose = channel && (channel.type !== 'support' || (root && (customer || (operator && mine))));
        const history = this.messages.value.byChannelId[this.channelId];
        const author = customer && root && isPlainRecord(root.sender)
            && root.sender.user_id === this.account.value.user?.user_id;
        const last = (author || (operator && mine)) && this.ready && this.ready === this.loaded && !this.history?.error
            ? messageLane(history, threadId).filter(row => !row._pending && !row._error).at(-1) : undefined;
        return html`
            <div class="header">
                <span>${this.t(root ? 'support.replies' : 'thread_drawer.title')}</span>
                ${operator && this.account.value.activeCompanyId === 'system' && (closed || this.assignment?.work_item_id) ? html`
                    <platform-button variant="ghost" class="back-to-inbox" @click=${() => this.navigate('support_inbox')}>
                        ${this.t('support.open_inbox')}</platform-button>` : null}
                <button type="button" class="close" aria-label=${this.t('thread_drawer.close')} @click=${this._onClose} title=${this.t('thread_drawer.close')}>
                    <platform-icon name="x" size="16"></platform-icon>
                </button>
            </div>
            ${support ? html`<div class="audience" role="note">
                ${supportAudience(support, this.account.value.user?.user_id ?? '', key => this.t(key))}
            </div>` : null}
            ${this.history?.error ? html`<button type="button" @click=${this.loadReplies}>${this.t('support.retry')}</button>` : null}
            <div class="body">
                <sync-message-list .channelId=${this.channelId} .threadId=${threadId}
                    .threadLoaded=${!!this.ready && this.ready === this.loaded && !this.history?.error}
                    .myUserId=${this.account.value.user?.user_id ?? ''} .channelType=${channel?.type ?? ''}></sync-message-list>
                ${side && typeof side === 'object' ? html`
                    <platform-button @click=${() => this.switchCompany(side.id)}>
                        ${this.t('support.switch_for_reply', {company: side.name})}
                    </platform-button>` : null}
                ${operator && !closed ? this.operatorBar() : null}
                ${author && last && !closed ? this.solutionControl(threadId, last.message_id, supportStatusKey(root.support_state)) : null}
                ${closed ? html`<div class="audience">
                    <p>${this.t('support.closed')}</p>
                    ${customer ? html`<platform-button class="continue" @click=${() => {
                        this.messages.setReplyMode({messageId: root.message_id});
                        this._onClose();
                    }}>${this.t('support.continue')}</platform-button>` : null}
                </div>` : !canCompose ? null : html`
                    <sync-message-composer .channelId=${this.channelId} .threadId=${threadId}
                        .operatorAfter=${operator ? last?.message_id : undefined}></sync-message-composer>`}
            </div>
        `;
    }
}

customElements.define('sync-thread-drawer', SyncThreadDrawer);
