import { html } from 'lit';
import '../platform-button.js';
import '../platform-price-chip.js';

/** Move upload and the indexing quote together when the page header runs out of space. */
export function renderIndexingUpload(label: string, open: () => void, options: { iconOnly?: boolean; loading?: boolean } = {}) {
    return html`
        <div slot="actions" class="price-action">
            <platform-button toolbar density="compact" variant="primary" icon="upload" aria-label=${label}
                ?icon-only=${options.iconOnly} ?loading=${options.loading} @click=${open}></platform-button>
            <platform-price-chip action="indexing" compact></platform-price-chip>
        </div>
    `;
}
