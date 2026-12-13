/**
 * Полноэкранная витрина сервисов: навигация, заголовок и сетка плиток.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, TemplateResult } from 'lit';
import { PlatformPage } from './PlatformPage.js';
import '../components/layout/page-header.js';
import '../components/platform-services-launcher.js';

export class PlatformServicesPage extends PlatformPage {
    static i18nNamespace = 'platform';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
            }
        `,
    ];

    override render(): TemplateResult {
        return html`
            <page-header
                title=${this.t('services_page.title')}
                subtitle=${this.t('services_page.subtitle')}
            ></page-header>
            <platform-services-launcher layout="page"></platform-services-launcher>
        `;
    }
}

customElements.define('platform-services-page', PlatformServicesPage);
