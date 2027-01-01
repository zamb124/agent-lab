/**
 * Frontend Console — страница переменных компании.
 */

import { infoBanner } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/variables/platform-company-variables-panel.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

export class FrontendCompanyVariablesPage extends PlatformPage {
    static i18nNamespace = 'company_variables';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host { display: block; }
            .info-banner { ${infoBanner} }
        `,
    ];

    override render(): TemplateResult {
        return html`
            <platform-company-variables-panel page>
                <div class="info-banner">${this.t('info_banner')}</div>
            </platform-company-variables-panel>
        `;
    }
}

customElements.define('frontend-company-variables-page', FrontendCompanyVariablesPage);
