/**
 * Страница продукта Worktracker — задачи и очереди работы
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent } from '../../components/product-landing/product-landing-page.js';
import {
    landWorktrackerBoardUrl,
    landWorktrackerMyUrl,
} from '../../_helpers/land-product-images.js';

export class ProductWorktrackerPage extends ProductLandingPage {
    static override productKey: string = 'worktracker';
    static override serviceEntry: ProductLandingServiceEntry = 'worktracker';
    static override productAccent: ProductLandingAccent = 'accent';
    static override sections: ProductLandingSection[] = ['hero', 'gallery', 'features', 'steps', 'benefits', 'use-cases', 'faq', 'cta'];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landWorktrackerBoardUrl };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landWorktrackerMyUrl, altKey: 'gallery_2_alt' },
    ];
}

customElements.define('product-worktracker-page', ProductWorktrackerPage);
