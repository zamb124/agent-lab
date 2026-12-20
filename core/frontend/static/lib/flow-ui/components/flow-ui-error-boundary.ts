import { LitElement, css, html } from 'lit';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';

export class FlowUIErrorBoundary extends LitElement {
    declare error: Error | string | null;
    declare locale: string;

    static override properties = { error: { attribute: false }, locale: { type: String } };
    static override styles = css`
        :host { display: block; padding: var(--space-5); }
        .error {
            padding: var(--space-4);
            border: 1px solid var(--error-border);
            border-radius: var(--radius-lg);
            background: var(--error-bg);
            color: var(--text-primary);
            overflow-wrap: anywhere;
        }
        strong { display: block; margin-bottom: var(--space-1); color: var(--error); }
    `;
    constructor() { super(); this.error = null; this.locale = 'auto'; }
    override render() {
        const locale = resolveFlowUILocale(this.locale);
        const error = this.error;
        const message = error instanceof Error && 'status' in error && error.status === 403
            ? flowUIText(locale, 'interface_access_denied')
            : error instanceof Error ? error.message : error || flowUIText(locale, 'unknown_error');
        return html`<div class="error" role="alert">
            <strong>${flowUIText(locale, 'interface_unavailable')}</strong>${message}
        </div>`;
    }
}
if (!customElements.get('flow-ui-error-boundary')) customElements.define('flow-ui-error-boundary', FlowUIErrorBoundary);
