import { html, type CSSResultGroup } from 'lit';
import { marketingStoryStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { ProductShopPage } from '../products/product-shop-page.js';
import { FrontendLeadFormModal } from '../../modals/lead-form-modal.js';
import type { ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    LAND_IMAGE_BASE,
    landRestaurantAnalyticsUrl,
    landRestaurantFloorPlanUrl,
    landRestaurantKanbanUrl,
    landRestaurantMenuImportUrl,
    landRestaurantKitchenUrl,
    landRestaurantModelMapUrl,
    landRestaurantWaiterUrl,
} from '../../_helpers/land-product-images.js';

abstract class ShopSolutionPage extends ProductShopPage {
    static override productAccent: ProductLandingAccent = 'success';

    protected abstract readonly cartHeight: number;

    static override get marketingPath() {
        return `/solutions/${this.productKey}`;
    }

    override _handleProductCtaClick = () => {
        this.openModal(FrontendLeadFormModal, {
            initialProduct: ShopSolutionPage.serviceEntry,
            initialComment: this._t('lead_comment'),
        });
    };

    protected override _faqItems() {
        return [
            { question: this._t('industry_q'), answer: this._t('industry_a') },
            ...super._faqItems(),
        ];
    }

    protected override _renderHeroVisual() {
        return this._orderExample();
    }

    protected _orderExample() {
        return html`
            <figure class="marketing-example glass-medium">
                <figcaption>${this.t('shop.example', null, 'frontend_products')}</figcaption>
                <strong>${this._t('example_item')}</strong>
                <p>${this._t('example_options')}</p>
                <div>${this._t('example_fulfillment')}</div>
            </figure>
        `;
    }

    override _renderGallery() {
        const slug = (this.constructor as typeof ShopSolutionPage).productKey;
        const title = this.t('shop.order_example', null, 'frontend_products');
        const shots = [
            { frame: 'product', height: 3128, alt: this._t('product_alt') },
            { frame: 'cart', height: this.cartHeight, alt: this._t('order_alt') },
        ];
        return html`
            <section class="marketing-industries" data-cosmic-chapter data-cosmic-hue="216" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <div class="marketing-gallery-grid">
                    ${shots.map(({ frame, height, alt }) => {
                        const src = `${LAND_IMAGE_BASE}/solution-${slug}-${frame}.webp`;
                        return html`
                            <a class="marketing-hero-shot" href=${src} target="_blank" rel="noopener">
                                <img src=${src} alt=${alt} width="2400" height=${height} loading="lazy" decoding="async" />
                            </a>
                        `;
                    })}
                </div>
            </section>
        `;
    }

    protected _renderBody() {
        return [this._renderSteps(), this._renderGallery(), this._renderFeatures()];
    }

    protected override _renderSections() {
        const action = this.t('shop.discuss', null, 'frontend_products');
        const prefix = this._localeSel.value === 'en' ? '/en' : '';
        return [
            this._renderHero(action), ...this._renderBody(),
            this._renderFaq(this.t('shop.faq_title', null, 'frontend_products')),
            this._renderCta(action, { href: `${prefix}/products/shop`, title: this.t('shop.back', null, 'frontend_products') }),
        ];
    }
}

class RestaurantSolution extends ShopSolutionPage {
    static override productKey = 'restaurant';
    static override styles: CSSResultGroup = [ShopSolutionPage.styles, marketingStoryStyles];
    protected override readonly cartHeight = 2060;

    private _screen(src: string, alt: string, eager = false) {
        return html`
            <a class="marketing-story-shot" href=${src} target="_blank" rel="noopener">
                <img src=${src} alt=${alt} width="2400" height="1500"
                    loading=${eager ? 'eager' : 'lazy'} decoding="async" />
            </a>
        `;
    }

    protected override _renderHeroVisual() {
        return html`
            <figure class="marketing-story-cover">
                ${this._screen(landRestaurantKanbanUrl(this._localeSel.value), this._t('hero_visual_alt'), true)}
                <figcaption>${this._t('admin_caption')}</figcaption>
            </figure>
        `;
    }

    private _renderNumbers() {
        const stats = [
            [this._t('stat1_value'), this._t('stat1_note')],
            [this._t('stat2_value'), this._t('stat2_note')],
            [this._t('stat3_value'), this._t('stat3_note')],
        ];
        const title = this._t('stats_label');
        return html`
            <section class="marketing-industries marketing-story" data-cosmic-chapter data-cosmic-hue="158" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <dl class="marketing-figures">
                    ${stats.map(([value, note]) => html`<div><dt>${value}</dt><dd>${note}</dd></div>`)}
                </dl>
                <p>${this._t('stats_note')}</p>
            </section>
        `;
    }

    private _renderCycle() {
        const locale = this._localeSel.value;
        const stages = [
            { title: this._t('cyc1_t'), pain: this._t('cyc1_pain'), benefit: this._t('cyc1_sol'),
                screen: this._screen(landRestaurantMenuImportUrl(locale), this._t('import')) },
            { title: this._t('cyc2_t'), pain: this._t('cyc2_pain'), benefit: this._t('cyc2_sol'),
                screen: this._screen(landRestaurantFloorPlanUrl(locale), this._t('plan')) },
            { title: this._t('cyc3_t'), pain: this._t('cyc3_pain'), benefit: this._t('cyc3_sol'),
                screen: this._screen(landRestaurantKitchenUrl(locale), this._t('kitchen')) },
            { title: this._t('cyc4_t'), pain: this._t('cyc4_pain'), benefit: this._t('cyc4_sol'),
                screen: this._screen(landRestaurantWaiterUrl(locale), this._t('waiter')) },
            { title: this._t('cyc5_t'), pain: this._t('cyc5_pain'), benefit: this._t('cyc5_sol') },
            { title: this._t('cyc6_t'), pain: this._t('cyc6_pain'), benefit: this._t('cyc6_sol') },
            { title: this._t('cyc7_t'), pain: this._t('cyc7_pain'), benefit: this._t('cyc7_sol'),
                screen: this._screen(landRestaurantAnalyticsUrl(locale), this._t('digest')) },
        ];
        const title = this._t('cycle_title');
        return html`
            <section class="marketing-industries marketing-story" data-cosmic-chapter data-cosmic-hue="218" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <p>${this._t('model_sub')}</p>
                <figure class="marketing-story-map">
                    ${this._screen(landRestaurantModelMapUrl(locale), this._t('model'))}
                    <figcaption>${this._t('concepts_note')}</figcaption>
                </figure>
                <ol class="marketing-cycle">
                    ${stages.map(({ title, pain, benefit, screen }, index) => html`
                        <li>
                            <div>
                                <h3><span>${index + 1}</span> ${title}</h3>
                                <p>${pain}</p>
                                <p>${benefit}</p>
                            </div>
                            ${screen}
                        </li>
                    `)}
                </ol>
            </section>
        `;
    }

    override _renderGallery() {
        return html`
            ${this._orderExample()}
            ${super._renderGallery()}
        `;
    }

    private _renderShopScreens() {
        const title = this._t('gallery_section_label');
        return html`
            <section class="marketing-industries marketing-story" data-cosmic-chapter data-cosmic-hue="216" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <p>${this._t('gallery_note')}</p>
                <div class="marketing-story-grid">
                    ${this._shopScreens().map(({ src, alt }) => html`
                        <figure>${this._screen(src, alt)}<figcaption>${alt}</figcaption></figure>
                    `)}
                </div>
            </section>
        `;
    }

    override _renderFeatures() {
        const title = this._t('features_title');
        const groups = [
            { heading: this._t('available'), items: [
                this._t('available_menu'), this._t('available_publish'), this._t('available_fulfillment'),
                this._t('available_board'), this._t('available_promos'), this._t('available_repeat'),
            ] },
            { heading: this._t('custom'), items: [
                this._t('custom_import'), this._t('custom_staff'), this._t('custom_dispatch'),
                this._t('custom_courier'), this._t('custom_forecast'), this._t('custom_supply'),
            ] },
        ];
        return html`
            <section class="marketing-industries marketing-story" data-cosmic-chapter data-cosmic-hue="222" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <div class="marketing-story-grid">
                    ${groups.map(({ heading, items }) => html`
                        <div>
                            <h3>${heading}</h3>
                            <ul>${items.map(item => html`<li>${item}</li>`)}</ul>
                        </div>
                    `)}
                </div>
            </section>
        `;
    }

    private _comparison(
        kind: 'comparison' | 'economics',
        title: string,
        columns: string[],
        rows: string[][],
        note: string,
    ) {
        return html`
            <section class="marketing-industries marketing-story marketing-${kind}" data-cosmic-chapter data-cosmic-hue="158" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <table aria-label=${title}>
                    <thead><tr>${columns.map(column => html`<th scope="col">${column}</th>`)}</tr></thead>
                    <tbody>
                        ${rows.map(([label, ...cells]) => html`
                            <tr>
                                <th scope="row">${label}</th>
                                ${cells.map((cell, index) => html`<td><span aria-hidden="true">${columns[index + 1]}</span>${cell}</td>`)}
                            </tr>
                        `)}
                    </tbody>
                </table>
                <p>${note}</p>
            </section>
        `;
    }

    protected override _faqItems() {
        return [
            ...super._faqItems(),
            { question: this._t('faq1_q'), answer: this._t('faq1_a') },
            { question: this._t('faq2_q'), answer: this._t('faq2_a') },
            { question: this._t('faq3_q'), answer: this._t('faq3_a') },
            { question: this._t('faq4_q'), answer: this._t('faq4_a') },
            { question: this._t('faq5_q'), answer: this._t('faq5_a') },
            { question: this._t('faq6_q'), answer: this._t('faq6_a') },
        ];
    }

    protected override _renderBody() {
        return [
            this._renderNumbers(),
            this._renderCycle(),
            this._renderSteps(),
            this._renderGallery(),
            this._renderShopScreens(),
            this._renderFeatures(),
            this._comparison('comparison', this._t('cmp_title'), [
                this._t('cmp_col_label'), this._t('cmp_col_market'), this._t('cmp_col_others'), this._t('cmp_col_ours'),
            ], [
                [this._t('cmp_r1_label'), this._t('cmp_r1_market'), this._t('cmp_r1_others'), this._t('cmp_r1_ours')],
                [this._t('cmp_r2_label'), this._t('cmp_r2_market'), this._t('cmp_r2_others'), this._t('cmp_r2_ours')],
                [this._t('cmp_r3_label'), this._t('cmp_r3_market'), this._t('cmp_r3_others'), this._t('cmp_r3_ours')],
                [this._t('cmp_r4_label'), this._t('cmp_r4_market'), this._t('cmp_r4_others'), this._t('cmp_r4_ours')],
                [this._t('cmp_r5_label'), this._t('cmp_r5_market'), this._t('cmp_r5_others'), this._t('cmp_r5_ours')],
                [this._t('cmp_r6_label'), this._t('cmp_r6_market'), this._t('cmp_r6_others'), this._t('cmp_r6_ours')],
                [this._t('cmp_r7_label'), this._t('cmp_r7_market'), this._t('cmp_r7_others'), this._t('cmp_r7_ours')],
                [this._t('cmp_r8_label'), this._t('cmp_r8_market'), this._t('cmp_r8_others'), this._t('cmp_r8_ours')],
                [this._t('cmp_r9_label'), this._t('cmp_r9_market'), this._t('cmp_r9_others'), this._t('cmp_r9_ours')],
                [this._t('cmp_r10_label'), this._t('cmp_r10_market'), this._t('cmp_r10_others'), this._t('cmp_r10_ours')],
            ], this._t('cmp_verdict')),
            this._comparison('economics', this._t('roi_title'), [
                this._t('roi_col_label'), this._t('roi_col_manual'), this._t('roi_col_digital'),
            ], [
                [this._t('roi_r1_label'), this._t('roi_r1_manual'), this._t('roi_r1_digital')],
                [this._t('roi_r2_label'), this._t('roi_r2_manual'), this._t('roi_r2_digital')],
                [this._t('roi_r3_label'), this._t('roi_r3_manual'), this._t('roi_r3_digital')],
                [this._t('roi_r4_label'), this._t('roi_r4_manual'), this._t('roi_r4_digital')],
                [this._t('roi_r5_label'), this._t('roi_r5_manual'), this._t('roi_r5_digital')],
            ], this._t('roi_note')),
            this._renderUseCases(),
        ];
    }
}

class CoffeeShopSolution extends ShopSolutionPage {
    static override productKey = 'coffee-shop';
    protected override readonly cartHeight = 1536;
}

class FlowersSolution extends ShopSolutionPage {
    static override productKey = 'flowers';
    protected override readonly cartHeight = 2532;
}

customElements.define('solution-restaurant-page', RestaurantSolution);
customElements.define('solution-coffee-shop-page', CoffeeShopSolution);
customElements.define('solution-flowers-page', FlowersSolution);
