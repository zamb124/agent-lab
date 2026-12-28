import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import previews from '../../../seo/previews.json' with { type: 'json' };
/**
 * Базовая страница продуктового лендинга — core Design System.
 */
import { css, html } from 'lit';
import { solutionLinks, solutionRoute } from '../../_helpers/solution-links.js';
import { FrontendLeadFormModal } from '../../modals/lead-form-modal.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { buildServiceEntryUrl } from '@platform/lib/utils/build-service-entry-url.js';
import { marketingProductPageStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import '@platform/lib/components/platform-button.js';
import '../landing/landing-header.js';
import '../landing/landing-footer.js';
import '../cosmic/cosmic-scope.js';
import { applyPublicDocumentMeta, PublicDocumentMetaSyncController } from '../../_helpers/public-document-meta.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { AuthStatus } from '@platform/lib/events/reducers/auth.js';

export type ProductLandingSection = 'hero' | 'download' | 'gallery' | 'features' | 'steps' | 'benefits' | 'use-cases' | 'faq' | 'cta';

/** Таргет скачивания десктопного продукта: ОС и архитектура (macOS — универсальный), URL ассета релиза. */
export interface ProductLandingDownloadTarget {
    os: 'macos' | 'windows-x64' | 'windows-arm64' | 'linux-x64' | 'linux-arm64' | 'linux-x64-deb' | 'linux-arm64-deb';
    url: string;
    command?: string;
}

export interface ProductLandingHeroImage {
    kind: 'static' | 'locale';
    value: string | ((locale: 'ru' | 'en') => string);
}

export interface ProductLandingGalleryImage {
    src: string;
    altKey: string;
}

export type ProductLandingServiceEntry = 'flows' | 'networkle' | 'sync' | 'documents' | 'frontend' | 'geo' | 'wiki' | 'shop' | 'worktracker' | 'stock';
export type ProductLandingAccent = 'accent' | 'success' | 'accent-secondary';

export class ProductLandingPage extends PlatformPage {
    static i18nNamespace = 'frontend_products';
    static productKey: string = '';
    static sections: ProductLandingSection[] = [];
    static serviceEntry: ProductLandingServiceEntry = 'flows';
    static entrySuffix = '';
    static productAccent: ProductLandingAccent = 'accent';
    static faqCount: number = 3;
    static reading = false;
    static heroImage: ProductLandingHeroImage = { kind: 'static', value: '' };
    static galleryImages: ProductLandingGalleryImage[] = [];
    static downloadTargets: ProductLandingDownloadTarget[] = [];

    static override styles: CSSResultGroup = [PlatformPage.styles, ...marketingProductPageStyles, css`
        .access-note {
            display: block;
            margin: var(--space-4) auto;
            color: var(--text-secondary);
            font: 400 var(--text-sm)/1.5 var(--font-sans);
            max-width: 62ch;
            text-wrap: pretty;
        }
        .access-note a { color: var(--marketing-product-accent); text-underline-offset: 3px; }
        .setup-guide {
            display: inline-flex;
            align-items: center;
            min-height: 44px;
            margin-inline: var(--space-4);
            text-underline-offset: 4px;
            color: var(--text-primary);
        }
        .product-guides {
            max-width: 34rem;
            margin: var(--space-8) auto 0;
            text-align: start;
        }
        .product-guides h3 {
            margin: 0 0 var(--space-2);
            font-size: var(--text-sm);
            font-weight: var(--font-medium);
            color: var(--text-secondary);
        }
        .product-guides a {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: var(--space-4);
            padding-block: var(--space-4);
            font-size: var(--text-base);
            color: var(--text-primary);
            text-decoration: none;
            border-top: 1px solid var(--marketing-cosmic-line-strong);
        }
        .product-guides a:last-child { border-bottom: 1px solid var(--marketing-cosmic-line-strong); }
        .product-guides a:hover { text-decoration: underline; text-underline-offset: 4px; }
        .product-guides a span { color: var(--marketing-product-accent); }
        .product-guides a:focus-visible, .setup-guide:focus-visible {
            outline: 2px solid var(--marketing-product-accent);
            outline-offset: 3px;
        }
    `];

    constructor() {
        super();
        this._authStatusSel = this.select((s) => s.auth.status);
        this._localeSel = this.select((s) => s.i18n.locale);
        new PublicDocumentMetaSyncController(this, () => this._syncProductDocumentMeta());
    }
    private _authStatusSel: SelectController<AuthStatus>;
    private readonly _checkingSession = this.select(state => state.auth.silentProbePending);
    private _pendingDestination: string | null = null;
    protected _localeSel: SelectController<string>;


    override connectedCallback(): void {
        super.connectedCallback();
        const ctor = this.constructor as typeof ProductLandingPage;
        if (ctor.productAccent !== 'accent') {
            this.setAttribute('product-accent', ctor.productAccent);
        }
    }

    _translationKey(relativeKey: string) {
        const ctor = this.constructor as typeof ProductLandingPage;
        return `${ctor.productKey}.${relativeKey}`;
    }

    _t(relativeKey: string) {
        return this.t(this._translationKey(relativeKey));
    }

    _resolveImageSrc(image: ProductLandingHeroImage) {
        const locale = this._localeSel.value;
        if (locale !== 'ru' && locale !== 'en') {
            throw new Error(`${this.tagName.toLowerCase()}: i18n.locale must be ru or en`);
        }
        if (image.kind === 'locale') {
            if (typeof image.value !== 'function') {
                throw new Error(`${this.tagName.toLowerCase()}: locale image requires resolver function`);
            }
            return image.value(locale);
        }
        if (typeof image.value !== 'string' || !image.value) {
            throw new Error(`${this.tagName.toLowerCase()}: static image src is required`);
        }
        return image.value;
    }

    _resolveHeroImageSrc() {
        const heroImage = (this.constructor as typeof ProductLandingPage).heroImage;
        return this._resolveImageSrc(heroImage);
    }

    static get marketingPath(): string {
        const solution = solutionRoute(this.productKey);
        return solution ? `/${solution.path}` : `/products/${this.productKey}`;
    }

    _syncProductDocumentMeta() {
        if (typeof window === 'undefined') return;
        const ctor = this.constructor as typeof ProductLandingPage;
        if (!ctor.productKey) {
            throw new Error(`${this.tagName.toLowerCase()}: productKey is required`);
        }
        const origin = window.location.origin;
        const brand = getPlatformBrandBootstrap();
        const title = this._t('meta_title');
        const platformSuffix = brand && !title.startsWith(brand.platformName + ' ') ? ` | ${brand.platformName}` : '';
        const images: Record<string, string> = previews;
        const preview = images[ctor.marketingPath.slice(1)];
        if (!preview) throw new Error(`Missing preview for ${ctor.marketingPath}`);
        const filename = preview.replace('{locale}', this._localeSel.value);
        applyPublicDocumentMeta({
            title: title + platformSuffix,
            description: this._t('meta_description'),
            canonicalUrl: `${origin}${window.location.pathname.startsWith('/en/') ? '/en' : ''}${ctor.marketingPath}`,
            ogImageUrl: `${origin}/static/frontend/assets/images/land/optimized/${filename}`,
        });
    }

    _handleProductCtaClick = () => {
        const ctor = this.constructor as typeof ProductLandingPage;
        const solution = solutionRoute(ctor.productKey);
        if (solution) {
            this.openModal(FrontendLeadFormModal, {
                initialProduct: solution.owner,
                initialComment: this._t('lead_comment'),
            });
            return;
        }
        this._openService(ctor.entrySuffix);
    };

    protected _openService(suffix: string) {
        const ctor = this.constructor as typeof ProductLandingPage;
        this._openDestination(buildServiceEntryUrl(ctor.serviceEntry) + suffix);
    }

    override disconnectedCallback(): void {
        this._pendingDestination = null;
        super.disconnectedCallback();
    }

    override updated(changed: Map<string, unknown>): void {
        super.updated(changed);
        if (this._pendingDestination && !this._checkingSession.value && this.isConnected) {
            const destination = this._pendingDestination;
            this._pendingDestination = null;
            this._openDestination(destination);
        }
    }

    protected _openDestination(destination: string) {
        // Public pages render while the shared session probe is still in flight.
        if (this._checkingSession.value) {
            this._pendingDestination = destination;
            return;
        }
        if (this._authStatusSel.value === 'authenticated') {
            window.location.href = destination;
            return;
        }
        this.openModal('auth.login', { returnPath: destination });
    }

    protected _renderHeroVisual() {
        return html`
            <div class="marketing-hero-shot">
                <img
                    src=${this._resolveHeroImageSrc()}
                    alt=${this._t('hero_visual_alt')}
                    width="1200"
                    height="675"
                    loading="eager"
                    decoding="async"
                />
            </div>
        `;
    }

    protected _renderAccessNote() {
        const { productKey } = this.constructor as typeof ProductLandingPage;
        const path = this._localeSel.value === 'en' ? '/en/#costs' : '/#costs';
        const note = productKey === 'lawyer' ? 'access.lawyer'
            : productKey === 'flowers' ? 'access.flowers'
            : solutionRoute(productKey) ? 'access.setup'
            : productKey === 'memory' ? 'access.memory' : 'access.terms';
        return html`<small class="access-note">
            ${this.t(note, {}, 'landing')}
            ${solutionRoute(productKey) ? '' : html`<a href=${path}>${this.t('access.costs', {}, 'landing')}</a>`}
        </small>`;
    }

    _renderHero(action = this._t('cta_try'), onClick: () => void = this._handleProductCtaClick, busy = false) {
        return html`
            <section class="marketing-hero" data-cosmic-chapter data-cosmic-hue="196" data-cosmic-label=${this._t('hero_badge')}>
                <span class="marketing-hero-badge">${this._t('hero_badge')}</span>
                <h1 class="marketing-hero-title motion-fade-in">${this._t('hero_title')}</h1>
                ${this._renderHeroVisual()}
                <p class="marketing-hero-description">${this._t('hero_description')}</p>
                <div class="marketing-hero-cta">
                    <platform-button variant="primary" ?disabled=${busy} @click=${onClick}>
                        ${action}
                    </platform-button>
                    ${solutionRoute((this.constructor as typeof ProductLandingPage).productKey)?.owner === 'shop'
                        ? html`<a class="setup-guide" href=${this._guideHref(1)}>${this._t('setup_guide')}</a>`
                        : ''}
                </div>
                ${this._renderAccessNote()}
            </section>
        `;
    }

    /** ОС пользователя из userAgent: для подсветки рекомендуемого таргета.
     * macOS-установщик универсальный, поэтому архитектура нужна только Windows и Linux. */
    private _osDetection?: Promise<string>;
    private _detectedOs: string = '';

    /** Семейство ОС из UA — стабильно во всех браузерах. */
    _osFamily(): 'windows' | 'macos' | 'linux' | '' {
        const ua = navigator.userAgent;
        if (/Windows/i.test(ua)) return 'windows';
        if (/Mac/i.test(ua)) return 'macos';
        if (/Linux/i.test(ua)) return 'linux';
        return '';
    }

    /**
     * Архитектура — только из честного источника: userAgentData high-entropy
     * (Chromium). UA-string архитектуру на macOS/Linux не несёт (заморожен
     * Apple, молчат браузеры) — угадывать нельзя: неверная рекомендация хуже
     * её отсутствия, поэтому без честного сигнала первичной кнопки нет.
     */
    async _detectUserOs(): Promise<string> {
        const family = this._osFamily();
        if (!family) return '';
        if (family === 'macos') return 'macos';
        const uaData = (navigator as { userAgentData?: { getHighEntropyValues?: (h: string[]) => Promise<{ architecture?: string }> } }).userAgentData;
        if (!uaData?.getHighEntropyValues) {
            // Windows x64 — единственный безопасный вывод из UA: ARM-Windows
            // сообщает ARM в UA явно, остальное — x64-совместимое.
            if (family === 'windows') return /ARM64/i.test(navigator.userAgent) ? 'windows-arm64' : 'windows-x64';
            return '';
        }
        try {
            const entropy = await uaData.getHighEntropyValues(['architecture']);
            const arch = entropy.architecture === 'arm' ? 'arm64' : 'x64';
            return `${family}-${arch}`;
        } catch {
            return '';
        }
    }

    private _installCommand({ os, command }: ProductLandingDownloadTarget) {
        if (!command) return html``;
        const label = this._t('dl_copy');
        const namespace = (this.constructor as typeof ProductLandingPage).i18nNamespace;
        return html`
            <figure class="marketing-download-command">
                <figcaption>${this._t(`dl_command_${os}`)}</figcaption>
                <div>
                    <code dir="ltr">${command}</code>
                    <platform-button icon="copy" icon-only variant="ghost" aria-label=${label} title=${label}
                        @click=${() => this.copyToClipboard(command, {
                            success_i18n_key: `${namespace}:${this._translationKey('dl_copied')}`,
                            error_i18n_key: `${namespace}:${this._translationKey('dl_copy_failed')}`,
                        })}></platform-button>
                </div>
            </figure>
        `;
    }

    _renderDownload() {
        const targets = (this.constructor as typeof ProductLandingPage).downloadTargets;
        if (targets.length === 0) {
            throw new Error(`${this.tagName.toLowerCase()}: download section requires downloadTargets`);
        }
        // Детекция асинхронна (high-entropy userAgentData): до резолва все таргеты
        // равноправны в сетке — угаданная рекомендация хуже её отсутствия.
        if (!this._osDetection) {
            this._osDetection = this._detectUserOs().then((os) => {
                this._detectedOs = os;
                this.requestUpdate();
                return os;
            });
        }
        const primary = this._detectedOs ? targets.find((t) => t.os === this._detectedOs) : undefined;
        const secondary = targets.filter((t) => t !== primary);
        return html`
            <section class="marketing-download" tabindex="-1" data-cosmic-chapter data-cosmic-hue="210" data-cosmic-label=${this._t('dl_title')}>
                <h2 class="marketing-download-title">${this._t('dl_title')}</h2>
                <p class="marketing-download-subtitle">${this._t('dl_subtitle')}</p>
                ${primary ? html`
                    <div class="marketing-download-actions">
                        <a class="marketing-download-link btn primary" href=${primary.url} download>
                            ${this._t('dl_action')} — ${this._t(`dl_os_${primary.os}`)}
                        </a>
                    </div>
                    ${this._installCommand(primary)}
                ` : html``}
                <div class="marketing-download-other">
                    <span class="marketing-download-other-label">${this._t('dl_other')}</span>
                    <div class="marketing-download-other-grid">
                        ${secondary.map((target) => html`
                                <a class="marketing-download-link btn secondary" href=${target.url} download>
                                    ${this._t(`dl_os_${target.os}`)}
                                </a>
                            `,
                        )}
                    </div>
                    ${secondary.map((target) => this._installCommand(target))}
                </div>
                <div class="marketing-download-quickstart">
                    <h3 class="marketing-download-quickstart-title">${this._t('dl_quickstart_title')}</h3>
                    <ol class="marketing-download-quickstart-list">
                        ${['dl_step1', 'dl_step2', 'dl_step3'].map((key) => html`<li>${this._t(key)}</li>`)}
                    </ol>
                </div>
            </section>
        `;
    }

    protected _renderIndustries() {
        const title = this._t('industries');
        return html`
            <section class="marketing-industries" data-cosmic-chapter data-cosmic-hue="205" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <div class="marketing-industry-links">
                    ${solutionLinks(this, this._localeSel.value, (this.constructor as typeof ProductLandingPage).productKey).map(({ href, title, description }) => html`
                        <a class="glass-medium glass-interactive" href=${href}>
                            <strong>${title}</strong>${description}
                        </a>
                    `)}
                </div>
            </section>
        `;
    }

    _renderGallery() {
        const galleryImages = (this.constructor as typeof ProductLandingPage).galleryImages;
        if (galleryImages.length === 0) {
            return html``;
        }
        return this._renderGalleryImages(this._t('gallery_section_label'), galleryImages.map(({ src, altKey }) => ({
            src, alt: this._t(altKey),
        })));
    }

    protected _renderGalleryImages(label: string, images: { src: string; alt: string }[]) {
        return html`
            <section class="marketing-gallery" aria-label=${label} data-cosmic-chapter data-cosmic-hue="216" data-cosmic-label=${label}>
                <div class="marketing-gallery-grid">
                    ${images.map((galleryImage) => html`
                            <div class="marketing-hero-shot">
                                <img
                                    src=${galleryImage.src}
                                    alt=${galleryImage.alt}
                                    width="1200"
                                    height="673"
                                    loading="lazy"
                                    decoding="async"
                                />
                            </div>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderFeatures() {
        return this._renderFeatureCards(this._t('hero_badge'), [
            { title: this._t('f1_title'), description: this._t('f1_desc') },
            { title: this._t('f2_title'), description: this._t('f2_desc') },
            { title: this._t('f3_title'), description: this._t('f3_desc') },
            { title: this._t('f4_title'), description: this._t('f4_desc') },
        ]);
    }

    protected _renderFeatureCards(label: string, features: { title: string; description: string }[]) {
        return html`
            <section class="marketing-features" data-cosmic-chapter data-cosmic-hue="222" data-cosmic-label=${label}>
                <div class="marketing-features-grid">
                    ${features.map(({ title, description }) => html`
                            <div class="marketing-feature-card glass-medium">
                                <h3 class="marketing-feature-title">${title}</h3>
                                <p class="marketing-feature-description">${description}</p>
                            </div>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderSteps() {
        const steps = [
            { title: this._t('s1_h'), description: this._t('s1_p') },
            { title: this._t('s2_h'), description: this._t('s2_p') },
            { title: this._t('s3_h'), description: this._t('s3_p') },
            { title: this._t('s4_h'), description: this._t('s4_p') },
        ];
        return html`
            <section class="marketing-steps" data-cosmic-chapter data-cosmic-hue="235" data-cosmic-label=${this._t('how_title')}>
                <div class="marketing-steps-container">
                    <h2 class="marketing-steps-title">${this._t('how_title')}</h2>
                    <div class="marketing-steps-grid">
                        ${steps.map(({ title, description }, index) => html`
                                <div class="marketing-step-item">
                                    <div class="marketing-step-number">${index + 1}</div>
                                    <div class="marketing-step-content">
                                        <h3>${title}</h3>
                                        <p>${description}</p>
                                    </div>
                                </div>
                            `,
                        )}
                    </div>
                </div>
            </section>
        `;
    }

    _renderBenefits() {
        return html`
            <section class="marketing-benefits" data-cosmic-chapter data-cosmic-hue="252" data-cosmic-label=${this._t('benefits_title')}>
                <div class="marketing-benefits-container">
                    <h2 class="marketing-benefits-title">${this._t('benefits_title')}</h2>
                    <div class="marketing-benefits-grid">
                        ${[1, 2, 3, 4, 5, 6].map((index) => html`
                                <div class="marketing-benefit-item">
                                    <div class="marketing-benefit-marker" aria-hidden="true"></div>
                                    <div class="marketing-benefit-content">
                                        <h3>${this._t(`b${index}_h`)}</h3>
                                        <p>${this._t(`b${index}_p`)}</p>
                                    </div>
                                </div>
                            `,
                        )}
                    </div>
                </div>
            </section>
        `;
    }

    _renderUseCases() {
        const cases = [this._t('uc1'), this._t('uc2'), this._t('uc3'), this._t('uc4'), this._t('uc5'), this._t('uc6')];
        return html`
            <section class="marketing-use-cases" data-cosmic-chapter data-cosmic-hue="205" data-cosmic-label=${this._t('use_cases_title')}>
                <h2 class="marketing-use-cases-title">${this._t('use_cases_title')}</h2>
                <div class="marketing-use-cases-grid">
                    ${cases.map((text, index) => html`
                            <div class="marketing-use-case-item">
                                <span class="marketing-use-case-num">${index + 1}</span>
                                <span class="marketing-use-case-text">${text}</span>
                            </div>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    protected _faqItems() {
        return Array.from({ length: (this.constructor as typeof ProductLandingPage).faqCount }, (_, i) => ({
            question: this._t(`faq${i + 1}_q`),
            answer: this._t(`faq${i + 1}_a`),
        }));
    }

    _renderFaq(title = this._t('faq_title')) {
        return html`
            <section class="marketing-faq" data-cosmic-chapter data-cosmic-hue="198" data-cosmic-label=${title}>
                <h2 class="marketing-faq-title">${title}</h2>
                <div class="marketing-faq-list">
                    ${this._faqItems().map(({ question, answer }) => html`
                            <details class="disclosure-row">
                                <summary>${question}</summary>
                                <p class="marketing-faq-answer">${answer}</p>
                            </details>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    protected _guideHref(index: 1 | 2) {
        return resolveDocumentationHref('/documentation/scenarios/' + this._t(`guide${index}_path`) + '/', { locale: this._localeSel.value });
    }

    _renderCta(action = this._t('cta_button'), back = { href: this._localeSel.value === 'en' ? '/en' : '/', title: this._t('back_home') }) {
        return html`
            <section class="marketing-cta" data-cosmic-chapter data-cosmic-hue="186" data-cosmic-label=${this._t('cta_title')}>
                <h2 class="marketing-cta-title">${this._t('cta_title')}</h2>
                <p class="marketing-cta-subtitle">${this._t('cta_subtitle')}</p>
                <platform-button variant="primary" @click=${this._handleProductCtaClick}>
                    ${action}
                </platform-button>
                <nav class="product-guides" aria-labelledby="product-guides-title">
                    <h3 id="product-guides-title">${this.t('guides_title', {}, 'frontend_products')}</h3>
                    ${([1, 2] as const).map(index => html`
                        <a href=${this._guideHref(index)}>${this._t(`guide${index}_title`)}<span aria-hidden="true">→</span></a>
                    `)}
                </nav>
                <a href=${back.href} class="marketing-back-link">${back.title}</a>
            </section>
        `;
    }

    _renderSection(sectionKey: ProductLandingSection) {
        switch (sectionKey) {
            case 'hero':
                return this._renderHero();
            case 'download':
                return this._renderDownload();
            case 'gallery':
                return this._renderGallery();
            case 'features':
                return this._renderFeatures();
            case 'steps':
                return this._renderSteps();
            case 'benefits':
                return this._renderBenefits();
            case 'use-cases':
                return this._renderUseCases();
            case 'faq':
                return this._renderFaq();
            case 'cta':
                return this._renderCta();
            default:
                throw new Error(`${this.tagName.toLowerCase()}: unknown section ${sectionKey}`);
        }
    }

    protected _renderSections(): TemplateResult[] {
        const sections = (this.constructor as typeof ProductLandingPage).sections;
        if (!sections.length) {
            throw new Error(`${this.tagName.toLowerCase()}: sections are required`);
        }
        return sections.map((section) => this._renderSection(section));
    }

    override render(): TemplateResult {
        return html`
            <cosmic-scope class="marketing-page-container" ?reading=${(this.constructor as typeof ProductLandingPage).reading}>
                <landing-header></landing-header>
                ${this._renderSections()}
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}
