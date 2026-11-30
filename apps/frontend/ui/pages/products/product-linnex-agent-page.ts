/**
 * Страница продукта Linnex Agent — агент программирования в IDE пользователя.
 * Отдельный продукт: AI Studio (конструктор агентов) живёт на /products/agents.
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent, ProductLandingDownloadTarget } from '../../components/product-landing/product-landing-page.js';
import { LAND_IMAGE_BASE } from '../../_helpers/land-product-images.js';

const RELEASE_LATEST = 'https://github.com/zamb124/agent-lab/releases/latest/download';

export class ProductLinnexAgentPage extends ProductLandingPage {
    static override productKey: string = 'linnex-agent';
    static override serviceEntry: ProductLandingServiceEntry = 'flows';
    static override productAccent: ProductLandingAccent = 'accent';
    static override faqCount: number = 4;
    static override sections: ProductLandingSection[] = ['hero', 'download', 'gallery', 'features', 'steps', 'benefits', 'use-cases', 'faq', 'cta'];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: `${LAND_IMAGE_BASE}/linnex-agent-local.png` };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: `${LAND_IMAGE_BASE}/linnex-agent-approval.png`, altKey: 'gallery_2_alt' },
    ];
    // Имена ассетов задаёт releaseAssetNamePattern в .github/workflows/desktop-release.yml;
    // releases/latest/download ведёт на последний релиз, версия в страницу не зашита.
    static override downloadTargets: ProductLandingDownloadTarget[] = [
        { os: 'macos', url: `${RELEASE_LATEST}/linnex-agent-macos-universal.dmg` },
        { os: 'windows-x64', url: `${RELEASE_LATEST}/linnex-agent-windows-x64-setup.exe` },
        { os: 'windows-arm64', url: `${RELEASE_LATEST}/linnex-agent-windows-arm64-setup.exe` },
        { os: 'linux-x64', url: `${RELEASE_LATEST}/linnex-agent-linux-amd64.AppImage` },
        { os: 'linux-arm64', url: `${RELEASE_LATEST}/linnex-agent-linux-aarch64.AppImage` },
        { os: 'linux-x64-deb', url: `${RELEASE_LATEST}/linnex-agent-linux-amd64.deb` },
        { os: 'linux-arm64-deb', url: `${RELEASE_LATEST}/linnex-agent-linux-arm64.deb` },
    ];
}

customElements.define('product-linnex-agent-page', ProductLinnexAgentPage);
