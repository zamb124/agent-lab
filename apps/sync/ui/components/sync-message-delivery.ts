import {css, html, nothing} from 'lit';
import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import {PlatformElement} from '@platform/lib/platform-element/index.js';
import {isPlainRecord} from '@platform/lib/events/payload.js';
import {covers} from '../_helpers/read-position.js';
import type {ReadPosition} from '../events/sync.types.js';
import {retryMessage} from '../_helpers/message-actions.js';

export function messageReceipt(
    item: Record<string, unknown> | null, viewer: string, peer: ReadPosition | undefined,
    translate: (key: string) => string,
) {
    if (!viewer || !item || !isPlainRecord(item.sender) || item.sender.user_id !== viewer || item._error) return nothing;
    const read = item.status === 'read' || (!item.thread_id && typeof item.message_id === 'string'
        && typeof item.sent_at === 'string' && covers(peer, item.sent_at, item.message_id));
    const label = item._pending ? translate('message_bubble.send_pending')
        : read ? translate('message_bubble.receipt_read') : translate('message_bubble.receipt_sent');
    const icon = item._pending ? 'clock' : read ? 'check-double' : 'check';
    const id = typeof item.message_id === 'string' ? item.message_id : undefined;
    return html`<span role="img" aria-label=${label} title=${label} ?data-remote-change=${changeHighlight(id, icon)}>
        <platform-icon name=${icon} size="13"></platform-icon>
    </span>`;
}

export function isOutboxMessage(item: Record<string, unknown>): boolean {
    return item._pending === true || !!item._error;
}

/** Only the local outbox rows subscribe to network state. */
export function messageDelivery(item: Record<string, unknown>) {
    return isOutboxMessage(item)
        ? html`<sync-message-delivery .item=${item}></sync-message-delivery>`
        : nothing;
}

export class SyncMessageDelivery extends PlatformElement {
    static i18nNamespace = 'sync';
    static override properties = {item: {attribute: false}};
    declare item: Record<string, unknown>;

    private readonly _store = this.useSlice('sync/messages_store');
    private readonly _send = this.useOp('sync/messages_send');
    private readonly _waiting = this.select(({network}) => !network.online
        || network.ws.status === 'closed' || network.ws.status === 'connecting');

    static override styles = css`
        :host {
            display: block;
            margin-top: var(--space-1);
            max-width: 100%;
            font-size: var(--text-xs);
            line-height: 1.35;
            text-align: end;
            overflow-wrap: anywhere;
        }
        [role=status] { color: var(--text-secondary); }
        [role=alert] { color: var(--error); }
        button {
            display: block;
            margin-inline-start: auto;
            padding: var(--space-1) 0;
            min-height: 32px;
            border: none;
            background: transparent;
            color: inherit;
            font: inherit;
            font-weight: var(--font-semibold);
            text-decoration: underline;
            text-underline-offset: 3px;
            cursor: pointer;
        }
        button:focus-visible { outline: 2px solid currentColor; }
    `;

    private _retry(event: Event) {
        event.stopPropagation();
        void retryMessage(this._store, this._send, this.item);
    }

    override render() {
        const error = this.item._error;
        if (typeof error === 'string' && error) return html`
            <div role="alert">
                <span>${this.t('message_bubble.send_failed_reason', {error})}</span>
                <button type="button" class="delivery-retry" @click=${this._retry}>
                    ${this.t('message_bubble.send_failed_action_resend')}
                </button>
            </div>`;
        return html`<div role="status">${this._waiting.value
            ? this.t('message_bubble.waiting_for_connection')
            : this.t('message_bubble.send_pending')}</div>`;
    }
}

customElements.define('sync-message-delivery', SyncMessageDelivery);
