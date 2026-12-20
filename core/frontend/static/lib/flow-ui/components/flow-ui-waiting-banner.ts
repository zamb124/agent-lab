/** Ожидание исполнителя в диалоге. Отсчёт перерисовывает только своё значение. */
import { readInstantMilliseconds } from '../../utils/instant.js';
import { LitElement, html, nothing } from 'lit';
import type { ClientToolsInterruptWire } from '../runtime/client-tools-interrupt.js';
import type { FlowUIStore } from '../runtime/flow-ui-store.js';
import type { OperatorHandoff } from '../runtime/operator-handoff-from-task.js';
import { hasPlatformBus } from '../../events/bus-singleton.js';
import { flowUIText } from '../utils/text.js';

class FlowUIDeadline extends LitElement {
    static override properties = { deadline: { attribute: false }, locale: { type: String } };
    declare deadline: string;
    declare locale: string;
    private _timer: ReturnType<typeof setTimeout> | undefined;

    override connectedCallback() {
        super.connectedCallback();
        this.requestUpdate();
    }

    override disconnectedCallback() {
        clearTimeout(this._timer);
        super.disconnectedCallback();
    }

    private get remaining(): number {
        const at = readInstantMilliseconds(this.deadline);
        return at === null ? 0 : at - Date.now();
    }

    protected override updated() {
        clearTimeout(this._timer);
        const remaining = this.remaining;
        if (this.isConnected && remaining > 0) {
            this._timer = setTimeout(() => this.requestUpdate(), Math.min(1000, remaining));
        }
    }

    override render() {
        const seconds = Math.ceil(this.remaining / 1000);
        if (seconds <= 0) return nothing;
        const time = seconds >= 60
            ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
            : `${seconds} ${this.locale === 'en' ? 's' : 'с'}`;
        return ` — ${flowUIText(this.locale, 'client_tools_deadline_suffix')} ${time}`;
    }
}

if (!customElements.get('flow-ui-deadline')) customElements.define('flow-ui-deadline', FlowUIDeadline);

export function renderWaitingBanner(locale: string, clientTools: ClientToolsInterruptWire | null, handoff: OperatorHandoff | null, store: FlowUIStore) {
    if (store.cancellationFailed) {
        return html`<div class="input-required-banner" role="alert">${flowUIText(locale, 'task_cancel_failed')}</div>`;
    }
    if (store.cancelling) {
        return html`<div class="input-required-banner" role="status">${flowUIText(locale, 'task_cancelling')}</div>`;
    }
    if (clientTools) {
        const toolNames = [...new Set(clientTools.calls.map((call) => call.name.replace(/^local_/, '')))].join(', ');
        let text = flowUIText(locale, 'client_tools_waiting');
        if (clientTools.phase === 'awaiting_device') {
            text = flowUIText(locale, 'client_tools_awaiting');
        } else if (clientTools.phase === 'recovering') {
            text = flowUIText(locale, 'client_tools_recovering');
        } else if (clientTools.phase === 'closing') {
            text = flowUIText(locale, 'client_tools_closing');
        }
        const countdown = clientTools.phase === 'awaiting_device' && clientTools.deadlineAt !== null
            ? html`<flow-ui-deadline .deadline=${clientTools.deadlineAt} .locale=${locale} aria-hidden="true"></flow-ui-deadline>`
            : nothing;
        const deviceSuffix = clientTools.device !== null ? ` (${clientTools.device})` : '';
        return html`<div class="input-required-banner client-tools-waiting" role="status">
            <svg class="client-tools-waiting-icon" viewBox="0 -960 960 960" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M120-200q-33 0-56.5-23.5T40-280v-440q0-33 23.5-56.5T120-800h720q33 0 56.5 23.5T920-720v440q0 33-23.5 56.5T840-200H600l40 80h40q17 0 28.5 11.5T720-80q0 17-11.5 28.5T680-40H280q-17 0-28.5-11.5T240-80q0-17 11.5-28.5T280-120h40l40-80H120Zm0-80h720v-440H120v440Zm0 0v-440 440Z"/></svg>
            <span>${text} — ${toolNames}${deviceSuffix}${countdown}</span>
        </div>`;
    }
    if (!handoff) return store.deliveryUnconfirmed
        ? html`<div class="input-required-banner" role="alert">${flowUIText(locale, 'delivery_unconfirmed')}</div>` : nothing;
    return html`<div class="input-required-banner" role="status">
        ${handoff.workItemId && hasPlatformBus() ? html`<platform-work-item-badge work-item-id=${handoff.workItemId} size="sm">
            <span slot="label">${flowUIText(locale, 'hitl_operator_task')}</span>
        </platform-work-item-badge>` : nothing}
        <span>${flowUIText(locale, handoff.mode === 'takeover' ? 'hitl_banner_takeover' : 'hitl_banner_single_reply')}</span>
    </div>`;
}
