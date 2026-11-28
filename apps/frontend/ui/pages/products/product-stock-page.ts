/**
 * Страница продукта Stock — складской учёт (WMS)
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    landStockHomeShotUrl,
    landStockProductsShotUrl,
    landStockValuationShotUrl,
} from '../../_helpers/land-product-images.js';

export class ProductStockPage extends ProductLandingPage {
    static override productKey: string = 'stock';
    static override serviceEntry: ProductLandingServiceEntry = 'stock';
    static override productAccent: ProductLandingAccent = 'accent';
    static override sections: ProductLandingSection[] = ['hero', 'gallery', 'features', 'steps', 'benefits', 'use-cases', 'faq', 'cta'];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landStockHomeShotUrl };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landStockProductsShotUrl, altKey: 'gallery_2_alt' },
        { src: landStockValuationShotUrl, altKey: 'gallery_3_alt' },
    ];
}

customElements.define('product-stock-page', ProductStockPage);
