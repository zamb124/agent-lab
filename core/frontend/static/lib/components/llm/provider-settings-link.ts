import { css, html, nothing, type ReactiveControllerHost } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { flowUIGlyph } from '../../flow-ui/utils/glyph.js';
import { flowUIText } from '../../flow-ui/utils/text.js';
import { isBuiltinProvider, providerSettingsPath } from './model-choice.js';

/** The editor owns the return trip, even when closing a menu removes the link. */
export function watchProviderSettings(host: HTMLElement & ReactiveControllerHost, refresh: () => void) {
    let pending: AbortController | undefined;
    const clear = () => {
        pending?.abort();
        pending = undefined;
    };
    const resume = () => {
        if (document.hidden) return;
        clear();
        refresh();
    };
    host.addController({ hostDisconnected: clear });
    return () => {
        clear();
        pending = new AbortController();
        const { signal } = pending;
        window.addEventListener('focus', resume, { signal });
        document.addEventListener('visibilitychange', resume, { signal });
        // Opening in a background tab or another window may leave this document active.
        host.addEventListener('pointerdown', resume, { signal });
        host.addEventListener('keydown', resume, { signal });
    };
}

export class ProviderSettingsLink extends PlatformElement {
    static override properties = {
        capability: {}, provider: {}, connectionLabel: {}, locale: {}, platformUiOrigin: { attribute: false },
    };

    declare capability: string;
    declare provider: string;
    declare connectionLabel: string | undefined;
    declare locale: string;
    declare platformUiOrigin: string | undefined;

    static override styles = css`
        :host { display: block; min-width: 0; }
        a {
            display: inline-flex; align-items: center; gap: 7px; padding: 4px;
            min-height: 32px; box-sizing: border-box; border-radius: var(--radius-sm);
            color: var(--flow-ui-accent, var(--accent)); font-size: var(--flow-ui-font-size-sm, 13px);
            font-weight: 550; text-decoration: none;
        }
        a.compact {
            width: 44px; min-height: 44px; justify-content: center;
            background: var(--flow-ui-accent-muted); border-radius: var(--flow-ui-radius-full, var(--radius-full));
        }
        @media (pointer: coarse), (max-width: 600px) { a { min-height: 44px; } }
        a:hover { text-decoration: underline; text-underline-offset: 3px; }
        a:focus-visible { outline: 2px solid currentColor; outline-offset: -2px; }
        .fu-glyph { filter: var(--flow-ui-glyph-filter); }
    `;

    override render() {
        const origin = this.platformUiOrigin?.trim();
        const base = origin ? URL.parse(origin) : null;
        if (origin && (!base || !['https:', 'http:'].includes(base.protocol))) return nothing;
        const href = (base?.origin ?? '') + providerSettingsPath(this.capability, this.provider);
        const action = flowUIText(this.locale, this.provider?.startsWith('custom:') || isBuiltinProvider(this.provider) ? 'model_manage_connection' : 'model_manage_providers');
        const label = this.connectionLabel ? action + ' · ' + this.connectionLabel : nothing;
        return html`<a href=${href} target="_blank" rel="noopener noreferrer"
            class=${this.connectionLabel ? 'compact' : nothing} aria-label=${label} title=${label}
            @click=${() => this.dispatchEvent(new CustomEvent('provider-settings-open'))}>
            ${flowUIGlyph('settings', 15, base?.origin)}
            ${this.connectionLabel ? nothing : html`${action}<span aria-hidden="true">↗</span>`}
        </a>`;
    }
}

if (!customElements.get('provider-settings-link')) customElements.define('provider-settings-link', ProviderSettingsLink);
