import { css, html } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import { createMemoryBank } from '../_helpers/namespace-name.js';
import '../components/networkle-memory-catalog.js';

export class NetworkleMemoryPage extends PlatformPage {
    static i18nNamespace = 'networkle';
    static override styles = [PlatformPage.styles, css`
        :host { display: flex; flex-direction: column; height: 100%; min-height: 0; }
        .body { flex: 1; overflow: auto; min-height: 0; }
        networkle-memory-catalog {
            max-width: 62rem; margin-inline: auto;
            padding: clamp(var(--space-3), 3vw, var(--space-6));
        }
    `];

    override render() {
        return html`
            <page-header title=${this.t('routes.memory')} subtitle=${this.t('memory_intro')}>
                <platform-button slot="actions" icon="plus" variant="primary" aria-label=${this.t('sidebar.create_memory_bank')}
                    @click=${() => this.openModal('networkle.namespace', createMemoryBank)}>
                    ${this.t('sidebar.create_memory_bank')}
                </platform-button>
            </page-header>
            <div class="body"><networkle-memory-catalog standalone></networkle-memory-catalog></div>
        `;
    }
}
customElements.define('networkle-memory-page', NetworkleMemoryPage);
