/**
 * Страница продукта Shop — витрина и онлайн-заказы
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    landShopCafeStorefrontUrl,
    landShopCafeGridUrl,
    landShopCafeProductUrl,
    landShopAdminMenuShotUrl,
    landShopAdminBuilderShotUrl,
    landShopAdminOrdersUrl,
} from '../../_helpers/land-product-images.js';

export class ProductShopPage extends ProductLandingPage {
    static override productKey: string = 'shop';
    static override serviceEntry: ProductLandingServiceEntry = 'shop';
    static override productAccent: ProductLandingAccent = 'accent';
    static override sections: ProductLandingSection[] = [
        'hero',
        'stats',
        'compare',
        'gallery',
        'features',
        'steps',
        'cycle',
        'use-cases',
        'faq',
        'cta',
    ];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landShopCafeStorefrontUrl };
    static override statCount = 3;
    static override compareColumns: ('market' | 'others' | 'ours')[] = ['market', 'ours'];
    static override compareRows = 6;
    static override compareHasNote = true;
    static override featureCount = 6;
    static override stepCount = 4;
    static override cycleSteps = 4;
    static override faqCount = 5;
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landShopCafeGridUrl, altKey: 'gallery_2_alt' },
        { src: landShopCafeProductUrl, altKey: 'gallery_3_alt' },
        { src: landShopAdminMenuShotUrl, altKey: 'gallery_4_alt' },
        { src: landShopAdminBuilderShotUrl, altKey: 'gallery_5_alt' },
        { src: landShopAdminOrdersUrl, altKey: 'gallery_6_alt' },
    ];
}

customElements.define('product-shop-page', ProductShopPage);
