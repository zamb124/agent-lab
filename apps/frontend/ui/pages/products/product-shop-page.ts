import { html, type CSSResultGroup, type TemplateResult } from 'lit';
import { marketingIndustryStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import {
    ProductLandingPage,
    type ProductLandingHeroImage,
    type ProductLandingServiceEntry,
} from '../../components/product-landing/product-landing-page.js';
import { shopSolutionLinks } from '../../_helpers/shop-solution-links.js';
import {
    landShopCafeStorefrontUrl,
    landShopCafeGridUrl,
    landShopCafeProductUrl,
    landShopAdminMenuShotUrl,
    landShopAdminBuilderShotUrl,
    landShopAdminOrdersUrl,
} from '../../_helpers/land-product-images.js';

export class ProductShopPage extends ProductLandingPage {
    static override productKey = 'shop';
    static override reading = true;
    static override serviceEntry: ProductLandingServiceEntry = 'shop';
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landShopCafeStorefrontUrl };
    static override styles: CSSResultGroup = [ProductLandingPage.styles, marketingIndustryStyles];

    protected _shopScreens() {
        return [
            { src: landShopCafeGridUrl, alt: this.t('shop.gallery_menu', null, 'frontend_products') },
            { src: landShopCafeProductUrl, alt: this.t('shop.gallery_product', null, 'frontend_products') },
            { src: landShopAdminMenuShotUrl, alt: this.t('shop.gallery_admin', null, 'frontend_products') },
            { src: landShopAdminBuilderShotUrl, alt: this.t('shop.gallery_builder', null, 'frontend_products') },
            { src: landShopAdminOrdersUrl, alt: this.t('shop.gallery_orders', null, 'frontend_products') },
        ];
    }

    override _renderGallery() {
        return this._renderGalleryImages(this.t('shop.gallery_section_label', null, 'frontend_products'), this._shopScreens());
    }

    override _renderFeatures() {
        return this._renderFeatureCards(this.t('shop.features_title', null, 'frontend_products'), [
            { title: this.t('shop.catalog_title', null, 'frontend_products'), description: this.t('shop.catalog_desc', null, 'frontend_products') },
            { title: this.t('shop.options_title', null, 'frontend_products'), description: this.t('shop.options_desc', null, 'frontend_products') },
            { title: this.t('shop.orders_title', null, 'frontend_products'), description: this.t('shop.orders_desc', null, 'frontend_products') },
            { title: this.t('shop.delivery_title', null, 'frontend_products'), description: this.t('shop.delivery_desc', null, 'frontend_products') },
            { title: this.t('shop.promos_title', null, 'frontend_products'), description: this.t('shop.promos_desc', null, 'frontend_products') },
            { title: this.t('shop.loyalty_title', null, 'frontend_products'), description: this.t('shop.loyalty_desc', null, 'frontend_products') },
        ]);
    }

    protected override _faqItems() {
        return [
            { question: this.t('shop.payment_q', null, 'frontend_products'), answer: this.t('shop.payment_a', null, 'frontend_products') },
            { question: this.t('shop.zone_q', null, 'frontend_products'), answer: this.t('shop.zone_a', null, 'frontend_products') },
            { question: this.t('shop.pricing_q', null, 'frontend_products'), answer: this.t('shop.pricing_a', null, 'frontend_products') },
        ];
    }

    private _renderIndustries() {
        const title = this.t('shop.industries', null, 'frontend_products');
        return html`
            <section class="marketing-industries" data-cosmic-chapter data-cosmic-hue="205" data-cosmic-label=${title}>
                <h2>${title}</h2>
                <div class="marketing-industry-links">
                    ${shopSolutionLinks(this, this._localeSel.value).map(({ href, title, description }) => html`
                        <a class="glass-medium glass-interactive" href=${href}>
                            <strong>${title}</strong>${description}
                        </a>
                    `)}
                </div>
            </section>
        `;
    }

    protected override _renderSections(): TemplateResult[] {
        return [
            this._renderHero(), this._renderIndustries(), this._renderFeatures(), this._renderGallery(),
            this._renderSteps(), this._renderFaq(), this._renderCta(),
        ];
    }
}

customElements.define('product-shop-page', ProductShopPage);
