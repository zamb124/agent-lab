/**
 * sync-selection-bar — отображается при chat_ui.selectionMode === true.
 *
 * Источник: useSlice('sync/chat_ui') (selectionMode + selectedMessageIds).
 * Действия: forward (открывает sync.forward), delete (массово
 * useOp('sync/messages_delete').run; отказ пишет chat_ui.deleteErrors), cancel (clearSelection).
 */

import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

export class SyncSelectionBar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
    };
    declare channelId: string;

    static override styles: CSSResultGroup = css`
        :host { display: none; }
        :host([data-active]) {
            display: block;
            background: var(--glass-solid-medium);
            border-bottom: 1px solid var(--glass-border-medium);
        }
        .row {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-2) var(--space-3);
        }
        .count {
            flex: 1 1 120px;
            min-width: 0;
            font-size: var(--text-sm);
            font-weight: 500;
        }
        .btn {
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            padding: var(--space-1) var(--space-2);
            background: transparent;
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-sm);
            color: var(--text-primary);
            cursor: pointer;
            font-size: var(--text-sm);
        }
        .btn:hover { background: var(--glass-tint-medium); }
        .btn.danger { color: var(--error); border-color: var(--error); }
    `;
    private _chatUi: ControllerFor<'sync/chat_ui'>;
    private _delete: OpController;

    constructor() {
        super();
        this.channelId = '';
        this._chatUi = this.useSlice('sync/chat_ui');
        this._delete = this.useOp('sync/messages_delete');
    }

    _onCancel() {
        this._chatUi.clearSelection(null);
    }

    _onForward() {
        const ids = this._chatUi.value?.selectedMessageIds;
        if (!Array.isArray(ids) || ids.length === 0) return;
        const payload =
            ids.length === 1
                ? { message: { channel_id: this.channelId, message_id: ids[0] } }
                : { message: { channel_id: this.channelId, batch_message_ids: ids } };
        this.openModal('sync.forward', payload);
    }

    private async _onDelete() {
        const ids = this._chatUi.value?.selectedMessageIds;
        if (!Array.isArray(ids) || ids.length === 0) return;
        const messageIds = ids.filter((id): id is string => typeof id === 'string' && id !== '');
        if (messageIds.length === 0) return;
        this._chatUi.startDeletion({ messageIds });
        this._chatUi.clearSelection(null);
        for (const messageId of messageIds) {
            const removed = await this._delete.run({ channel_id: this.channelId, message_id: messageId });
            if (removed !== null) continue;
            const error = this._delete.error;
            if (error === null || error === '') {
                throw new Error('sync selection: delete failure message required');
            }
            this._chatUi.failDeletion({ messageId, message: error });
        }
    }

    override render(): TemplateResult {
        const slice = this._chatUi.value;
        if (!slice || slice.selectionMode !== true) return html``;
        const count = Array.isArray(slice.selectedMessageIds) ? slice.selectedMessageIds.length : 0;
        return html`
            <div class="row">
                <div class="count">${this.t('chat_view.selected_count', { count })}</div>
                <button class="btn" @click=${this._onForward} ?disabled=${count === 0}>
                    <platform-icon name="forward" size="14"></platform-icon>
                    ${this.t('chat_view.forward')}
                </button>
                <button class="btn danger" @click=${this._onDelete} ?disabled=${count === 0}>
                    <platform-icon name="trash" size="14"></platform-icon>
                    ${this.t('chat_view.delete')}
                </button>
                <button class="btn" @click=${this._onCancel}>${this.t('chat_view.cancel')}</button>
            </div>
        `;
    }

    override updated(): void {
        const slice = this._chatUi.value;
        this.toggleAttribute('data-active', !!(slice && slice.selectionMode === true));
    }
}

customElements.define('sync-selection-bar', SyncSelectionBar);
