/** Sharing a conversation grants access. Embedding only copies the published page URL. */
import { LitElement, css, html, nothing, type PropertyValues } from 'lit';
import { copyTextToClipboard } from '../../utils/clipboard.js';
import { buttonStyles } from '../../styles/shared/button.styles.js';
import { SHARE_HOURS } from '../runtime/flow-ui-client.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIText } from '../utils/text.js';
import type { PlatformFlowUI } from './platform-flow-ui.js';
import { dismissOnOutsidePress, presentText } from './platform-flow-ui-helpers.js';
import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';

const IDLE_SHARE = { loading: false, url: '', grantId: '', permission: 'viewer', error: '' };

export class FlowUIShareMenu extends LitElement {
    declare host: Pick<PlatformFlowUI, 'platformUiOrigin' | 'createShare' | 'revokeShare'> | null;
    declare locale: string;
    declare canShare: boolean;
    declare contextId?: string;
    declare embedPageUrl: string;
    declare _share: typeof IDLE_SHARE;
    declare private _copyResult: { url: string; ok: boolean } | null;

    static override properties = {
        host: { attribute: false }, locale: { type: String }, contextId: { attribute: false },
        canShare: { type: Boolean, attribute: 'can-share' },
        embedPageUrl: { type: String, attribute: 'embed-page-url' },
        _share: { state: true }, _copyResult: { state: true },
    };

    static override styles = [chromeIconButtonStyles, buttonStyles, css`
        :host { display: contents; font-family: var(--font-sans); }
        details { position: relative; }
        summary { list-style: none; }
        summary::-webkit-details-marker { display: none; }
        .card {
            position: absolute; inset: calc(100% + 9px) 0 auto auto; z-index: 10;
            width: min(348px, calc(100vw - 28px)); box-sizing: border-box; overflow-wrap: anywhere;
            display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); padding: var(--space-4);
            max-height: calc(100dvh - 112px); overflow: auto; overscroll-behavior: contain;
            border: 1px solid var(--glass-border-medium); border-radius: var(--radius-lg);
            background: var(--glass-solid-strong); box-shadow: var(--glass-shadow-strong);
            font-size: var(--text-sm); color: var(--flow-ui-text);
        }
        .title { font-weight: 650; letter-spacing: -.01em; }
        .copy, .error { font-size: var(--text-xs); line-height: 1.5; color: var(--flow-ui-muted, var(--text-secondary)); }
        .options { display: flex; padding: 3px; border-radius: var(--radius-full); background: var(--glass-tint-medium); }
        .options button { flex: 1; min-width: 0; border-radius: inherit; padding-inline: var(--space-1); white-space: normal; font-size: var(--text-xs); }
        .options button[aria-pressed=true] {
            color: var(--flow-ui-text); background: var(--glass-solid-strong); box-shadow: var(--platform-btn-edge);
            font-weight: var(--font-semibold); outline: 1px solid var(--flow-ui-border-strong); outline-offset: -1px;
        }
        .btn:disabled { cursor: wait; }
        .result { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-2); }
        input {
            min-width: 0; height: var(--control-height); padding: 0 var(--space-3); text-overflow: ellipsis;
            border: 1px solid var(--border-default); border-radius: var(--control-radius);
            background: var(--flow-ui-input, var(--glass-solid-subtle)); color: inherit; font: inherit;
        }
        .error { color: var(--error); }
        @media (max-width: 520px) {
            .card {
                position: fixed; inset: auto 0; border-radius: var(--radius-2xl); margin: var(--space-2) auto 0;
                max-height: calc(100dvh - 156px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
            }
        }
        @media (max-height: 480px) and (max-width: 720px) {
            .card { position: fixed; inset: auto 0 max(8px, env(safe-area-inset-bottom)); margin-inline: auto;
                max-height: 80dvh; gap: var(--space-2); padding-block: var(--space-3); }
        }
        .card :is(.btn, input) { min-height: var(--control-min-tap-target); }
    `];

    constructor() {
        super();
        this.host = null;
        this.locale = 'en';
        this.canShare = false;
        this.embedPageUrl = '';
        this._share = IDLE_SHARE;
        this._copyResult = null;
        dismissOnOutsidePress(this, () => !!this._opened(), () => this._close());
    }

    private _opened() { return this.renderRoot?.querySelector<HTMLDetailsElement>('details[open]'); }

    private _close(event?: KeyboardEvent) {
        const panel = this._opened();
        if (!panel || (event && (event.key !== 'Escape' || event.isComposing))) return;
        panel.open = false;
        event?.preventDefault();
        if (event) panel.querySelector('summary')?.focus();
    }

    protected override willUpdate(changed: PropertyValues) {
        if (changed.has('host') || changed.has('contextId') || changed.has('canShare')) {
            this._close();
            this._share = IDLE_SHARE;
            this._copyResult = null;
        }
    }

    private async _changeShare(revoke: boolean) {
        const { host, _share: share } = this;
        if (!host || !this.canShare || share.loading || revoke !== !!share.grantId) return;
        const pending = { ...share, loading: true, error: '' };
        const panel = this._opened();
        const trigger = panel?.querySelector('summary');
        trigger?.focus({ preventScroll: true });
        this._share = pending;
        this._copyResult = null;
        try {
            const result = revoke ? await host.revokeShare(share.grantId)
                : await host.createShare({ permission: share.permission, redactedPaths: [] });
            if (this._share !== pending || !this.isConnected) return;
            const grantId = presentText(result?.grant?.grant_id);
            if (!revoke && !(result?.share_url && grantId)) throw new Error('flow-ui: incomplete share');
            this._share = revoke ? IDLE_SHARE : { ...share, url: result.share_url, grantId, error: '' };
            this.dispatchEvent(new CustomEvent(revoke ? 'flow-ui-share-revoked' : 'flow-ui-share-created', {
                bubbles: true, composed: true, detail: revoke ? { grant_id: share.grantId } : result,
            }));
        } catch (error) {
            if (this._share !== pending || !this.isConnected) return;
            this._share = { ...share, error: flowUIText(this.locale, revoke ? 'share_revoke_failed' : 'share_create_failed') };
            this.dispatchEvent(new CustomEvent('flow-ui-error', { bubbles: true, composed: true, detail: { error, operation: 'share' } }));
        }
        await this.updateComplete;
        if (panel?.open && this.shadowRoot?.activeElement === trigger) panel.querySelector<HTMLElement>('.primary')?.focus({ preventScroll: true });
    }

    private async _copy(url: string, event: Event) {
        const button = event.currentTarget;
        if (!(button instanceof HTMLButtonElement)) return;
        const ok = await copyTextToClipboard(url).then(() => true, () => false);
        if (!this._opened()?.contains(button)) return;
        this._copyResult = { url, ok };
        if (!ok) button.parentElement?.querySelector('input')?.select();
    }

    private _link(url: string, embed: boolean) {
        const copy = this._copyResult?.url === url ? this._copyResult : null;
        return html`<div class="result ${embed ? 'embed' : 'share'}-result">
            <input readonly .value=${url} aria-label=${flowUIText(this.locale, embed ? 'embed_page_url' : 'share_link')}>
            <button type="button" class="btn share-btn primary" @click=${(e: Event) => this._copy(url, e)}
                aria-live="polite">${flowUIText(this.locale, copy?.ok ? 'share_copied' : 'share_copy')}</button>
            ${copy && !copy.ok ? html`<span class="error" role="alert">${flowUIText(this.locale, 'share_copy_failed')}</span>` : nothing}
        </div>`;
    }

    private _access() {
        const { url, permission, error, loading } = this._share;
        const text = (key: string) => flowUIText(this.locale, key);
        return html`
            ${url ? this._link(url, false) : html`<div class="options">
                ${['viewer', 'editor'].map(mode => html`<button type="button" class="btn share-btn ghost" ?disabled=${loading}
                    aria-pressed=${String(permission === mode)} @click=${() => { this._share = { ...IDLE_SHARE, permission: mode }; }}>
                    ${text(mode === 'viewer' ? 'share_view_only' : 'share_can_interact')}
                </button>`)}
            </div>`}
            <button type="button" class="btn share-btn ${url ? 'ghost' : 'primary'}" ?disabled=${loading}
                @click=${() => this._changeShare(!!url)} aria-live="polite">
                ${text(url ? 'share_revoke' : loading ? 'share_creating' : 'share_create')}
            </button>
            ${error ? html`<div class="error" role="alert">${error}</div>` : nothing}`;
    }

    private _menu(kind: 'embed' | 'share') {
        const embed = kind === 'embed';
        const description = embed ? 'embed_page_description' : this._share.permission === 'viewer' ? 'share_description' : 'share_editor';
        return html`<details name="distribution" class=${kind} @keydown=${this._close} @toggle=${() => {
            if (!this._opened()) this._copyResult = null;
            this.requestUpdate();
        }}>
            <summary class="chrome-icon-btn" aria-label=${flowUIText(this.locale, kind + '_aria')} title=${flowUIText(this.locale, kind)}>
                ${flowUIGlyph(embed ? 'globe' : 'share', 18, this.host?.platformUiOrigin)}
            </summary>
            <div class="card ${kind}-card">
                <div class="title">${flowUIText(this.locale, kind + '_title')}</div>
                <div class="copy" aria-live="polite">${flowUIText(this.locale, description, { hours: String(SHARE_HOURS) })}</div>
                ${embed ? this._link(this.embedPageUrl, true) : this._access()}
            </div>
        </details>`;
    }

    override render() {
        if (!this.host) return nothing;
        return html`${this.embedPageUrl ? this._menu('embed') : nothing}${this.canShare ? this._menu('share') : nothing}`;
    }
}

if (!customElements.get('flow-ui-share-menu')) customElements.define('flow-ui-share-menu', FlowUIShareMenu);
