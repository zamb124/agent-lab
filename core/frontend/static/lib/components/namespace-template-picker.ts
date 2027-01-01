import { html, nothing } from 'lit';
import './platform-picker-card.js';
import './platform-empty-state.js';

interface TemplatePickerOptions {
    items: readonly Record<string, unknown>[];
    loading: boolean;
    selected: unknown;
    emptyTitle: string;
    noDescription: string;
    showId?: boolean;
    onSelect: (id: string) => void;
}

export function renderNamespaceTemplates(options: TemplatePickerOptions) {
    if (!options.items.length) {
        return options.loading
            ? html`<platform-empty-state loading></platform-empty-state>`
            : html`<platform-empty-state icon="layers" title=${options.emptyTitle}></platform-empty-state>`;
    }
    return html`
        <div class="picker-grid">
            ${options.items.map(({ template_id: id, icon, name, description }) => {
                if (typeof id !== 'string' || !id) throw new Error('Namespace template requires template_id');
                return html`
                    <platform-picker-card
                        .value=${id}
                        .icon=${typeof icon === 'string' && icon.trim() || 'folder'}
                        .title=${typeof name === 'string' && name || id}
                        .subtitle=${typeof description === 'string' && description || options.noDescription}
                        .selected=${options.selected === id}
                        @select=${() => options.onSelect(id)}
                    >
                        ${options.showId ? html`<span class="template-id">${id}</span>` : nothing}
                    </platform-picker-card>
                `;
            })}
        </div>
    `;
}
