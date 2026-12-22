/**
 * Граф знаний NetWorkle
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    landNetworkleGraphUrl,
    landNetworkleNotesUrl,
    landNetworkleEntitiesUrl,
    landNetworkleTasksUrl,
} from '../../_helpers/land-product-images.js';

export class ProductNetworklePage extends ProductLandingPage {
    static override productKey: string = 'networkle';
    static override serviceEntry: ProductLandingServiceEntry = 'networkle';
    static override productAccent: ProductLandingAccent = 'accent';
    static override sections: ProductLandingSection[] = ['hero', 'gallery', 'features', 'steps', 'benefits', 'faq', 'cta'];
    override _renderCta() {
        return super._renderCta(this._t('cta_button'), {
            href: this._localeSel.value === 'en' ? '/en/products/memory' : '/products/memory',
            title: this._t('back_home'),
        });
    }

    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landNetworkleGraphUrl };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landNetworkleNotesUrl, altKey: 'gallery_2_alt' },
        { src: landNetworkleEntitiesUrl, altKey: 'gallery_3_alt' },
        { src: landNetworkleTasksUrl, altKey: 'gallery_4_alt' },
    ];
}

customElements.define('product-networkle-page', ProductNetworklePage);
