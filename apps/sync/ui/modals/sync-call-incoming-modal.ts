/**
 * sync-call-incoming-modal — баннер входящего звонка (фикс. позиция в углу).
 *
 * Не диалог поверх scrim'а: появляется как уведомление в верхнем правом углу
 * экрана. Управляется stack'ом модалок (kind = 'sync.call_incoming'), но
 * визуально — overlay-баннер, поэтому базовый класс PlatformElement, а не
 * PlatformModal.
 *
 * Контракт со стеком: stack ставит `_modalId`, `_modalKind`, props и
 * `open = true`; close() диспатчит UI_MODAL_CLOSE с `_modalId`, reducer
 * убирает запись и stack снимает элемент из DOM.
 */

import { isPlainRecord } from '@platform/lib/events/payload.js';
import { SYNC_CALL_ENDED, SYNC_OVERLAY_OPENED } from '../events/types.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { notificationMotionStyles } from '@platform/lib/styles/shared/motion.styles.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';

export class SyncCallIncomingModal extends PlatformElement {
    static modalKind = 'sync.call_incoming';
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        open: { type: Boolean, reflect: true },
        closing: { type: Boolean, reflect: true },
        callId: { type: String },
        channelId: { type: String },
        callerUserId: { type: String },
        callerDisplayName: { type: String },
        channelDisplayName: { type: String },
    };
    declare open: boolean;
    declare closing: boolean;
    declare callId: string;
    declare channelId: string;
    declare callerUserId: string;
    declare callerDisplayName: string;
    declare channelDisplayName: string;

    static override styles: CSSResultGroup = [PlatformElement.styles, notificationMotionStyles, css`
        :host {
            position: fixed;
            top: max(var(--space-3), var(--platform-safe-top));
            right: max(var(--space-3), var(--platform-safe-right));
            z-index: var(--z-max);
            width: min(22rem, calc(100% - 2 * var(--space-3) - var(--platform-safe-left) - var(--platform-safe-right)));
            display: none;
        }
        :host([open]), :host([closing]) { display: block; }
        .card {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            background: var(--glass-solid-medium);
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-xl);
            padding: var(--space-3);
            overflow-wrap: anywhere;
            box-shadow: var(--glass-shadow-medium);
        }
        .head { flex: 1; min-width: 0; }
        .meta, .caller { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .meta { color: var(--text-secondary); font-size: var(--text-xs); }
        .caller { font-weight: var(--font-semibold); }
        .actions { display: flex; gap: var(--space-2); }
    `];
    private _accept: OpController;
    private _decline: OpController;
    private _modalId: string;
    private _modalKind: string;
    private _ringtone: HTMLAudioElement | null = null;

    constructor() {
        super();
        this.callId = '';
        this.channelId = '';
        this.callerUserId = '';
        this.callerDisplayName = '';
        this.channelDisplayName = '';
        this._modalId = '';
        this._modalKind = '';
        this._accept = this.useOp('sync/calls_accept');
        this._decline = this.useOp('sync/calls_decline');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        for (const type of [SYNC_CALL_ENDED, SYNC_OVERLAY_OPENED]) {
            this.useEvent(type, ({payload}) => {
                if (isPlainRecord(payload) && payload.call_id === this.callId) this.close();
            });
        }
        this._ringtone = new Audio('/static/core/assets/sounds/call-ringtone.mp3');
        this._ringtone.loop = true;
        this._ringtone.play().catch(() => { /* requires user gesture, swallow */ });
    }

    override disconnectedCallback(): void {
        if (this._ringtone) {
            this._ringtone.pause();
            this._ringtone = null;
        }
        super.disconnectedCallback();
    }

    close() {
        if (typeof this._modalId !== 'string' || this._modalId.length === 0) {
            throw new Error('SyncCallIncomingModal.close: _modalId is required');
        }
        this.closeModal({ id: this._modalId });
    }

    async _onAccept() {
        if (!this.callId) return;
        await this._accept.run({ call_id: this.callId });
    }

    async _onDecline() {
        if (!this.callId) return;
        await this._decline.run({ call_id: this.callId });
        if (this._decline.error || !this.isConnected) return;
        this.close();
    }

    _resolveCallerName() {
        if (typeof this.callerDisplayName === 'string' && this.callerDisplayName !== '') return this.callerDisplayName;
        return this.t('call_incoming.unknown_caller');
    }

    override render(): TemplateResult {
        const callerName = this._resolveCallerName();
        const channelLabel = typeof this.channelDisplayName === 'string' ? this.channelDisplayName : '';
        return html`
            <div class="card">
                <div class="head" role="status">
                    <div class="meta">${this.t('call_incoming.subtitle')}</div>
                    ${this.callerUserId && !this.callerDisplayName ? html`
                        <platform-user-chip user-id=${this.callerUserId} size="md" .interactive=${false}></platform-user-chip>
                    ` : html`<div class="caller" title=${callerName}>${callerName}</div>`}
                    <div class="meta" title=${channelLabel}>${channelLabel}</div>
                </div>
                <div class="actions">
                    <platform-button danger density="touch" icon-only icon="phone-ended" title=${this.t('call_incoming.action_decline')}
                        ?disabled=${this._accept.busy || this._decline.busy} @click=${this._onDecline}></platform-button>
                    <platform-button density="touch" icon-only icon="videocam"
                        title=${this.t('call_incoming.action_accept')}
                        ?disabled=${this._accept.busy || this._decline.busy} @click=${this._onAccept}></platform-button>
                </div>
            </div>
        `;
    }
}

customElements.define('sync-call-incoming-modal', SyncCallIncomingModal);
registerModalKind(SyncCallIncomingModal.modalKind, 'sync-call-incoming-modal');
