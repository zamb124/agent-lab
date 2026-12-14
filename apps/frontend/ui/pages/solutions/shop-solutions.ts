import { html } from 'lit';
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

    protected override _renderSections() {
        const action = this.t('shop.discuss', null, 'frontend_products');
        const prefix = this._localeSel.value === 'en' ? '/en' : '';
        return [
            this._renderHero(action), this._renderSteps(), this._renderGallery(), this._renderFeatures(),
            this._renderFaq(this.t('shop.faq_title', null, 'frontend_products')),
            this._renderCta(action, { href: `${prefix}/products/shop`, title: this.t('shop.back', null, 'frontend_products') }),
        ];
    }
}

class RestaurantSolution extends ShopSolutionPage {
    static override productKey = 'restaurant';
    protected override readonly cartHeight = 2060;

    override _renderGallery() {
        const locale = this._localeSel.value;
        const title = this.t('restaurant.concepts_title', null, 'frontend_products');
        const scenes = [
            { src: landRestaurantModelMapUrl(locale), label: this.t('restaurant.model', null, 'frontend_products') },
            { src: landRestaurantMenuImportUrl(locale), label: this.t('restaurant.import', null, 'frontend_products') },
            { src: landRestaurantFloorPlanUrl(locale), label: this.t('restaurant.plan', null, 'frontend_products') },
            { src: landRestaurantKanbanUrl(locale), label: this.t('restaurant.admin', null, 'frontend_products') },
            { src: landRestaurantKitchenUrl(locale), label: this.t('restaurant.kitchen', null, 'frontend_products') },
            { src: landRestaurantWaiterUrl(locale), label: this.t('restaurant.waiter', null, 'frontend_products') },
            { src: landRestaurantAnalyticsUrl(locale), label: this.t('restaurant.digest', null, 'frontend_products') },
        ];
        return html`
            ${super._renderGallery()}
            <section class="marketing-concepts" data-cosmic-chapter data-cosmic-hue="218" data-cosmic-label=${title}>
                <details>
                    <summary>${title}</summary>
                    <p>${this.t('restaurant.concepts_note', null, 'frontend_products')}</p>
                    ${scenes.map(({ src, label }) => html`
                        <figure class="marketing-hero-shot">
                            <figcaption>${label}</figcaption>
                            <img src=${src} alt=${label} width="1200" height="750" loading="lazy" decoding="async" />
                        </figure>
                    `)}
                </details>
            </section>
        `;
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
