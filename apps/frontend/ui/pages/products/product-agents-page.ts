/**
 * Страница продукта Agents — AI Studio. Кастомный cinematic-лендинг:
 * hero с двумя равными CTA, память агента как граф знаний (нарратив +
 * пин-траверс кадров), canvas-возможности, сценарная матрица без имён
 * конкурентов, далее канонические секции базового лендинга.
 */
import { html, css } from 'lit';
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import { marketingIndustryStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { cosmicUiStyles, cosmicPinStyles } from '@platform/lib/styles/shared/cosmic-marketing.styles.js';
import { CosmicScope } from '../../components/cosmic/cosmic-scope.js';
import {
    landFlowsEditorUrl,
    landFlowsCodeEditorUrl,
    landFlowsMemoryGraphUrl,
    landFlowsMemoryFeedUrl,
    landFlowsMemoryEntityUrl,
} from '../../_helpers/land-product-images.js';
import type { ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import type { CSSResultGroup, TemplateResult, PropertyValues } from 'lit';

type MatrixCellValue = 'yes' | 'partly' | 'no';

interface MatrixRow {
    labelKey: string;
    cells: [MatrixCellValue, MatrixCellValue, MatrixCellValue, MatrixCellValue];
}

const MATRIX_ROWS: MatrixRow[] = [
    { labelKey: 'm1', cells: ['yes', 'no', 'no', 'partly'] },
    { labelKey: 'm2', cells: ['yes', 'no', 'no', 'partly'] },
    { labelKey: 'm3', cells: ['yes', 'no', 'partly', 'partly'] },
    { labelKey: 'm4', cells: ['yes', 'partly', 'partly', 'yes'] },
    { labelKey: 'm5', cells: ['yes', 'partly', 'partly', 'yes'] },
    { labelKey: 'm6', cells: ['yes', 'no', 'partly', 'yes'] },
    { labelKey: 'm7', cells: ['yes', 'partly', 'partly', 'no'] },
];

export class ProductAgentsPage extends ProductLandingPage {
    static override productKey: string = 'agents';
    static override serviceEntry: ProductLandingServiceEntry = 'flows';
    static override productAccent: ProductLandingAccent = 'accent';
    static override faqCount: number = 4;

    static override styles: CSSResultGroup = [
        ProductLandingPage.styles,
        marketingIndustryStyles,
        cosmicUiStyles,
        cosmicPinStyles,
        css`
            section {
                position: relative;
                scroll-margin-top: 88px;
            }

            /* ---------- hero ---------- */

            .agents-hero {
                max-width: var(--marketing-content-max-width);
                margin: 0 auto;
                padding: calc(var(--space-16) + var(--space-8)) var(--marketing-section-padding-x) var(--space-12);
                text-align: center;
            }

            .agents-hero-badge {
                display: inline-block;
                padding: var(--space-2) var(--space-5);
                background: var(--marketing-product-accent-subtle);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-full);
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.12em;
                text-transform: uppercase;
                color: var(--marketing-product-accent);
                margin-bottom: var(--space-8);
            }

            .agents-hero-title {
                font-family: var(--font-display);
                font-size: var(--marketing-cosmic-headline-size);
                font-weight: 400;
                line-height: 1.02;
                letter-spacing: -0.01em;
                text-transform: uppercase;
                margin: 0 0 var(--space-6);
                background: var(--marketing-hero-title-gradient);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
                background-clip: text;
            }

            .agents-hero-description {
                font-size: var(--text-lg);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
                max-width: 46rem;
                margin: 0 auto var(--space-10);
            }

            .agents-hero-cta {
                display: flex;
                justify-content: center;
                align-items: center;
                gap: var(--space-4);
                flex-wrap: wrap;
                margin-bottom: var(--space-12);
            }

            .agents-hero-shot {
                max-width: 68rem;
                margin: 0 auto;
                border-radius: var(--marketing-shot-radius);
                overflow: hidden;
                border: 1px solid var(--marketing-shot-border);
                box-shadow:
                    var(--marketing-shot-shadow),
                    0 0 6rem color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, transparent);
            }

            .agents-hero-shot img {
                width: 100%;
                height: auto;
                display: block;
            }

            /* ---------- showcase ---------- */

            .agents-showcase {
                max-width: var(--marketing-content-max-width);
                margin: 0 auto;
                padding: var(--space-16) var(--marketing-section-padding-x);
            }

            .agents-kicker {
                display: block;
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.14em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-cyan);
                margin-bottom: var(--space-4);
            }

            .agents-showcase-title {
                font-family: var(--font-display);
                font-size: clamp(1.9rem, 4vw, 3rem);
                font-weight: 400;
                line-height: 1.08;
                letter-spacing: -0.01em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-text);
                margin: 0 0 var(--space-5);
                max-width: 56rem;
            }

            .agents-showcase-desc {
                font-size: var(--text-lg);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
                max-width: 44rem;
                margin: 0 0 var(--space-10);
            }

            .agents-showcase--center .agents-showcase-title,
            .agents-showcase--center .agents-showcase-desc {
                margin-left: auto;
                margin-right: auto;
                text-align: center;
            }

            .agents-showcase--center .agents-kicker {
                text-align: center;
            }

            .agents-shot {
                border-radius: var(--marketing-shot-radius);
                overflow: hidden;
                border: 1px solid var(--marketing-shot-border);
                box-shadow:
                    var(--marketing-shot-shadow),
                    0 0 5rem color-mix(in srgb, var(--marketing-cosmic-violet) 16%, transparent);
                margin: 0 0 var(--space-10);
            }

            .agents-shot img {
                width: 100%;
                height: auto;
                display: block;
            }

            .agents-bullets {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-6) var(--space-8);
                margin: 0;
                padding: 0;
                list-style: none;
            }

            .agents-bullet {
                border-top: 1px solid var(--marketing-cosmic-line);
                padding-top: var(--space-4);
                display: grid;
                gap: var(--space-2);
            }

            .agents-bullet-num {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.12em;
                color: var(--marketing-cosmic-cyan);
            }

            .agents-bullet-text {
                font-size: var(--text-base);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
                margin: 0;
            }

            /* ---------- split (canvas) ---------- */

            .agents-split {
                display: grid;
                grid-template-columns: minmax(0, 5fr) minmax(0, 7fr);
                gap: var(--space-10);
                align-items: start;
            }

            .agents-split .agents-bullets {
                grid-template-columns: 1fr;
            }

            .agents-split .agents-shot {
                margin-bottom: 0;
                position: sticky;
                top: 96px;
            }

            /* ---------- filmstrip (pin) ---------- */

            .agents-pin-wrap {
                display: flex;
                flex-direction: column;
                justify-content: center;
                gap: clamp(16px, 3vh, 32px);
                box-sizing: border-box;
                padding: clamp(40px, 6vh, 64px) 0 clamp(16px, 3vh, 32px);
            }

            .agents-pin-head {
                padding: 0 var(--marketing-section-padding-x);
                max-width: var(--marketing-content-max-width);
                margin: 0 auto;
                width: 100%;
                box-sizing: border-box;
            }

            .agents-filmstrip {
                display: flex;
                align-items: stretch;
                gap: clamp(16px, 2.5vw, 32px);
                padding: 0 clamp(20px, 8vw, 120px);
                box-sizing: border-box;
                width: max-content;
                will-change: transform;
            }

            @media (prefers-reduced-motion: no-preference) {
                .agents-filmstrip {
                    transform: translate3d(
                        min(0px, calc(var(--cosmic-section-t, 0) * (100vw - 100%))),
                        0,
                        0
                    );
                }
            }

            .agents-film {
                flex: 0 0 min(52rem, 76vw);
                margin: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }

            .agents-film-frame {
                border-radius: var(--marketing-shot-radius);
                overflow: hidden;
                border: 1px solid var(--marketing-shot-border);
                box-shadow:
                    var(--marketing-shot-shadow),
                    0 0 4rem color-mix(in srgb, var(--marketing-cosmic-violet) 18%, transparent);
            }

            .agents-film-frame img {
                width: 100%;
                height: auto;
                display: block;
            }

            .agents-film-caption {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.1em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
                padding-left: var(--space-1);
            }

            /* ---------- matrix ---------- */

            .agents-matrix-wrap {
                overflow-x: auto;
                border-radius: var(--radius-xl);
                border: 1px solid var(--marketing-cosmic-panel-border);
                background: var(--marketing-cosmic-panel-bg);
                box-shadow: var(--marketing-cosmic-panel-shadow);
            }

            .agents-matrix {
                display: grid;
                grid-template-columns: minmax(15rem, 1.7fr) repeat(4, minmax(8.5rem, 1fr));
                min-width: 56rem;
            }

            .agents-matrix-cell {
                padding: var(--space-4) var(--space-5);
                border-top: 1px solid var(--marketing-cosmic-line);
                display: flex;
                align-items: center;
                font-size: var(--text-sm);
                line-height: 1.45;
                color: var(--text-secondary);
            }

            .agents-matrix-cell--head {
                border-top: 0;
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.1em;
                text-transform: uppercase;
                color: var(--marketing-cosmic-label);
                padding-top: var(--space-5);
                padding-bottom: var(--space-5);
            }

            .agents-matrix-cell--label {
                color: var(--marketing-cosmic-text);
                font-weight: 500;
            }

            .agents-matrix-cell--studio {
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 5%, transparent);
                border-left: 1px solid color-mix(in srgb, var(--marketing-cosmic-cyan) 28%, transparent);
                border-right: 1px solid color-mix(in srgb, var(--marketing-cosmic-cyan) 28%, transparent);
            }

            .agents-matrix-cell--studio-head {
                color: var(--marketing-cosmic-cyan);
            }

            .agents-matrix-pill {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-1) var(--space-3);
                border-radius: var(--radius-full);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.02em;
                white-space: nowrap;
            }

            .agents-matrix-pill--yes {
                background: color-mix(in srgb, var(--marketing-cosmic-cyan) 14%, transparent);
                color: var(--marketing-cosmic-cyan);
                border: 1px solid color-mix(in srgb, var(--marketing-cosmic-cyan) 35%, transparent);
            }

            .agents-matrix-pill--partly {
                background: color-mix(in srgb, var(--marketing-cosmic-violet) 12%, transparent);
                color: var(--marketing-cosmic-violet);
                border: 1px solid color-mix(in srgb, var(--marketing-cosmic-violet) 32%, transparent);
            }

            .agents-matrix-pill--no {
                color: var(--marketing-cosmic-label);
                border: 1px solid var(--marketing-cosmic-line);
            }

            .agents-matrix-note {
                margin: var(--space-4) 0 0;
                font-size: var(--text-xs);
                line-height: 1.55;
                color: var(--marketing-cosmic-label);
                max-width: 44rem;
            }

            /* ---------- features x6 ---------- */

            .agents-features-grid {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-5);
            }

            .agents-feature-card {
                padding: var(--space-6);
                border-radius: var(--radius-xl);
                border: 1px solid var(--marketing-cosmic-panel-border);
                background: var(--marketing-cosmic-panel-bg);
                display: grid;
                gap: var(--space-3);
                align-content: start;
                transition:
                    border-color var(--motion-duration-enter) var(--motion-ease-decelerate),
                    transform var(--motion-duration-enter) var(--motion-ease-decelerate);
            }

            .agents-feature-card:hover {
                border-color: color-mix(in srgb, var(--marketing-cosmic-cyan) 40%, transparent);
                transform: translateY(-2px);
            }

            .agents-feature-num {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                font-weight: 600;
                letter-spacing: 0.12em;
                color: var(--marketing-cosmic-cyan);
            }

            .agents-feature-title {
                margin: 0;
                font-size: var(--text-lg);
                font-weight: 600;
                color: var(--marketing-cosmic-text);
            }

            .agents-feature-desc {
                margin: 0;
                font-size: var(--text-sm);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
            }

            /* ---------- responsive ---------- */

            @media (max-width: 900px) {
                .agents-split {
                    grid-template-columns: 1fr;
                }

                .agents-split .agents-shot {
                    position: static;
                }

                .agents-features-grid {
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                }
            }

            /* Reduced motion: пин выключен — лента становится вертикальным
               стеком, иначе кадры 2790px недоступны в секции без скролла. */
            @media (prefers-reduced-motion: reduce) {
                .agents-pin-wrap {
                    gap: var(--space-6);
                    padding: var(--space-12) 0;
                }

                .agents-filmstrip {
                    flex-direction: column;
                    align-items: center;
                    gap: var(--space-8);
                    width: 100%;
                    padding: 0 var(--space-5);
                    box-sizing: border-box;
                    transform: none !important;
                }

                .agents-film {
                    flex: none;
                    width: min(52rem, 100%);
                }
            }

            /* Нижние секции поверх WebGL-сцены: стеклянные панели,
               чтобы текст не тонул в объектах сцены. */
            .marketing-step-item,
            .marketing-benefit-item {
                background: color-mix(in srgb, var(--marketing-cosmic-bg) 58%, transparent);
                border: 1px solid var(--marketing-cosmic-line);
                border-radius: var(--radius-lg);
                padding: var(--space-5);
                backdrop-filter: blur(10px);
                -webkit-backdrop-filter: blur(10px);
            }

            /* Финальный CTA — каноничный жест главного лендинга: гигантское
               blur-пятно акцента глушит сцену, текст инвертируется в тёмный. */
            .marketing-cta {
                position: relative;
                /* Кнопка на cyan-вуали — инверсия в тёмную для контраста. */
            }

            .marketing-cta::before {
                content: '';
                position: absolute;
                width: min(1400px, 160vw);
                height: 900px;
                border-radius: 50%;
                background: color-mix(in srgb, var(--accent) 68%, transparent);
                filter: blur(150px);
                top: 50%;
                left: 50%;
                transform: translate(-50%, -50%);
                pointer-events: none;
            }

            .marketing-cta > * {
                position: relative;
                z-index: 1;
            }

            .marketing-cta .marketing-cta-title {
                color: var(--marketing-cosmic-bg);
            }

            .marketing-cta .marketing-cta-subtitle {
                color: color-mix(in srgb, var(--marketing-cosmic-bg) 76%, transparent);
            }

            .marketing-cta .marketing-back-link {
                color: color-mix(in srgb, var(--marketing-cosmic-bg) 68%, transparent);
            }

            .marketing-cta .marketing-back-link:hover {
                color: var(--marketing-cosmic-bg);
            }

            @media (max-width: 640px) {
                .agents-matrix {
                    min-width: 42rem;
                    grid-template-columns: minmax(11rem, 1.5fr) repeat(4, minmax(6.5rem, 1fr));
                }

                .agents-matrix-cell {
                    padding: var(--space-3) var(--space-3);
                }

                .agents-bullets {
                    grid-template-columns: 1fr;
                }

                .agents-features-grid {
                    grid-template-columns: 1fr;
                }

                .agents-hero {
                    padding: var(--space-8) var(--island-page-inset);
                    background: linear-gradient(transparent, color-mix(in srgb, var(--marketing-cosmic-bg) 78%, transparent) 30%, transparent);
                }
                .agents-hero-badge {
                    margin-bottom: var(--space-5);
                    padding-inline: var(--space-3);
                    text-wrap: balance;
                }
                .agents-hero-title {
                    font-size: clamp(1.75rem, 8vw, 2.75rem);
                    text-wrap: balance;
                    line-height: 1.1;
                    margin-bottom: var(--space-4);
                }
                .agents-hero-description {
                    font-size: var(--text-base);
                    line-height: var(--leading-normal);
                    text-wrap: pretty;
                    color: var(--marketing-cosmic-text);
                    margin-bottom: var(--space-5);
                }
                .agents-hero-cta {
                    gap: var(--space-2);
                    flex-direction: column;
                    align-items: center;
                }
            }
        `,
    ];

    private _revealObserver: IntersectionObserver | null = null;

    override firstUpdated(changedProps: PropertyValues<this>): void {
        super.firstUpdated(changedProps);
        this._setupReveal();
    }

    override disconnectedCallback(): void {
        if (this._revealObserver !== null) {
            this._revealObserver.disconnect();
            this._revealObserver = null;
        }
        super.disconnectedCallback();
    }

    /** Reveal-вход секций: IntersectionObserver ставит .inview; при
     * reduced-motion контент виден сразу (медиа-правило в cosmicUiStyles). */
    private _setupReveal(): void {
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            return;
        }
        const elements = this.renderRoot.querySelectorAll('[data-cosmic-reveal]');
        this._revealObserver = new IntersectionObserver(
            (entries) => {
                for (const entry of entries) {
                    if (!entry.isIntersecting) {
                        continue;
                    }
                    entry.target.classList.add('inview');
                    this._revealObserver?.unobserve(entry.target);
                }
            },
            { rootMargin: '0px 0px -6% 0px', threshold: 0.08 },
        );
        elements.forEach((el) => this._revealObserver?.observe(el));
    }

    private _handleTourClick = (): void => {
        const root = this.shadowRoot;
        if (!root) {
            throw new Error('product-agents-page: shadowRoot missing');
        }
        const target = root.getElementById('memory');
        if (!(target instanceof HTMLElement)) {
            throw new Error('product-agents-page: #memory section missing');
        }
        const scope = root.querySelector('cosmic-scope');
        if (scope instanceof CosmicScope) {
            scope.scrollToSection(target);
            return;
        }
        throw new Error('product-agents-page: <cosmic-scope> missing');
    };

    private _renderAgentsHero(): TemplateResult {
        return html`
            <section class="agents-hero" data-cosmic-chapter data-cosmic-hue="196" data-cosmic-label=${this._t('hero_badge')}>
                <span class="agents-hero-badge">${this._t('hero_badge')}</span>
                <h1 class="agents-hero-title"><scramble-text .text=${this._t('hero_title')}></scramble-text></h1>
                <p class="agents-hero-description">${this._t('hero_description')}</p>
                <div class="agents-hero-cta">
                    <platform-button variant="primary" @click=${this._handleProductCtaClick}>
                        ${this._t('cta_try')}
                    </platform-button>
                    <platform-button variant="secondary" @click=${this._handleTourClick}>
                        ${this._t('cta_tour')}
                    </platform-button>
                </div>
                <div class="agents-hero-shot" data-cosmic-reveal>
                    <img
                        src=${landFlowsEditorUrl}
                        alt=${this._t('hero_visual_alt')}
                        width="1440"
                        height="900"
                        loading="eager"
                        decoding="async"
                    />
                </div>
            </section>
        `;
    }

    private _renderMemoryShowcase(): TemplateResult {
        return html`
            <section id="memory" class="agents-showcase agents-showcase--center" data-cosmic-chapter data-cosmic-hue="262" data-cosmic-label=${this._t('mem_kicker')}>
                <span class="agents-kicker" data-cosmic-reveal>${this._t('mem_kicker')}</span>
                <h2 class="agents-showcase-title" data-cosmic-reveal style="--cosmic-reveal-delay: 60ms">${this._t('mem_title')}</h2>
                <p class="agents-showcase-desc" data-cosmic-reveal style="--cosmic-reveal-delay: 120ms">${this._t('mem_desc')}</p>
                <ul class="agents-bullets" style="margin-bottom: var(--space-10)">
                    ${[1, 2, 3, 4].map((index) => html`
                        <li class="agents-bullet" data-cosmic-reveal style=${`--cosmic-reveal-delay: ${index * 70}ms`}>
                            <span class="agents-bullet-num">0${index}</span>
                            <p class="agents-bullet-text">${this._t(`mem_p${index}`)}</p>
                        </li>
                    `)}
                </ul>
                <div class="agents-shot" data-cosmic-reveal>
                    <img
                        src=${landFlowsMemoryGraphUrl}
                        alt=${this._t('mem_graph_alt')}
                        width="1440"
                        height="900"
                        loading="lazy"
                        decoding="async"
                    />
                </div>
            </section>
        `;
    }

    /** Пин-траверс: лента кадров памяти едет горизонтально, пока секция прилипла. */
    private _renderMemoryTraverse(): TemplateResult {
        const films = [
            { src: landFlowsMemoryFeedUrl, key: 'mem_feed_alt', captionKey: 'mem_cap_feed' },
            { src: landFlowsMemoryGraphUrl, key: 'mem_graph_alt', captionKey: 'mem_cap_graph' },
            { src: landFlowsMemoryEntityUrl, key: 'mem_entity_alt', captionKey: 'mem_cap_entity' },
        ];
        return html`
            <section data-cosmic-chapter data-cosmic-pin="2" data-cosmic-hue="268" data-cosmic-label=${this._t('mem_kicker')}>
                <div class="agents-pin-wrap">
                    <div class="agents-pin-head">
                        <span class="agents-kicker">${this._t('mem_kicker')}</span>
                    </div>
                    <div class="agents-filmstrip">
                        ${films.map((film) => html`
                            <figure class="agents-film">
                                <div class="agents-film-frame">
                                    <img
                                        src=${film.src}
                                        alt=${this._t(film.key)}
                                        width="1440"
                                        height="900"
                                        loading="lazy"
                                        decoding="async"
                                    />
                                </div>
                                <figcaption class="agents-film-caption">${this._t(film.captionKey)}</figcaption>
                            </figure>
                        `)}
                    </div>
                </div>
            </section>
        `;
    }

    private _renderCanvasShowcase(): TemplateResult {
        return html`
            <section id="canvas" class="agents-showcase" data-cosmic-chapter data-cosmic-hue="215" data-cosmic-label=${this._t('canvas_kicker')}>
                <div class="agents-split">
                    <div>
                        <span class="agents-kicker" data-cosmic-reveal>${this._t('canvas_kicker')}</span>
                        <h2 class="agents-showcase-title" data-cosmic-reveal style="--cosmic-reveal-delay: 60ms">${this._t('canvas_title')}</h2>
                        <p class="agents-showcase-desc" data-cosmic-reveal style="--cosmic-reveal-delay: 120ms">${this._t('canvas_desc')}</p>
                        <ul class="agents-bullets">
                            ${[1, 2, 3, 4].map((index) => html`
                                <li class="agents-bullet" data-cosmic-reveal style=${`--cosmic-reveal-delay: ${index * 70}ms`}>
                                    <span class="agents-bullet-num">0${index}</span>
                                    <p class="agents-bullet-text">${this._t(`canvas_p${index}`)}</p>
                                </li>
                            `)}
                        </ul>
                    </div>
                    <div class="agents-shot" data-cosmic-reveal>
                        <img
                            src=${landFlowsCodeEditorUrl}
                            alt=${this._t('canvas_alt')}
                            width="1440"
                            height="900"
                            loading="lazy"
                            decoding="async"
                        />
                    </div>
                </div>
            </section>
        `;
    }

    private _matrixPill(value: MatrixCellValue): TemplateResult {
        return html`<span class="agents-matrix-pill agents-matrix-pill--${value}">${this._t(`matrix_${value}`)}</span>`;
    }

    private _renderMatrix(): TemplateResult {
        const columnKeys = ['matrix_col_studio', 'matrix_col_bots', 'matrix_col_automation', 'matrix_col_custom'];
        return html`
            <section id="matrix" class="agents-showcase" data-cosmic-chapter data-cosmic-hue="232" data-cosmic-label=${this._t('matrix_title')}>
                <span class="agents-kicker" data-cosmic-reveal>AI Studio</span>
                <h2 class="agents-showcase-title" data-cosmic-reveal style="--cosmic-reveal-delay: 60ms">${this._t('matrix_title')}</h2>
                <p class="agents-showcase-desc" data-cosmic-reveal style="--cosmic-reveal-delay: 120ms">${this._t('matrix_subtitle')}</p>
                <div class="agents-matrix-wrap" data-cosmic-reveal>
                    <div class="agents-matrix" role="table" aria-label=${this._t('matrix_title')}>
                        <div class="agents-matrix-cell agents-matrix-cell--head" role="columnheader"></div>
                        ${columnKeys.map((key, columnIndex) => html`
                            <div
                                class="agents-matrix-cell agents-matrix-cell--head ${columnIndex === 0 ? 'agents-matrix-cell--studio agents-matrix-cell--studio-head' : ''}"
                                role="columnheader"
                            >${this._t(key)}</div>
                        `)}
                        ${MATRIX_ROWS.map((row) => html`
                            <div class="agents-matrix-cell agents-matrix-cell--label" role="rowheader">${this._t(row.labelKey)}</div>
                            ${row.cells.map((cell, columnIndex) => html`
                                <div class="agents-matrix-cell ${columnIndex === 0 ? 'agents-matrix-cell--studio' : ''}" role="cell">
                                    ${this._matrixPill(cell)}
                                </div>
                            `)}
                        `)}
                    </div>
                </div>
                <p class="agents-matrix-note">${this._t('matrix_note')}</p>
            </section>
        `;
    }

    private _renderAgentsFeatures(): TemplateResult {
        return html`
            <section class="agents-showcase agents-showcase--center" data-cosmic-chapter data-cosmic-hue="195" data-cosmic-label=${this._t('features_kicker')}>
                <div class="agents-section-head" data-cosmic-reveal>
                    <p class="agents-kicker">${this._t('features_kicker')}</p>
                    <h2 class="agents-section-title">${this._t('features_title')}</h2>
                </div>
                <div class="agents-features-grid">
                    ${[1, 2, 3, 4, 5, 6].map((index) => html`
                        <div class="agents-feature-card" data-cosmic-reveal style=${`--cosmic-reveal-delay: ${(index % 3) * 70}ms`}>
                            <span class="agents-feature-num">0${index}</span>
                            <h3 class="agents-feature-title">${this._t(`f${index}_title`)}</h3>
                            <p class="agents-feature-desc">${this._t(`f${index}_desc`)}</p>
                        </div>
                    `)}
                </div>
            </section>
        `;
    }

    override render(): TemplateResult {
        return html`
            <cosmic-scope class="marketing-page-container">
                <landing-header></landing-header>
                ${this._renderAgentsHero()}
                ${this._renderIndustries()}
                ${this._renderMemoryShowcase()}
                ${this._renderMemoryTraverse()}
                ${this._renderCanvasShowcase()}
                ${this._renderMatrix()}
                ${this._renderAgentsFeatures()}
                ${this._renderSteps()}
                ${this._renderBenefits()}
                ${this._renderUseCases()}
                ${this._renderFaq()}
                ${this._renderCta()}
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}

customElements.define('product-agents-page', ProductAgentsPage);
