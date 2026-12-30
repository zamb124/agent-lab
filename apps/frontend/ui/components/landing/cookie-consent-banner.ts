/**
 * Баннер согласия на cookie: opt-in, равнозначные кнопки, настройки категорий.
 */
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { storageGet, storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { cosmicUiStyles } from '@platform/lib/styles/shared/cosmic-marketing.styles.js';
import { allowNewGrant, denyAnalytics, storedGrant, consentKey as COOKIE_CONSENT_STORAGE_KEY } from '../../_helpers/analytics-permission.js';
import { cookieConsentDecisionIsCurrent } from '../../_helpers/cookie-consent-analytics.js';
import { publicAnalyticsInjected, stopPublicAnalytics } from '../../_helpers/public-analytics.js';
import { PUBLIC_ROUTE_KEYS } from '../../app/frontend-routes.js';
import '@platform/lib/components/fields/platform-field.js';
import type {CSSResultGroup, PropertyValues, TemplateResult} from 'lit';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { SliceController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function bundleConsent(bundle: Record<string, unknown>): { version: string; analyticsConfigured: boolean } {
    const version = bundle.cookie_consent_text_version;
    if (typeof version !== 'string' || version === '') {
        throw new Error('cookie-consent-banner: cookie_consent_text_version required');
    }
    const analyticsConfigured = bundle.analytics_configured;
    if (typeof analyticsConfigured !== 'boolean') {
        throw new Error('cookie-consent-banner: analytics_configured boolean required');
    }
    return { version, analyticsConfigured };
}



export class CookieConsentBanner extends PlatformElement {
    static i18nNamespace = 'cookies';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        cosmicUiStyles,
        css`
            :host {
                display: none;
            }
            :host([visible]) {
                display: block;
                position: fixed;
                left: 0;
                right: 0;
                bottom: 0;
                z-index: 10000;
                pointer-events: none;
            }
            .panel {
                pointer-events: auto;
                margin: 0 auto var(--space-4);
                width: min(620px, calc(100% - 32px));
                margin-left: max(96px, calc(50% - 310px));
                padding: var(--space-5) var(--space-6);
                background: linear-gradient(135deg, var(--marketing-cosmic-nebula-a), var(--marketing-cosmic-nebula-b))
                    var(--marketing-cosmic-bg);
                border: 1px solid var(--marketing-cosmic-panel-border);
                clip-path: var(--marketing-cosmic-btn-clip);
                color: var(--marketing-cosmic-text);
                box-shadow: var(--marketing-cosmic-panel-shadow);
            }
            .title {
                margin: 0 0 var(--space-2);
                font-family: var(--font-mono);
                font-size: var(--text-sm);
                font-weight: 600;
                letter-spacing: 0.1em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-cyan);
            }
            .body {
                margin: 0 0 var(--space-3);
                font-size: var(--text-sm);
                line-height: 1.5;
                color: var(--marketing-cosmic-muted);
            }
            .links {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-4);
                margin: 0 0 var(--space-4);
            }
            .links a {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                letter-spacing: 0.06em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-muted);
                text-decoration: none;
                border-bottom: 1px solid var(--marketing-cosmic-line-strong);
                padding-bottom: 2px;
            }
            .links a:hover {
                color: var(--marketing-cosmic-cyan);
                border-bottom-color: var(--marketing-cosmic-cyan);
            }
            .actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            .actions .cosmic-btn {
                flex: 1 1 150px;
                min-height: 44px;
                font-size: var(--text-sm);
            }
            .actions .cosmic-btn:disabled {
                opacity: 0.5;
                cursor: default;
            }
            .categories {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                margin: 0 0 var(--space-4);
            }
            .panel[data-notice] {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                gap: var(--space-1) var(--space-2);
                align-items: center;
            }
            .panel[data-notice] > :is(.body, .title) {
                grid-column: 1 / -1;
                margin-bottom: 0;
            }
            .panel[data-notice] .links {
                margin-bottom: 0;
            }
            @media (max-width: 900px) {
                .panel {
                    margin-left: auto;
                }
            }
            @media (max-width: 767px), (max-height: 480px) {
                /* В конце документа под панель остаётся место по её фактической высоте. */
                :host([visible]) {
                    position: sticky;
                    z-index: calc(var(--marketing-header-layer) - 1);
                    display: flow-root;
                }
                .panel {
                    box-sizing: border-box;
                    background: var(--marketing-cosmic-bg);
                    border-color: var(--marketing-cosmic-line-strong);
                    width: min(100% - 2 * var(--space-2), 760px);
                    margin-inline: auto;
                    margin-bottom: max(var(--space-2), var(--platform-safe-bottom));
                    padding: var(--space-3);
                    max-height: min(46dvh, 390px);
                    overflow-y: auto;
                    overscroll-behavior: contain;
                }
                .panel:has(.categories, [role=alert]) {
                    max-height: min(82dvh, 550px);
                }
                .title, .body { margin-bottom: 0; }
                .body {
                    color: var(--marketing-cosmic-text);
                    font-size: var(--text-xs);
                    line-height: 1.4;
                }
                .links {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    gap: var(--space-2);
                    margin-bottom: 0;
                }
                .links a {
                    display: inline-flex;
                    align-items: center;
                    min-height: 44px;
                    padding: 0;
                    border: 0;
                    font-family: inherit;
                    text-transform: none;
                    letter-spacing: normal;
                    line-height: 1.25;
                    overflow-wrap: anywhere;
                    text-decoration: underline;
                    text-underline-offset: var(--space-1);
                }
                .actions {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                }
                .actions .cosmic-btn {
                    flex: 0 0 auto;
                    width: 100%;
                    min-width: 0;
                    padding-inline: var(--space-2);
                    white-space: normal;
                    overflow-wrap: anywhere;
                    line-height: 1.25;
                }
                .actions:has(> button:only-child) {
                    display: flex;
                }
                .actions .cosmic-btn:last-child {
                    grid-column: 1 / -1;
                }
            }
            @media (max-width: 480px) and (max-height: 600px) {
                .panel {
                    padding-block: var(--space-2);
                }
                /* Preserve the accessible dialog name and both rows of actions at 320 × 568. */
                .panel:not([data-notice], :has(.categories, [role=alert])) .title {
                    position: absolute;
                    clip-path: inset(50%);
                }
            }
            @media (min-width: 481px) and (max-height: 480px) {
                .panel {
                    padding: var(--space-2) var(--space-3);
                    margin-bottom: max(var(--space-1), var(--platform-safe-bottom));
                }
                .panel[data-notice] { row-gap: 0; }
                .panel[data-notice] > :is(.body, .title, .links) { grid-column: 1; }
                .panel[data-notice] .body { font-size: var(--text-xs); }
                .panel[data-notice] .actions { grid-area: 1 / 2 / 4 / 3; }
                .panel[data-notice] .cosmic-btn { min-height: var(--control-height); }
            }
        `,
    ];

    constructor() {
        super();
        this._consent = this.useSlice('frontend/cookie_consent');
        this._recordOp = this.useOp('frontend/cookie_consent_record');
        this._siteBundle = this.useOp('frontend/public_site_bundle');
        this._localeSel = this.select((s) => s.i18n.locale);
        this._routeSel = this.select((s) => s.router.routeKey);
        this._modalOpen = this.select((s) => s.modals.stack.length > 0);
        this._consentSel = this.select((s) => s.frontendCookieConsent);
    }
    private _consent: ControllerFor<'frontend/cookie_consent'>;
    private _recordOp: OpController;
    private saveFailed = '';
    private _siteBundle: OpController;
    private _localeSel: SelectController<any>;
    private _routeSel: SelectController<any>;
    private _modalOpen: SelectController<boolean>;
    private _consentSel: SelectController<any>;


    override platformBusReady(): void {
        void this._siteBundle.run(null);
        const consent = this._consentSel.value;
        if (!consent.hydrated) {
            let snapshot: unknown = null;
            try {
                snapshot = storageGetJson(COOKIE_CONSENT_STORAGE_KEY);
            } catch {
                // Storage may be disabled or corrupt. Ask again without enabling tracking.
            }
            this._consent.hydrate(snapshot);
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated && super.updated(changed);
        if (this._consentSel.value.hydrated && this._routeSel.value === 'cookies') {
            const url = new URL(window.location.href);
            if (url.searchParams.get('settings') === '1') {
                url.searchParams.delete('settings');
                history.replaceState(history.state, '', url);
                this._consent.openSettings(null);
            }
        }
        this.toggleAttribute('visible', !this._modalOpen.value && this._shouldShow());
    }

    _bundle(): Record<string, unknown> | null {
        const bundleRes = this._siteBundle.lastResult;
        return isPlainRecord(bundleRes) ? bundleRes : null;
    }

    _shouldShow() {
        const routeKey = this._routeSel.value;
        if (typeof routeKey !== 'string' || !PUBLIC_ROUTE_KEYS.has(routeKey)) {
            return false;
        }
        const bundle = this._bundle();
        if (!bundle) {
            return false;
        }
        const { version, analyticsConfigured } = bundleConsent(bundle);
        const consent = this._consentSel.value;
        if (consent.settingsOpen) {
            return true;
        }
        return !cookieConsentDecisionIsCurrent({
            hydrated: consent.hydrated,
            decision: consent.decision,
            consentTextVersion: consent.consentTextVersion,
            analyticsOffered: consent.analyticsOffered,
            bundleVersion: version,
            analyticsConfigured,
        });
    }

    _legalUrl(pathname: string) {
        const lang = this._localeSel.value;
        if (lang === 'ru') {
            return `${pathname}?lang=ru`;
        }
        if (lang === 'en') {
            return `${pathname}?lang=en`;
        }
        throw new Error('cookie-consent-banner: i18n.locale must be ru or en');
    }

    async _submit(decision: string, analyticsAllowed: boolean) {
        const bundle = this._bundle();
        if (!bundle) {
            throw new Error('cookie-consent-banner: site bundle required');
        }
        const { version, analyticsConfigured } = bundleConsent(bundle);
        const locale = this._localeSel.value;
        if (locale !== 'ru' && locale !== 'en') {
            throw new Error('cookie-consent-banner: locale must be ru or en');
        }
        let before: string | null = null;
        try {
            before = storageGet(COOKIE_CONSENT_STORAGE_KEY);
        } catch {
            if (analyticsAllowed) {
                this.saveFailed = 'save_failed';
                this.requestUpdate();
                return;
            }
        }
        const previousId = storedGrant()?.id ?? this._consentSel.value.cookieConsentId;
        const payload: Record<string, unknown> = {
            decision,
            analytics_allowed: analyticsAllowed,
            consent_text_version: version,
            locale,
        };
        if (previousId !== '') {
            payload.supersedes_cookie_consent_id = previousId;
        }
        this.saveFailed = '';
        const mustReload = !analyticsAllowed && publicAnalyticsInjected();
        if (!analyticsAllowed) {
            try {
                denyAnalytics(previousId);
            } finally {
                stopPublicAnalytics();
            }
        }
        const recorded = await this._recordOp.run(payload).catch(() => null);
        if (!this.isConnected) return;
        if (!isPlainRecord(recorded) || typeof recorded.cookie_consent_id !== 'string' || !recorded.cookie_consent_id
            || typeof recorded.created_at !== 'string' || !recorded.created_at
            || recorded.analytics_allowed !== analyticsAllowed || recorded.decision !== decision
            || recorded.consent_text_version !== version) {
            this.saveFailed = analyticsAllowed ? 'save_failed' : 'withdrawal_failed';
            this.requestUpdate();
            return;
        }
        const snapshot = {
            cookieConsentId: recorded.cookie_consent_id,
            consentTextVersion: version,
            decision,
            analyticsAllowed,
            analyticsOffered: analyticsConfigured,
            decidedAt: recorded.created_at,
        };
        try {
            if (analyticsAllowed && before !== storageGet(COOKIE_CONSENT_STORAGE_KEY)) {
                window.location.reload();
                return;
            }
            storageSetJson(COOKIE_CONSENT_STORAGE_KEY, snapshot);
        } catch {
            if (analyticsAllowed) {
                this.saveFailed = 'save_failed';
                this.requestUpdate();
                return;
            }
        }
        if (analyticsAllowed) allowNewGrant();
        this._consent.decide(snapshot);
        if (mustReload) {
            window.location.reload();
        }
    }

    _onAcceptAll() {
        void this._submit('accept_all', true);
    }

    _onNecessaryOnly() {
        void this._submit('necessary_only', false);
    }

    _onUnderstood() {
        void this._submit('necessary_only', false);
    }

    _onSaveSettings() {
        const analyticsAllowed = this._consentSel.value.analyticsDraft;
        void this._submit('custom', analyticsAllowed);
    }

    _renderCategories(analyticsConfigured: boolean) {
        const consent = this._consentSel.value;
        return html`
            <div class="categories">
                <platform-field
                    .type=${'boolean'}
                    .value=${true}
                    .label=${this.t('banner.category_necessary')}
                    .hint=${this.t('banner.category_necessary_hint')}
                    mode="edit"
                    disabled
                ></platform-field>
                ${analyticsConfigured
                    ? html`
                          <platform-field
                              .type=${'boolean'}
                              .value=${consent.analyticsDraft}
                              .label=${this.t('banner.category_analytics')}
                              .hint=${this.t('banner.category_analytics_hint')}
                              mode="edit"
                              @change=${(event: CustomEvent) => {
                                  this._consent.setAnalyticsDraft({ value: event.detail.value });
                              }}
                          ></platform-field>
                      `
                    : null}
            </div>
        `;
    }

    override render(): TemplateResult {
        const bundle = this._bundle();
        if (!bundle) {
            return html``;
        }
        const { analyticsConfigured } = bundleConsent(bundle);
        const consent = this._consentSel.value;
        const busy = this._recordOp.busy;
        const body = analyticsConfigured
            ? this.t('banner.body')
            : this.t('banner.body_necessary_only');
        return html`
            <div class="panel" ?data-notice=${!analyticsConfigured && !consent.settingsOpen} role="dialog" aria-labelledby="cookie-consent-title">
                <h2 class="title" id="cookie-consent-title">${this.t('banner.title')}</h2>
                <p class="body">${body}</p>
                <div class="links">
                    <a href=${this._legalUrl('/cookies')}>${this.t('banner.link_policy')}</a>
                    <a href=${this._legalUrl('/consent/cookies')}>${this.t('banner.link_consent')}</a>
                </div>
                ${consent.settingsOpen ? this._renderCategories(analyticsConfigured) : null}
                ${this.saveFailed ? html`<p class="body" role="alert">${this.t('banner.' + this.saveFailed)}</p>` : null}
                <div class="actions">
                    ${consent.settingsOpen
                        ? html`
                              <button class="cosmic-btn cosmic-btn--primary" type="button" ?disabled=${busy}
                                  @click=${this._onSaveSettings}>
                                  ${this.t('banner.save')}
                              </button>
                          `
                        : analyticsConfigured
                          ? html`
                                <button class="cosmic-btn" type="button" ?disabled=${busy}
                                    @click=${this._onAcceptAll}>
                                    ${this.t('banner.accept_all')}
                                </button>
                                <button class="cosmic-btn" type="button" ?disabled=${busy}
                                    data-necessary @click=${this._onNecessaryOnly}>
                                    ${this.t('banner.necessary_only')}
                                </button>
                                <button class="cosmic-btn" type="button" ?disabled=${busy}
                                    @click=${() => this._consent.openSettings(null)}>
                                    ${this.t('banner.settings')}
                                </button>
                            `
                          : html`
                                <button class="cosmic-btn cosmic-btn--primary" type="button" ?disabled=${busy}
                                    data-necessary @click=${this._onUnderstood}>
                                    ${this.t('banner.understood')}
                                </button>
                            `}
                </div>
            </div>
        `;
    }
}

customElements.define('cookie-consent-banner', CookieConsentBanner);
