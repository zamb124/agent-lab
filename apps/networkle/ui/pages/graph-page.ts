/**
 * GraphPage — маршрут единого workspace графа (3D и mind map).
 *
 * Host растягивается на весь слот `platform-island` (flex column, height:100%),
 * иначе на мобильном workspace схлопывается до `min-height` своих внутренних блоков.
 */

import { html, css } from 'lit';
import { NetworkleNamespacePage } from './networkle-namespace-page.js';
import '../components/networkle-graph-workspace.js';
import type {
    CSSResultGroup,
    TemplateResult,
} from 'lit';

export class NetworkleGraphPage extends NetworkleNamespacePage {
    static i18nNamespace = 'networkle';

    static override styles: CSSResultGroup = [
        ...(NetworkleNamespacePage.styles ? [NetworkleNamespacePage.styles] : []),
        css`
            :host {
                display: flex;
                flex: 1 1 auto;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
            }
            networkle-graph-workspace {
                flex: 1 1 auto;
                min-height: 0;
                width: 100%;
            }
        `,
    ];

    override render(): TemplateResult {
        return html`<networkle-graph-workspace></networkle-graph-workspace>`;
    }
}

customElements.define('networkle-graph-page', NetworkleGraphPage);
