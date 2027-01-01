/**
 * Полоса runtime-статуса free-pool провайдеров на вкладке скоринга.
 * Только props; фабрики не импортирует.
 */

import { cardSurface } from '@platform/lib/styles/shared/glass.styles.js';
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { statusDot } from '@platform/lib/styles/shared/badge.styles.js';
import { html, css, nothing } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import './llm-free-access.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatDurationSeconds } from '@platform/lib/utils/format-duration.js';
import '@platform/lib/components/platform-help-hint.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { LLMProviderRuntimeStatus } from '@platform/lib/events/wire/frontend.gen.js';

export const LLM_PROVIDER_ERROR_CLASS_I18N = Object.freeze({
    rate_limited: 'settings_page.model_scoring.error_rate_limited',
    payment_required: 'settings_page.model_scoring.error_payment_required',
    auth_rejected: 'settings_page.model_scoring.error_auth_rejected',
    probe_denied: 'settings_page.model_scoring.error_probe_denied',
    timeout: 'settings_page.model_scoring.error_timeout',
    transient: 'settings_page.model_scoring.error_transient',
    http_error: 'settings_page.model_scoring.error_http_error',
    transport: 'settings_page.model_scoring.error_transport',
    content_filter: 'settings_page.model_scoring.error_content_filter',
    unspecified: 'settings_page.model_scoring.error_unspecified',
});

function hasOwnErrorClass(
    catalog: typeof LLM_PROVIDER_ERROR_CLASS_I18N,
    key: string,
): key is Extract<keyof typeof LLM_PROVIDER_ERROR_CLASS_I18N, string> {
    return Object.prototype.hasOwnProperty.call(catalog, key);
}

export function llmProviderErrorClassLabel(t: (key: string) => string, errorClass: string) {
    if (!hasOwnErrorClass(LLM_PROVIDER_ERROR_CLASS_I18N, errorClass)) {
        throw new Error(`unknown error_class ${errorClass}`);
    }
    return t(LLM_PROVIDER_ERROR_CLASS_I18N[errorClass]);
}

export function llmProviderErrorClassIsBlocking(errorClass: string) {
    return errorClass === 'payment_required' || errorClass === 'auth_rejected';
}

export class LlmProviderStatusStrip extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        providers: { attribute: false },
        selected: { state: true },
    }
    declare providers: LLMProviderRuntimeStatus[];
    private declare selected: string | undefined;

    async openProvider(provider: string) {
        this.selected = provider;
        await this.updateComplete;
        const panel = this.renderRoot.querySelector<HTMLElement>('llm-free-access');
        panel?.focus({ preventScroll: true });
        panel?.scrollIntoView({ block: 'nearest' });
    }

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
            }
            .strip {
                display: grid;
                ${responsiveColumns('auto-fit', 16, 'rem')}
                gap: var(--space-2);
            }
            .provider-card {
                ${cardSurface}
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-height: var(--control-height);
                padding-inline: var(--space-3);
            }
            .provider-card:has(button[aria-expanded=true]), .provider-card:hover {
                border-color: var(--violet);
                background: var(--tint);
            }
            button {
                cursor: pointer;
                text-align: start;
                border: 0;
                background: transparent;
                padding: var(--space-2) 0;
                align-self: stretch;
                align-content: center;
                display: grid;
                gap: var(--space-1);
                flex: 1;
                min-width: 0;
                font: inherit;
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
            }
            button:focus-visible { outline: none; }
            .provider-card:has(button:focus-visible), llm-free-access:focus-visible { outline: 2px solid var(--violet); }
            llm-free-access { margin-block-end: var(--space-3); border-radius: var(--radius-lg); outline-offset: 2px; }
            .dot { ${statusDot} }
            .provider-card[data-tone="success"] .dot { background: var(--success); }
            .provider-card[data-tone="warning"] .dot { background: var(--warning); }
            .provider-card[data-tone="error"] .dot { background: var(--error); }
            .provider-card[data-tone="tertiary"] .dot { background: var(--text-tertiary); }
            .slug {
                font-weight: 600;
                color: var(--text-primary);
            }
            .meta {
                color: var(--text-secondary); font-size: var(--text-xs);
            }
        `,
    ];

    private _restriction(provider: LLMProviderRuntimeStatus) {
        const d = provider.diagnostics;
        if (!d) throw new Error('Missing Free diagnostics');
        const label = (key: string) => this.t('settings_page.model_scoring.' + key);
        if (d.charge_review) return label('charge_review');
        if (d.route === 'no_proxy' || d.route === 'blocked') return label('route_' + d.route);
        if (d.spend !== 'confirmed' && d.spend !== 'automatic') return label('spend_' + d.spend);
        if (d.quota_wait_seconds) return label('quota_wait') + ' · ' + formatDurationSeconds(d.quota_wait_seconds);
        if (!d.eligible && d.privacy_blocked) return label('privacy_blocked');
        if (!d.eligible && d.expired) return label('price_expired');
        return !d.eligible ? label('no_eligible') : '';
    }

    _tone(provider: LLMProviderRuntimeStatus) {
        if (provider.availability === 'not_configured') {
            return 'tertiary';
        }
        if (
            (provider.error_class != null && llmProviderErrorClassIsBlocking(provider.error_class))
            || (provider.last_probe != null && provider.last_probe.ok === false)
        ) {
            return 'error';
        }
        if (provider.diagnostics?.charge_review) return 'error';
        if (this._restriction(provider)) return 'warning';
        if (provider.availability === 'cooldown') {
            return 'warning';
        }
        if (provider.availability === 'available') {
            return 'success';
        }
        throw new Error(`llm-provider-status-strip: unknown availability ${provider.availability}`);
    }

    _providerMeta(provider: LLMProviderRuntimeStatus) {
        if (provider.availability === 'not_configured') {
            return this.t('settings_page.model_scoring.meta_no_key');
        }
        const restriction = this._restriction(provider);
        if (restriction) return restriction;
        if (provider.last_probe?.error_class === 'probe_denied') {
            return this.t('settings_page.model_scoring.error_probe_denied');
        }
        if (provider.availability === 'cooldown') {
            if (typeof provider.http_status === 'number') {
                return String(provider.http_status);
            }
            if (typeof provider.cooldown_seconds === 'number') {
                return formatDurationSeconds(provider.cooldown_seconds);
            }
            return this.t('settings_page.model_scoring.status_cooldown');
        }
        if (
            provider.last_probe != null
            && provider.last_probe.ok === false
            && provider.last_probe.error_class != null
        ) {
            return llmProviderErrorClassLabel((key: string) => this.t(key), provider.last_probe.error_class);
        }
        const remaining = provider.diagnostics?.daily_remaining;
        if (remaining != null) return this.t('settings_page.model_scoring.daily_remaining') + ' · ' + remaining;
        return provider.last_probe?.ok ? this.t('settings_page.model_scoring.probe_ok') : '';
    }

    _hintText(provider: LLMProviderRuntimeStatus) {
        const parts: string[] = [];
        const translate = (key: string) => this.t(key);
        const d = provider.diagnostics;
        if (d && provider.configured) {
            const label = (key: string) => this.t('settings_page.model_scoring.' + key);
            parts.push(label('route_' + d.route), label('spend_' + d.spend), label('eligible') + ' · ' + d.eligible);
            if (d.expired) parts.push(label('price_expired') + ' · ' + d.expired);
            if (d.privacy_blocked) parts.push(label('privacy_blocked') + ' · ' + d.privacy_blocked);
            if (d.charge_review) parts.push(label('charge_review') + ' · ' + d.charge_review);
            if (d.quota_wait_seconds) parts.push(label('quota_wait') + ' · ' + formatDurationSeconds(d.quota_wait_seconds));
        }
        if (provider.error_class != null) {
            parts.push(llmProviderErrorClassLabel(translate, provider.error_class));
        }
        if (typeof provider.error_text === 'string' && provider.error_text !== '') {
            parts.push(provider.error_text);
        }
        if (
            provider.last_probe != null
            && provider.last_probe.ok === false
            && provider.last_probe.error_class != null
        ) {
            const probeLabel = provider.last_probe.error_class === 'probe_denied'
                ? this.t('settings_page.model_scoring.probe_denied_hint')
                : llmProviderErrorClassLabel(translate, provider.last_probe.error_class);
            if (!parts.includes(probeLabel)) {
                parts.push(probeLabel);
            }
        }
        if (
            provider.last_probe != null
            && typeof provider.last_probe.error_text === 'string'
            && provider.last_probe.error_text !== ''
            && provider.last_probe.error_text !== provider.error_text
        ) {
            parts.push(provider.last_probe.error_text);
        }
        return parts.join('\n');
    }

    override render(): TemplateResult {
        if (!Array.isArray(this.providers)) {
            throw new Error('llm-provider-status-strip: providers must be an array');
        }
        const active = this.providers.find(p => p.provider === this.selected);
        return html`
            ${active?.diagnostics ? keyed(active.provider + active.diagnostics.version + active.diagnostics.spend, html`
                <llm-free-access tabindex="-1" .provider=${active.provider} .policy=${active.diagnostics}></llm-free-access>
            `) : nothing}
            <div class="strip">
                ${this.providers.map((provider) => {
                    if (!provider || typeof provider !== 'object') {
                        throw new Error('llm-provider-status-strip: provider must be an object');
                    }
                    const meta = this._providerMeta(provider);
                    const hint = this._hintText(provider);
                    return html`
                        <span class="provider-card" data-tone=${this._tone(provider)}>
                            <span class="dot"></span>
                            <button type="button" aria-expanded=${String(provider === active)} data-provider=${provider.provider}
                                @click=${() => {
                                    if (active === provider) this.selected = undefined;
                                    else void this.openProvider(provider.provider);
                                }}>
                                <span class="slug">${provider.provider}</span>
                                ${meta === '' ? nothing : html`<span class="meta">${meta}</span>`}
                            </button>
                            ${hint === ''
                                ? nothing
                                : html`<platform-help-hint .text=${hint}></platform-help-hint>`}
                        </span>
                    `;
                })}
            </div>
        `;
    }
}

customElements.define('llm-provider-status-strip', LlmProviderStatusStrip);
