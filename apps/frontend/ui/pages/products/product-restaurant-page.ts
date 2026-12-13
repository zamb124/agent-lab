/**
 * Лендинг продукта «Ресторан в цифре» — полная автоматизация заведения:
 * витрина, пульт, кухня, зал, доставка, аналитика владельца.
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingScreenImage, ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    landRestaurantAnalyticsUrl,
    landRestaurantFloorPlanUrl,
    landRestaurantKanbanUrl,
    landRestaurantMenuImportUrl,
    landRestaurantKitchenUrl,
    landRestaurantModelMapUrl,
    landRestaurantWaiterUrl,
    landShopCafeGridUrl,
    landShopCafeProductUrl,
    landShopAdminMenuShotUrl,
    landShopAdminBuilderShotUrl,
    landShopAdminOrdersUrl,
} from '../../_helpers/land-product-images.js';

export class ProductRestaurantPage extends ProductLandingPage {
    static override productKey: string = 'restaurant';
    static override sections: ProductLandingSection[] = [
        'hero',
        'model',
        'stats',
        'cycle',
        'screens',
        'features',
        'gallery',
        'compare',
        'digest',
        'roi',
        'steps',
        'use-cases',
        'faq',
        'cta',
    ];
    static override serviceEntry: ProductLandingServiceEntry = 'shop';
    static override productAccent: ProductLandingAccent = 'success';
    static override ctaMode: 'service' | 'lead' = 'lead';
    static override heroImage: ProductLandingHeroImage = { kind: 'locale', value: landRestaurantKanbanUrl };
    static override modelImage: ProductLandingHeroImage = { kind: 'locale', value: landRestaurantModelMapUrl };
    static override statCount = 3;
    static override cycleSteps = 7;
    static override screenImages: ProductLandingScreenImage[] = [
        { image: { kind: 'locale', value: landRestaurantMenuImportUrl }, captionKey: 'scr_import' },
        { image: { kind: 'locale', value: landRestaurantFloorPlanUrl }, captionKey: 'scr_plan' },
        { image: { kind: 'locale', value: landRestaurantKanbanUrl }, captionKey: 'scr_admin' },
        { image: { kind: 'locale', value: landRestaurantKitchenUrl }, captionKey: 'scr_kitchen' },
        { image: { kind: 'locale', value: landRestaurantWaiterUrl }, captionKey: 'scr_waiter' },
    ];
    static override featureCount = 14;
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landShopCafeGridUrl, altKey: 'gallery_2_alt' },
        { src: landShopCafeProductUrl, altKey: 'gallery_3_alt' },
        { src: landShopAdminMenuShotUrl, altKey: 'gallery_4_alt' },
        { src: landShopAdminBuilderShotUrl, altKey: 'gallery_5_alt' },
        { src: landShopAdminOrdersUrl, altKey: 'gallery_6_alt' },
    ];
    static override compareColumns: ('market' | 'others' | 'ours')[] = ['market', 'others', 'ours'];
    static override compareRows = 10;
    static override compareHasNote = true;
    static override digestImage: ProductLandingHeroImage = { kind: 'locale', value: landRestaurantAnalyticsUrl };
    static override digestLines = 6;
    static override digestChips = 3;
    static override roiRows = 5;
    static override stepCount = 4;
    static override faqCount = 8;
}

customElements.define('product-restaurant-page', ProductRestaurantPage);
