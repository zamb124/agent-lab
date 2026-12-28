/**
 * Страница продукта Linnex Desktop — ассистент с памятью для работы на компьютере.
 * Отдельный продукт: AI Studio (конструктор агентов) живёт на /products/agents.
 */
import { ProductLandingPage } from '../../components/product-landing/product-landing-page.js';
import type { ProductLandingSection, ProductLandingHeroImage, ProductLandingGalleryImage, ProductLandingServiceEntry, ProductLandingAccent, ProductLandingDownloadTarget } from '../../components/product-landing/product-landing-page.js';
import { LAND_IMAGE_BASE, landFlowsMemoryGraphUrl, landFlowsMemoryRecallUrl, landLinnexDesktopMemoryUrl } from '../../_helpers/land-product-images.js';

const RELEASE_ASSETS = '/api/public/desktop/releases/assets';

export class ProductLinnexAgentPage extends ProductLandingPage {
    static override productKey: string = 'linnex-agent';
    override _handleProductCtaClick = () => {
        const section = this.renderRoot.querySelector<HTMLElement>('.marketing-download');
        section?.focus({ preventScroll: true });
        section?.scrollIntoView({ block: 'start' });
    };

    static override serviceEntry: ProductLandingServiceEntry = 'flows';
    static override productAccent: ProductLandingAccent = 'accent';
    static override faqCount: number = 4;
    static override sections: ProductLandingSection[] = ['hero', 'download', 'gallery', 'features', 'steps', 'benefits', 'use-cases', 'faq', 'cta'];
    static override heroImage: ProductLandingHeroImage = { kind: 'static', value: landLinnexDesktopMemoryUrl };
    static override galleryImages: ProductLandingGalleryImage[] = [
        { src: landFlowsMemoryGraphUrl, altKey: 'gallery_2_alt' },
        { src: landFlowsMemoryRecallUrl, altKey: 'gallery_3_alt' },
    ];
    // Публичная точка раздачи — backend proxy; layout object storage и версия
    // релиза остаются внутренними. Имена ассетов задаёт releaseAssetNamePattern.
    static override downloadTargets: ProductLandingDownloadTarget[] = [
        {
            os: 'macos',
            url: `${RELEASE_ASSETS}/linnex-agent-macos-universal.dmg`,
            command: 'brew install --cask zamb124/linnex/linnex-desktop',
        },
        { os: 'windows-x64', url: `${RELEASE_ASSETS}/linnex-agent-windows-x64-setup.exe` },
        { os: 'windows-arm64', url: `${RELEASE_ASSETS}/linnex-agent-windows-arm64-setup.exe` },
        { os: 'linux-x64', url: `${RELEASE_ASSETS}/linnex-agent-linux-amd64.AppImage` },
        { os: 'linux-arm64', url: `${RELEASE_ASSETS}/linnex-agent-linux-aarch64.AppImage` },
        { os: 'linux-x64-deb', url: `${RELEASE_ASSETS}/linnex-agent-linux-amd64.deb` },
        { os: 'linux-arm64-deb', url: `${RELEASE_ASSETS}/linnex-agent-linux-arm64.deb` },
    ];
}

customElements.define('product-linnex-agent-page', ProductLinnexAgentPage);
