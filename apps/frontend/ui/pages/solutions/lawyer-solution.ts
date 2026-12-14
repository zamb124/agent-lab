import { css, html, type CSSResultGroup } from 'lit';
import { marketingIndustryStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { LAND_IMAGE_BASE } from '../../_helpers/land-product-images.js';
import { LandingDemo } from '../../components/landing/landing-demo.js';
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';

class LawyerSolution extends ProductLandingPage {
    private readonly demo = new LandingDemo(this);

    static override productKey = 'lawyer';
    static override reading = true;
    static override styles: CSSResultGroup = [
        ProductLandingPage.styles,
        marketingIndustryStyles,
        css`
            .marketing-hero {
                display: grid;
                align-content: center;
                justify-items: start;
                text-align: start;
                grid-template-columns: minmax(0, 1fr);
            }

            .marketing-hero-title {
                font-size: clamp(2rem, 9vw, var(--text-display-md));
            }

            .marketing-hero-description {
                margin-inline: 0;
            }

            .marketing-hero figure {
                order: 1;
                margin: var(--space-8) auto 0;
            }

            figure {
                width: 100%;
                max-width: 37.5rem;
                margin: 0 auto;
            }

            .marketing-hero-shot {
                display: block;
                margin-bottom: var(--space-3);
                cursor: zoom-in;
            }

            .marketing-hero-shot:focus-visible {
                outline: 2px solid var(--marketing-product-accent);
                outline-offset: var(--space-1);
            }

            figcaption, .source {
                font-size: var(--text-sm);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
            }

            .marketing-industries {
                padding-top: var(--space-5);
            }

            .marketing-industries h2 {
                text-wrap: balance;
            }

            .source {
                margin-top: var(--space-5);
            }

            .source a {
                color: var(--marketing-product-accent);
                text-decoration: underline;
                text-underline-offset: 0.2em;
            }

            @media (min-width: 960px) {
                .marketing-hero {
                    grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr);
                    column-gap: var(--space-10);
                    grid-template-rows: 1fr auto auto 1fr;
                }

                .marketing-hero-badge {
                    align-self: end;
                }

                .marketing-hero-title {
                    font-size: clamp(3rem, 5vw, 4rem);
                }

                .marketing-hero figure {
                    grid-area: 1 / 2 / 5 / 3;
                    align-self: center;
                    margin-top: 0;
                }
            }
        `,
    ];

    private _renderTurn(frame: 'question' | 'details' | 'draft', alt: string, caption: string) {
        const base = `${LAND_IMAGE_BASE}/solution-lawyer-${frame}-${this._localeSel.value}`;
        const src = `${base}.webp`;
        const first = frame === 'question';
        const narrow = first
            ? '(max-width: 520px)'
            : '(max-width: 520px), (min-width: 768px) and (max-width: 1023px)';
        return html`
            <figure>
                <a class="marketing-hero-shot" href=${src} target="_blank" rel="noopener">
                    <picture>
                        <source media=${narrow} srcset=${`${base}-mobile.webp`} width="2400" height=${first ? 3720 : 4140} />
                        <img src=${src} alt=${alt} width="2400" height=${first ? 2120 : 2400}
                            loading=${first ? 'eager' : 'lazy'} decoding="async" />
                    </picture>
                </a>
                <figcaption>${caption}</figcaption>
            </figure>
        `;
    }

    protected override _renderHeroVisual() {
        return this._renderTurn('question', this._t('question_alt'), this._t('question_caption'));
    }

    override _renderGallery() {
        const title = this._t('gallery_title');
        return html`
            <section class="marketing-industries" data-cosmic-chapter data-cosmic-hue="216" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <div class="marketing-gallery-grid">
                    ${this._renderTurn('details', this._t('details_alt'), this._t('details_caption'))}
                    ${this._renderTurn('draft', this._t('draft_alt'), this._t('draft_caption'))}
                </div>
                <p class="source">
                    ${this._t('source')}
                    <a href="https://www.consultant.ru/document/cons_doc_LAW_9027/2ec6e7b6721ee85b327cd48ef670410bb0cbb7f6/"
                        target="_blank" rel="noopener noreferrer">${this._t('source_link')}</a>
                </p>
            </section>
        `;
    }

    override render() {
        return html`${super.render()}${this.demo.render()}`;
    }

    protected override _renderSections() {
        const prefix = this._localeSel.value === 'en' ? '/en' : '';
        const action = this._t('cta_button');
        return [
            this._renderHero(this._t('cta_try'), () => void this.demo.openFlow('lawyer'), this.demo.catalog.busy),
            this._renderGallery(), this._renderSteps(), this._renderFaq(),
            this._renderCta(action, { href: `${prefix}/products/agents`, title: this._t('back') }),
        ];
    }
}

customElements.define('solution-lawyer-page', LawyerSolution);
