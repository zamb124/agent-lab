/**
 * Страница продукта Agents — AI Studio
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent, ProductLandingDownloadTarget } from '../../components/product-landing/product-landing-page.js';
import {
    landFlowsEditorUrl,
    landFlowsHomeUrl,
} from '../../_helpers/land-product-images.js';

const RELEASE_LATEST = 'https://github.com/zamb124/agent-lab/releases/latest/download';

export class ProductAgentsPage extends ProductLandingPage {
    static override productKey: string = 'agents';
    static override serviceEntry: ProductLandingServiceEntry = 'flows';
    static override productAccent: ProductLandingAccent = 'accent';
    static override sections: ProductLandingSection[] = ['hero', 'download', 'gallery', 'features', 'steps', 'benefits', 'use-cases', 'faq', 'cta'];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landFlowsEditorUrl };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landFlowsHomeUrl, altKey: 'gallery_2_alt' },
    ];
    // releases/latest/download — стабильная ссылка на ассет последнего релиза:
    // имена ассетов фиксированы таргетами CI matrix, версия не зашита в страницу.
    static override downloadTargets: ProductLandingDownloadTarget[] = [
        { os: 'macos-arm64', url: `${RELEASE_LATEST}/linnex-agent-aarch64-apple-darwin.tar.gz` },
        { os: 'macos-x64', url: `${RELEASE_LATEST}/linnex-agent-x86_64-apple-darwin.tar.gz` },
        { os: 'windows-x64', url: `${RELEASE_LATEST}/linnex-agent-x86_64-pc-windows-msvc.zip` },
        { os: 'windows-arm64', url: `${RELEASE_LATEST}/linnex-agent-aarch64-pc-windows-msvc.zip` },
        { os: 'linux-x64', url: `${RELEASE_LATEST}/linnex-agent-x86_64-unknown-linux-gnu.tar.gz` },
        { os: 'linux-arm64', url: `${RELEASE_LATEST}/linnex-agent-aarch64-unknown-linux-gnu.tar.gz` },
    ];
}

customElements.define('product-agents-page', ProductAgentsPage);
