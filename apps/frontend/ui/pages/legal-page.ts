/**
 * Страница legal — policy / terms / cookies / cookie_consent по атрибуту kind.
 */
import { css, html } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { marketingPublicContentPageStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { mergePlatformI18nVars } from '@platform/lib/utils/platform-i18n-vars.js';
import { applyPublicDocumentMeta, PublicDocumentMetaSyncController } from '../_helpers/public-document-meta.js';
import '../components/landing/landing-header.js';
import '../components/landing/landing-footer.js';
import '../components/cosmic/cosmic-scope.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const LEGAL_KINDS = Object.freeze({
    policy: Object.freeze({ ns: 'privacy', path: '/policy', descriptionKey: 'meta.policy_description' }),
    terms: Object.freeze({ ns: 'terms', path: '/terms', descriptionKey: 'meta.terms_description' }),
    cookies: Object.freeze({ ns: 'cookies', path: '/cookies', descriptionKey: 'meta.cookies_description' }),
    cookie_consent: Object.freeze({ ns: 'cookie_consent', path: '/consent/cookies', descriptionKey: 'meta.cookie_consent_description' }),
});

function isLegalKind(kind: string): kind is keyof typeof LEGAL_KINDS {
    return Object.prototype.hasOwnProperty.call(LEGAL_KINDS, kind);
}
const LEGAL_I18N_STRING_KEYS = [
    'company_name_ru',
    'company_name_en',
    'legal_form_ru',
    'legal_form_en',
    'inn',
    'kpp',
    'ogrn',
    'legal_address_ru',
    'legal_address_en',
    'contact_email',
    'support_email',
    'dpo_email',
    'phone',
    'retention_logs',
    'retention_messages',
    'retention_accounts',
    'cloud_provider',
    'cloud_region',
    'analytics_tools',
    'billing_provider',
    'bank_name_ru',
    'bank_name_en',
    'bank_account',
    'bank_bik',
    'bank_correspondent_account',
    'bank_inn',
    'bank_address_ru',
    'bank_address_en',
];

export class LegalPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        kind: { type: String },
    };
    declare kind: string;

    static override styles: CSSResultGroup = [PlatformPage.styles, ...marketingPublicContentPageStyles, css`
        .marketing-content { hyphens: auto; }
        .marketing-content :is(h1, h2, .updated) { text-wrap: balance; }
        @media (max-width: 480px) {
            .marketing-content { padding-inline: min(5vw, var(--marketing-section-padding-x)); }
            .marketing-content-title { font-size: clamp(1rem, 0.6rem + 4.5vw, var(--text-2xl)); }
            .marketing-prose h2 { font-size: clamp(1rem, 0.7rem + 3vw, var(--text-xl)); }
        }
    `];

    constructor() {
        super();
        this.kind = 'policy';
        this._localeSel = this.select((s) => s.i18n.locale);
        this._bundleSel = this.select((s) => s.i18n.translations[s.i18n.locale]);
        this._siteBundle = this.useOp('frontend/public_site_bundle');
        new PublicDocumentMetaSyncController(this, () => this._syncDocumentMeta());
    }
    private _localeSel: SelectController<string>;
    private _bundleSel: SelectController<Record<string, unknown> | undefined>;
    private _siteBundle: OpController;


    override connectedCallback(): void {
        super.connectedCallback();
        void this._siteBundle.run(null);
    }

    _spec() {
        if (!isLegalKind(this.kind)) {
            throw new Error(`legal-page: unknown kind ${this.kind}`);
        }
        return LEGAL_KINDS[this.kind];
    }

    _syncDocumentMeta() {
        if (typeof window === 'undefined') return;
        const spec = this._spec();
        const origin = window.location.origin;
        applyPublicDocumentMeta({
            title: this._lt('title', undefined, spec.ns),
            description: this.t(spec.descriptionKey, {}, 'landing'),
            canonicalUrl: `${origin}${spec.path}`,
            ogImageUrl: `${origin}/static/frontend/assets/images/main_img.png`,
        });
    }

    _legalRecord() {
        const bundleRes = this._siteBundle.lastResult;
        if (!isPlainRecord(bundleRes)) {
            return null;
        }
        const legal = bundleRes.legal;
        if (!isPlainRecord(legal)) {
            return null;
        }
        return legal;
    }

    _legalI18nVars() {
        const legal = this._legalRecord();
        if (!legal) {
            return {};
        }
        const vars: Record<string, string | number> = {};
        for (const key of LEGAL_I18N_STRING_KEYS) {
            const value = legal[key];
            if (typeof value !== 'string' || value === '') {
                throw new Error(`legal-page: legal.${key} required`);
            }
            vars[key] = value;
        }
        if (typeof legal.min_age !== 'number') {
            throw new Error('legal-page: legal.min_age required');
        }
        vars.min_age = legal.min_age;
        return vars;
    }

    _lt(key: string, vars: Record<string, string | number> | undefined, ns: string) {
        return this.t(key, mergePlatformI18nVars({ ...this._legalI18nVars(), ...vars }), ns);
    }

    private renderSection(ns: string, section: string, data: unknown) {
        if (!isPlainRecord(data)) throw new Error('Invalid legal section');
        const paragraphs = Object.keys(data).filter(key => /^p[0-9]+$/.test(key))
            .sort((a, b) => Number(a.slice(1)) - Number(b.slice(1)));
        return html`
            <section>
                <h2>${this._lt(`${section}.title`, undefined, ns)}</h2>
                ${paragraphs.map((paragraphKey) =>
                    typeof data[paragraphKey] === 'string'
                        ? html`<p>${this._lt(`${section}.${paragraphKey}`, undefined, ns)}</p>`
                        : null,
                )}
                ${Array.isArray(data.list)
                    ? html`<ul>
                          ${data.list.map((_item: unknown, listIndex: number) =>
                                  html`<li>${this._lt(`${section}.list.${listIndex}`, undefined, ns)}</li>`,
                          )}
                      </ul>`
                    : null}
            </section>
        `;
    }

    override render(): TemplateResult {
        const spec = this._spec();
        const ns = spec.ns;
        const bundle = this._bundleSel.value?.[ns];
        const sections = isPlainRecord(bundle) ? Object.keys(bundle).filter(key => /^section_[0-9]+$/.test(key))
            .sort((a, b) => Number(a.slice(8)) - Number(b.slice(8)))
            .map(key => this.renderSection(ns, key, bundle[key])) : [];
        return html`
            <cosmic-scope reading class="marketing-page-container">
                <landing-header></landing-header>
                <section data-cosmic-chapter data-cosmic-hue="210" data-cosmic-label=${this._lt('title', undefined, ns)}>
                <div class="marketing-content" lang=${this._localeSel.value}>
                    <header class="marketing-content-hero">
                        <h1 class="marketing-content-title motion-fade-in">${this._lt('title', undefined, ns)}</h1>
                        <p class="updated">${this._lt('updated', undefined, ns)} ${this._lt('updated_at', undefined, ns)}</p>
                    </header>
                    <div class="marketing-prose">${sections}</div>
                </div>
                </section>
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}

customElements.define('legal-page', LegalPage);
