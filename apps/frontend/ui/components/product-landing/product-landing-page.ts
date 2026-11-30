/**
 * Базовая страница продуктового лендинга — core Design System.
 */
import { html } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { buildServiceEntryUrl } from '@platform/lib/utils/build-service-entry-url.js';
import { marketingProductPageStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import '@platform/lib/components/platform-button.js';
import '../landing/landing-header.js';
import '../landing/landing-footer.js';
import '../cosmic/cosmic-scope.js';
import '../cosmic/scramble-text.js';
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
}

export interface ProductLandingHeroImage {
    kind: 'static' | 'locale';
    value: string | ((locale: 'ru' | 'en') => string);
}

export interface ProductLandingGalleryImage {
    src: string;
    altKey: string;
}

export type ProductLandingServiceEntry = 'flows' | 'crm' | 'sync' | 'documents' | 'frontend' | 'geo' | 'wiki' | 'shop' | 'worktracker' | 'stock';
export type ProductLandingAccent = 'accent' | 'success' | 'accent-secondary';

export class ProductLandingPage extends PlatformPage {
    static i18nNamespace = 'frontend_products';
    static productKey: string = '';
    static sections: ProductLandingSection[] = [];
    static serviceEntry: ProductLandingServiceEntry = 'flows';
    static productAccent: ProductLandingAccent = 'accent';
    static faqCount: number = 3;
    static stepCount = 3;
    static heroImage: ProductLandingHeroImage = { kind: 'static', value: '' };
    static galleryImages: ProductLandingGalleryImage[] = [];
    static downloadTargets: ProductLandingDownloadTarget[] = [];

    static override styles: CSSResultGroup = [PlatformPage.styles, ...marketingProductPageStyles];

    constructor() {
        super();
        this._authStatusSel = this.select((s) => s.auth.status);
        this._localeSel = this.select((s) => s.i18n.locale);
        new PublicDocumentMetaSyncController(this, () => this._syncProductDocumentMeta());
    }
    private _authStatusSel: SelectController<AuthStatus>;
    private _localeSel: SelectController<string>;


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

    _resolveHeroImageSrc() {
        const heroImage = (this.constructor as typeof ProductLandingPage).heroImage;
        const locale = this._localeSel.value;
        if (locale !== 'ru' && locale !== 'en') {
            throw new Error(`${this.tagName.toLowerCase()}: i18n.locale must be ru or en`);
        }
        if (heroImage.kind === 'locale') {
            if (typeof heroImage.value !== 'function') {
                throw new Error(`${this.tagName.toLowerCase()}: locale hero image requires resolver function`);
            }
            return heroImage.value(locale);
        }
        if (typeof heroImage.value !== 'string' || !heroImage.value) {
            throw new Error(`${this.tagName.toLowerCase()}: static hero image src is required`);
        }
        return heroImage.value;
    }

    _syncProductDocumentMeta() {
        if (typeof window === 'undefined') return;
        const productKey = (this.constructor as typeof ProductLandingPage).productKey;
        if (!productKey) {
            throw new Error(`${this.tagName.toLowerCase()}: productKey is required`);
        }
        const origin = window.location.origin;
        const brand = getPlatformBrandBootstrap();
        const platformSuffix = brand ? ` | ${brand.platformName}` : '';
        applyPublicDocumentMeta({
            title: `${this._t('meta_title')}${platformSuffix}`,
            description: this._t('meta_description'),
            canonicalUrl: `${origin}/products/${productKey}`,
            ogImageUrl: `${origin}/static/frontend/assets/images/main_img.png`,
        });
    }

    _handleProductCtaClick = () => {
        const serviceEntry = (this.constructor as typeof ProductLandingPage).serviceEntry;
        if (this._authStatusSel.value === 'authenticated') {
            window.location.href = buildServiceEntryUrl(serviceEntry);
            return;
        }
        this.openModal('auth.login', { returnPath: buildServiceEntryUrl(serviceEntry) });
    };

    _renderHero() {
        const heroSrc = this._resolveHeroImageSrc();
        return html`
            <section class="marketing-hero" data-cosmic-chapter data-cosmic-hue="196" data-cosmic-label=${this._t('hero_badge')}>
                <span class="marketing-hero-badge">${this._t('hero_badge')}</span>
                <h1 class="marketing-hero-title"><scramble-text .text=${this._t('hero_title')}></scramble-text></h1>
                <div class="marketing-hero-shot">
                    <img
                        src=${heroSrc}
                        alt=${this._t('hero_visual_alt')}
                        width="1200"
                        height="675"
                        loading="eager"
                        decoding="async"
                    />
                </div>
                <p class="marketing-hero-description">${this._t('hero_description')}</p>
                <div class="marketing-hero-cta">
                    <platform-button variant="primary" @click=${this._handleProductCtaClick}>
                        ${this._t('cta_try')}
                    </platform-button>
                </div>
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
            <section class="marketing-download" data-cosmic-chapter data-cosmic-hue="210" data-cosmic-label=${this._t('dl_title')}>
                <h2 class="marketing-download-title">${this._t('dl_title')}</h2>
                <p class="marketing-download-subtitle">${this._t('dl_subtitle')}</p>
                ${primary ? html`
                    <div class="marketing-download-actions">
                        <a class="marketing-download-link marketing-download-link--primary" href=${primary.url} download>
                            ${this._t('dl_action')} — ${this._t(`dl_os_${primary.os}`)}
                        </a>
                    </div>
                ` : html``}
                <div class="marketing-download-other">
                    <span class="marketing-download-other-label">${this._t('dl_other')}</span>
                    <div class="marketing-download-other-grid">
                        ${secondary.map((target) => html`
                                <a class="marketing-download-link marketing-download-link--secondary" href=${target.url} download>
                                    ${this._t(`dl_os_${target.os}`)}
                                </a>
                            `,
                        )}
                    </div>
                </div>
                <div class="marketing-download-quickstart">
                    <h3 class="marketing-download-quickstart-title">${this._t('dl_quickstart_title')}</h3>
                    <ol class="marketing-download-quickstart-list">
                        ${Array.from({ length: (this.constructor as typeof ProductLandingPage).stepCount }, (_, i) => i + 1).map((index) => html`<li>${this._t(`dl_step${index}`)}</li>`)}
                    </ol>
                </div>
            </section>
        `;
    }

    _renderGallery() {
        const galleryImages = (this.constructor as typeof ProductLandingPage).galleryImages;
        if (galleryImages.length === 0) {
            return html``;
        }
        return html`
            <section class="marketing-gallery" aria-label=${this._t('gallery_section_label')} data-cosmic-chapter data-cosmic-hue="216" data-cosmic-label=${this._t('gallery_section_label')}>
                <div class="marketing-gallery-grid">
                    ${galleryImages.map((galleryImage) => html`
                            <div class="marketing-hero-shot">
                                <img
                                    src=${galleryImage.src}
                                    alt=${this._t(galleryImage.altKey)}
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
        return html`
            <section class="marketing-features" data-cosmic-chapter data-cosmic-hue="222" data-cosmic-label=${this._t('hero_badge')}>
                <div class="marketing-features-grid">
                    ${[1, 2, 3, 4].map((index) => html`
                            <div class="marketing-feature-card glass-medium glass-interactive">
                                <h3 class="marketing-feature-title">${this._t(`f${index}_title`)}</h3>
                                <p class="marketing-feature-description">${this._t(`f${index}_desc`)}</p>
                            </div>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderSteps() {
        return html`
            <section class="marketing-steps" data-cosmic-chapter data-cosmic-hue="235" data-cosmic-label=${this._t('how_title')}>
                <div class="marketing-steps-container">
                    <h2 class="marketing-steps-title">${this._t('how_title')}</h2>
                    <div class="marketing-steps-grid">
                        ${[1, 2, 3, 4].map((index) => html`
                                <div class="marketing-step-item">
                                    <div class="marketing-step-number">${index}</div>
                                    <div class="marketing-step-content">
                                        <h3>${this._t(`s${index}_h`)}</h3>
                                        <p>${this._t(`s${index}_p`)}</p>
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
        return html`
            <section class="marketing-use-cases" data-cosmic-chapter data-cosmic-hue="205" data-cosmic-label=${this._t('use_cases_title')}>
                <h2 class="marketing-use-cases-title">${this._t('use_cases_title')}</h2>
                <div class="marketing-use-cases-grid">
                    ${[1, 2, 3, 4, 5, 6].map((index) => html`
                            <div class="marketing-use-case-item">
                                <span class="marketing-use-case-num">${index}</span>
                                <span class="marketing-use-case-text">${this._t(`uc${index}`)}</span>
                            </div>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderFaq() {
        return html`
            <section class="marketing-faq" data-cosmic-chapter data-cosmic-hue="198" data-cosmic-label=${this._t('faq_title')}>
                <h2 class="marketing-faq-title">${this._t('faq_title')}</h2>
                <div class="marketing-faq-list">
                    ${Array.from({ length: (this.constructor as typeof ProductLandingPage).faqCount }, (_, i) => i + 1).map((index) => html`
                            <details class="marketing-faq-item">
                                <summary>${this._t(`faq${index}_q`)}</summary>
                                <p class="marketing-faq-answer">${this._t(`faq${index}_a`)}</p>
                            </details>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderCta() {
        return html`
            <section class="marketing-cta" data-cosmic-chapter data-cosmic-hue="186" data-cosmic-label=${this._t('cta_title')}>
                <h2 class="marketing-cta-title">${this._t('cta_title')}</h2>
                <p class="marketing-cta-subtitle">${this._t('cta_subtitle')}</p>
                <platform-button variant="primary" @click=${this._handleProductCtaClick}>
                    ${this._t('cta_button')}
                </platform-button>
                <a href="/" class="marketing-back-link">${this._t('back_home')}</a>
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

    override render(): TemplateResult {
        const sections = (this.constructor as typeof ProductLandingPage).sections;
        if (!sections.length) {
            throw new Error(`${this.tagName.toLowerCase()}: sections are required`);
        }
        return html`
            <cosmic-scope class="marketing-page-container">
                <landing-header></landing-header>
                ${sections.map((sectionKey) => this._renderSection(sectionKey))}
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}
