/**
 * Галерея шаблонов документа Flow UI (``GET /flows/api/v1/flow-ui/templates``): поиск, категории,
 * живые карточки → детальный просмотр → «Применить». Применение заменяет весь документ одной
 * командой истории; мутацию выполняет вызывающий через ``onApply(document)``.
 */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { FlowUITemplate } from '@platform/lib/events/wire/flows.gen.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import '@platform/lib/components/platform-segmented-control.js';
import { css, html } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '../components/interface-editor/flows-interface-template-card.js';
import type {CSSResultGroup, PropertyDeclarations} from 'lit';

const CATEGORIES = {
    all: 'interface_editor.template_category_all',
    conversation: 'interface_editor.template_category_conversation',
    forms: 'interface_editor.template_category_forms',
    dashboards: 'interface_editor.template_category_dashboards',
    content: 'interface_editor.template_category_content',
    utility: 'interface_editor.template_category_utility',
} satisfies Record<FlowUITemplate['category'] | 'all', string>;

export class FlowsInterfaceTemplateModal extends PlatformModal {
    static modalKind = 'flows.interface_template';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        onApply: { attribute: false },
        _query: { type: String, state: true },
        _category: { type: String, state: true },
        _detailId: { type: String, state: true },
    };
    declare onApply: ((document: FlowUITemplate['document']) => void) | null;
    declare _query: string;
    declare _category: string;
    declare _detailId: string;

    static override styles: CSSResultGroup = [PlatformModal.styles, pickerGridStyles, css`
        :host { --platform-modal-xl-body-min-block-size: min(72vh, 640px); }
        .gallery { display: grid; gap: var(--space-4); min-height: min(64vh, 560px); align-content: start; }
        .toolbar { display: grid; gap: var(--space-3); }
        .categories { overflow-x: auto; }
        .categories platform-segmented-control { min-width: max-content; }
        .detail { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(260px, 1fr); gap: var(--space-4); min-height: min(64vh, 560px); }
        .detail-preview { border: 1px solid var(--border-subtle); border-radius: var(--radius-lg); overflow: auto; background: var(--bg-secondary); padding: var(--space-4); }
        .detail-preview platform-flow-ui { display: block; pointer-events: none; }
        .detail-side { display: grid; gap: var(--space-3); align-content: start; }
        .detail-title { margin: 0; font-size: var(--text-lg); font-weight: var(--font-semibold); color: var(--text-primary); }
        .detail-desc { margin: 0; color: var(--text-secondary); line-height: var(--leading-normal); }
        .hint { margin: 0; font-size: var(--text-sm); color: var(--text-tertiary); }
        .detail-actions { display: flex; flex-wrap: wrap; gap: var(--space-2); justify-content: flex-end; }
        @media (max-width: 900px) { .detail { grid-template-columns: 1fr; } }
    `];
    private readonly _templates: ControllerFor<'flows/flow_ui_templates'>;

    constructor() {
        super();
        this.onApply = null;
        this.size = 'xl';
        this._query = '';
        this._category = 'all';
        this._detailId = '';
        this._templates = this.useOp('flows/flow_ui_templates');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this._templates.run({});
    }

    _items(): FlowUITemplate[] {
        const page = this._templates.lastResult;
        if (page === null) return [];
        const query = this._query.trim().toLowerCase();
        return page.items.filter(template => (this._category === 'all' || template.category === this._category)
            && (query === '' || template.title.toLowerCase().includes(query) || template.description.toLowerCase().includes(query)));
    }

    _apply(template: FlowUITemplate) {
        if (typeof this.onApply !== 'function') throw new Error('flows.interface_template: onApply callback is required');
        this.onApply(template.document);
        this.close();
    }

    override renderHeader() {
        return this._detailId === '' ? this.t('interface_editor.template_modal_title') : this.t('interface_editor.template_detail_title');
    }

    override renderBody() {
        if (this._templates.error !== null) {
            return html`<platform-empty-state icon="alert-triangle" title=${this.t('interface_editor.template_failed')}>
                <platform-button @click=${() => this._templates.run({})}>${this.t('flows_sidebar.retry')}</platform-button>
            </platform-empty-state>`;
        }
        if (this._detailId !== '') {
            const selected = this._templates.lastResult?.items.find(item => item.template_id === this._detailId);
            if (!selected) throw new Error('flows: selected template is missing');
            return this._renderDetail(selected);
        }
        return this._renderBrowse();
    }

    _renderBrowse() {
        const templates = this._items();
        return html`<div class="gallery">
            <div class="toolbar">
                <platform-modal-search-field layout="fill" .value=${this._query} placeholder=${this.t('interface_editor.template_search')}
                    @change=${(event: CustomEvent) => { this._query = event.detail.value; }}></platform-modal-search-field>
                <div class="categories">
                    <platform-segmented-control density="compact" .value=${this._category}
                        aria-label=${this.t('interface_editor.template_categories')}
                        .items=${Object.entries(CATEGORIES).map(([value, key]) => ({ value, label: this.t(key) }))}
                        @change=${(event: CustomEvent<{value: string}>) => { this._category = event.detail.value; }}
                    ></platform-segmented-control>
                </div>
            </div>
            ${this._templates.busy && templates.length === 0
                ? html`<platform-empty-state loading></platform-empty-state>`
                : templates.length === 0
                ? html`<platform-empty-state icon="search" title=${this.t('interface_editor.template_empty')}></platform-empty-state>`
                : html`<div class="picker-grid">
                    ${templates.map((template: FlowUITemplate) => html`<flows-interface-template-card .template=${template}
                        @template-select=${(event: CustomEvent) => { this._detailId = event.detail.templateId; }}></flows-interface-template-card>`)}
                </div>`}
        </div>`;
    }

    _renderDetail(template: FlowUITemplate) {
        return html`<div class="detail">
            <div class="detail-preview"><platform-flow-ui editing theme="auto" .initialDocument=${template.document} inert></platform-flow-ui></div>
            <div class="detail-side">
                <span class="category">${this.t(CATEGORIES[template.category])}</span>
                <h3 class="detail-title">${template.title}</h3>
                <p class="detail-desc">${template.description}</p>
                <p class="hint">${this.t('interface_editor.template_replace_hint')}</p>
                <div class="detail-actions">
                    <platform-button variant="ghost" @click=${() => { this._detailId = ''; }}>${this.t('interface_editor.template_back')}</platform-button>
                    <platform-button variant="primary" @click=${() => this._apply(template)}>${this.t('interface_editor.template_apply')}</platform-button>
                </div>
            </div>
        </div>`;
    }
}

customElements.define('flows-interface-template-modal', FlowsInterfaceTemplateModal);
registerModalKind(FlowsInterfaceTemplateModal.modalKind, 'flows-interface-template-modal');
