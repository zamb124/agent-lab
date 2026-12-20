/**
 * flows-code-examples-modal — библиотека примеров кода в три колонки:
 * категории слева, примеры выбранной категории в центре, подробности и предпросмотр
 * кода справа. Поиск фильтрует примеры сквозь все категории.
 *
 * Данные — op `flows/code_templates` (backend-каталог, язык ноды). Вставка —
 * обязательный callback `onInsert(code, parametersSchema)`: workbench вставляет код в позицию
 * курсора редактора и закрывает модалку.
 */

import type { OpController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/platform-empty-state.js';
import '../components/editors/flows-code-editor.js';
import {
    flowCodeLanguageLabel,
    flowCodeMirrorLanguage,
    normalizeFlowCodeLanguage,
} from '../_helpers/flows-code-languages.js';
import { panelShellStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface ExampleTemplate {
    id: string;
    name: string;
    description: string;
    code: string;
    category: string;
    tags: string[];
    language: string;
    parametersSchema: Record<string, unknown> | null;
}

interface ExampleCategory {
    id: string;
    title: string;
    description: string;
}

function _requireString(value: unknown, label: string): string {
    if (typeof value !== 'string' || value.length === 0) {
        throw new Error(`flows.code_examples: ${label} required`);
    }
    return value;
}

function parseTemplate(raw: unknown): ExampleTemplate {
    if (!isPlainRecord(raw)) {
        throw new Error('flows.code_examples: template must be an object');
    }
    const tags = raw.tags;
    return {
        id: _requireString(raw.id, 'template.id'),
        name: _requireString(raw.name, 'template.name'),
        description: typeof raw.description === 'string' ? raw.description : '',
        code: _requireString(raw.code, 'template.code'),
        category: _requireString(raw.category, 'template.category'),
        tags: Array.isArray(tags) ? tags.filter((tag): tag is string => typeof tag === 'string') : [],
        language: _requireString(raw.language, 'template.language'),
        parametersSchema: isPlainRecord(raw.parameters_schema) ? raw.parameters_schema : null,
    };
}

function parseCategory(raw: unknown): ExampleCategory {
    if (!isPlainRecord(raw)) {
        throw new Error('flows.code_examples: category must be an object');
    }
    return {
        id: _requireString(raw.id, 'category.id'),
        title: _requireString(raw.title, 'category.title'),
        description: typeof raw.description === 'string' ? raw.description : '',
    };
}

function parseTemplatesResult(result: unknown): { templates: ExampleTemplate[]; categories: ExampleCategory[] } {
    if (!isPlainRecord(result)) {
        throw new Error('flows.code_examples: templates result required');
    }
    if (!Array.isArray(result.templates)) {
        throw new Error('flows.code_examples: templates array required');
    }
    const categoriesRaw = result.categories;
    return {
        templates: result.templates.map(parseTemplate),
        categories: Array.isArray(categoriesRaw) ? categoriesRaw.map(parseCategory) : [],
    };
}

function _lower(value: unknown): string {
    return typeof value === 'string' ? value.toLowerCase() : '';
}

function sortTemplates(templates: readonly ExampleTemplate[]): ExampleTemplate[] {
    return [...templates].sort((a, b) => {
        const aPopular = a.tags.includes('popular') ? 0 : 1;
        const bPopular = b.tags.includes('popular') ? 0 : 1;
        if (aPopular !== bPopular) {
            return aPopular - bPopular;
        }
        return a.name.localeCompare(b.name);
    });
}

function sortTemplatesAll(templates: readonly ExampleTemplate[]): ExampleTemplate[] {
    // Витрина «Все примеры»: популярное сверху, curated- и capability-примеры
    // раньше автогенерированных platform tools — сигнал важнее шума каталога.
    return [...templates].sort((a, b) => {
        const aPopular = a.tags.includes('popular') ? 0 : 1;
        const bPopular = b.tags.includes('popular') ? 0 : 1;
        if (aPopular !== bPopular) {
            return aPopular - bPopular;
        }
        const aTools = a.category === 'platform_tools' ? 1 : 0;
        const bTools = b.category === 'platform_tools' ? 1 : 0;
        if (aTools !== bTools) {
            return aTools - bTools;
        }
        return a.name.localeCompare(b.name);
    });
}

export class FlowsCodeExamplesModal extends PlatformModal {
    static modalKind = 'flows.code_examples';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        language: { type: String },
        onInsert: { attribute: false },
        _search: { state: true },
        _activeCategory: { state: true },
        _selectedId: { state: true },
    }
    declare language: string;
    declare onInsert: ((code: string, parametersSchema: Record<string, unknown> | null) => void) | null;
    declare _search: string;
    declare _activeCategory: string;
    declare _selectedId: string;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        panelShellStyles,
        css`
            .examples-layout {
                display: grid;
                grid-template-columns: 210px 300px minmax(0, 1fr);
                align-items: stretch;
                min-height: min(70vh, 720px);
                max-height: min(80vh, 860px);
            }
            .examples-categories {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                padding: var(--space-3) var(--space-2);
                border-radius: var(--radius-md) 0 0 var(--radius-md);
                overflow: auto;
            }
            .examples-category {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                width: 100%;
                padding: var(--space-2) var(--space-3);
                border: none;
                border-radius: var(--radius-md);
                background: transparent;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                cursor: pointer;
                user-select: none;
                transition: background var(--motion-duration-micro), color var(--motion-duration-micro);
            }
            .examples-category:hover {
                background: var(--glass-tint-medium);
                color: var(--text-primary);
            }
            .examples-category[data-active='true'] {
                background: var(--accent-soft, var(--glass-tint-medium));
                color: var(--accent);
                font-weight: var(--font-semibold);
            }
            .examples-category:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: -2px;
            }
            .examples-category-count {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                background: var(--glass-tint-medium);
                border-radius: var(--radius-full, 999px);
                padding: 0 var(--space-2);
                line-height: 1.6;
            }
            .examples-category[data-active='true'] .examples-category-count {
                color: var(--accent);
            }
            .examples-list-col {
                display: flex;
                flex-direction: column;
                min-height: 0;
                border-inline-start: 1px solid var(--border-subtle);
            }
            .examples-search {
                padding: var(--space-3) var(--space-3) var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
                flex-shrink: 0;
            }
            .examples-list {
                flex: 1;
                min-height: 0;
                overflow: auto;
                padding: var(--space-2);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .examples-card {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                width: 100%;
                padding: var(--space-3);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-tint-subtle, transparent);
                color: var(--text-primary);
                cursor: pointer;
                user-select: none;
                transition: border-color var(--motion-duration-micro), background var(--motion-duration-micro), transform var(--motion-duration-micro);
            }
            .examples-card:hover {
                border-color: var(--accent);
                background: var(--glass-tint-medium);
                transform: translateY(-1px);
            }
            .examples-card[data-active='true'] {
                border-color: var(--accent);
                background: var(--accent-soft, var(--glass-tint-medium));
                box-shadow: 0 0 0 1px var(--accent) inset;
            }
            .examples-card:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: -2px;
            }
            .examples-card-title-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .examples-card-title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                flex: 1;
                min-width: 0;
            }
            .examples-card-popular {
                color: var(--accent);
                flex-shrink: 0;
            }
            .examples-card-description {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                display: -webkit-box;
                -webkit-line-clamp: 2;
                -webkit-box-orient: vertical;
                overflow: hidden;
            }
            .examples-card-category {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .examples-detail {
                display: flex;
                flex-direction: column;
                min-width: 0;
                min-height: 0;
                border-inline-start: 1px solid var(--border-subtle);
            }
            .examples-detail-empty {
                flex: 1;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-4);
            }
            .examples-detail-head {
                padding: var(--space-3) var(--space-4) var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
                flex-shrink: 0;
            }
            .examples-detail-title-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .examples-detail-title {
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                flex: 1;
                min-width: 0;
            }
            .examples-popular-badge {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                font-size: var(--text-xs);
                color: var(--accent);
                background: var(--accent-soft, var(--glass-tint-medium));
                border-radius: var(--radius-full, 999px);
                padding: var(--space-1) var(--space-2);
                flex-shrink: 0;
            }
            .examples-detail-description {
                margin-top: var(--space-2);
                font-size: var(--text-sm);
                color: var(--text-secondary);
                line-height: 1.5;
            }
            .examples-detail-tags {
                margin-top: var(--space-2);
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
            }
            .examples-tag {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                background: var(--glass-tint-medium);
                border-radius: var(--radius-sm);
                padding: 0 var(--space-2);
                line-height: 1.7;
            }
            .examples-detail-inputs {
                display: flex;
                flex-direction: column;
                gap: 6px;
                margin-bottom: 12px;
            }
            .examples-inputs-list {
                display: flex;
                flex-direction: column;
                gap: 4px;
            }
            .examples-input-row {
                display: flex;
                flex-wrap: wrap;
                align-items: baseline;
                gap: 6px;
                padding: 6px 10px;
                border-radius: var(--radius-md);
                background: var(--glass-solid-subtle);
                font-size: 12px;
                line-height: 1.4;
            }
            .examples-input-name {
                font-family: var(--font-mono);
                font-weight: 600;
                color: var(--accent);
            }
            .examples-input-type {
                font-size: 10px;
                padding: 1px 6px;
                border-radius: var(--radius-full);
                background: var(--accent-subtle);
                color: var(--accent);
            }
            .examples-input-title {
                font-weight: 500;
            }
            .examples-input-description {
                flex-basis: 100%;
                color: var(--text-secondary);
            }
            .examples-detail-code {
                flex: 1;
                min-height: 0;
                padding: var(--space-3) var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .examples-code-label {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
                flex-shrink: 0;
            }
            .examples-code-preview {
                flex: 1;
                min-height: 0;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                overflow: hidden;
                display: flex;
                flex-direction: column;
            }
            .examples-code-preview flows-code-editor {
                flex: 1;
                min-height: 0;
            }
            .examples-detail-actions {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                border-top: 1px solid var(--border-subtle);
                flex-shrink: 0;
            }
            .examples-insert-hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .examples-loading {
                grid-column: 1 / -1;
                display: flex;
                align-items: center;
                justify-content: center;
                min-height: 40vh;
            }
            .modal-content:has(.examples-layout) {
                container: examples / inline-size;
            }
            @container examples (max-width: 54rem) {
                .examples-layout {
                    grid-template-columns: minmax(0, 1fr);
                    grid-template-rows: auto clamp(12rem, 28dvh, 18rem) auto;
                    max-height: none;
                }
                .examples-categories {
                    flex-direction: row;
                    padding: var(--space-1);
                    border-radius: var(--radius-md);
                }
                .examples-category {
                    flex: none;
                    width: auto;
                    min-height: var(--platform-bottom-nav-tap-target);
                }
                .examples-list-col,
                .examples-detail {
                    min-width: 0;
                    border-inline-start: none;
                    border-bottom: 1px solid var(--border-subtle);
                }
                .examples-card {
                    flex-shrink: 0;
                }
                .examples-detail-title-row,
                .examples-detail-actions {
                    flex-wrap: wrap;
                }
                .examples-detail-code {
                    min-height: clamp(14rem, 36dvh, 25rem);
                }
            }
        `,
    ];
    private _templatesOp: OpController;

    constructor() {
        super();
        this.size = 'full';
        this.language = 'python';
        this.onInsert = null;
        this._search = '';
        this._activeCategory = '';
        this._selectedId = '';
        this._templatesOp = this.useOp('flows/code_templates');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open') && this.open) {
            this._search = '';
            this._activeCategory = '';
            this._selectedId = '';
            void this._load();
        }
    }

    _language() {
        return normalizeFlowCodeLanguage(this.language);
    }

    async _load() {
        await this._templatesOp.run({ language: this._language() });
    }

    _catalog(): { templates: ExampleTemplate[]; categories: ExampleCategory[] } {
        return parseTemplatesResult(this._templatesOp.lastResult);
    }

    _visibleTemplates(): ExampleTemplate[] {
        const { templates } = this._catalog();
        const query = _lower(this._search).trim();
        if (query.length > 0) {
            return sortTemplates(
                templates.filter((template) => {
                    const haystack = `${template.name}\n${template.description}\n${template.tags.join(' ')}\n${template.code}`.toLowerCase();
                    return haystack.includes(query);
                }),
            );
        }
        const active = this._resolvedActiveCategory();
        if (active === 'all') {
            return sortTemplatesAll(templates);
        }
        return sortTemplates(templates.filter((template) => template.category === active));
    }

    _resolvedActiveCategory(): string {
        if (this._activeCategory.length > 0) {
            return this._activeCategory;
        }
        return 'all';
    }

    _categoryTitle(categoryId: string): string {
        const { categories } = this._catalog();
        const hit = categories.find((category) => category.id === categoryId);
        return hit !== undefined ? hit.title : categoryId;
    }

    _categoryCount(categoryId: string): number {
        const { templates } = this._catalog();
        if (categoryId === 'all') {
            return templates.length;
        }
        return templates.filter((template) => template.category === categoryId).length;
    }

    _selectedTemplate(): ExampleTemplate | null {
        const visible = this._visibleTemplates();
        if (this._selectedId.length > 0) {
            const hit = visible.find((template) => template.id === this._selectedId);
            if (hit !== undefined) {
                return hit;
            }
            const { templates } = this._catalog();
            const anywhere = templates.find((template) => template.id === this._selectedId);
            if (anywhere !== undefined) {
                return anywhere;
            }
        }
        const first = visible[0];
        return first !== undefined ? first : null;
    }

    _onSearchInput(e: CustomEvent) {
        this._search = typeof e.detail?.value === 'string' ? e.detail.value : '';
        this._selectedId = '';
    }

    _selectCategory(categoryId: string) {
        this._activeCategory = categoryId;
        this._search = '';
        this._selectedId = '';
    }

    _selectTemplate(template: ExampleTemplate) {
        this._selectedId = template.id;
    }

    _onCardKeydown(event: KeyboardEvent, template: ExampleTemplate) {
        if (event.key === 'Enter') {
            event.preventDefault();
            this._insertTemplate(template);
            return;
        }
        if (event.key === ' ') {
            event.preventDefault();
            this._selectTemplate(template);
        }
    }

    _insertTemplate(template: ExampleTemplate) {
        if (typeof this.onInsert !== 'function') {
            throw new Error('flows.code_examples: onInsert callback is required');
        }
        this.onInsert(template.code, template.parametersSchema);
    }

    override renderHeader() {
        return `${this.t('code_examples_modal.title')} · ${flowCodeLanguageLabel(this._language())}`;
    }

    _renderCategories(): TemplateResult {
        const { categories, templates } = this._catalog();
        const active = this._resolvedActiveCategory();
        const baseIds = categories.length > 0
            ? categories.map((category) => ({ id: category.id, title: category.title }))
            : [...new Set(templates.map((template) => template.category))].map((id) => ({ id, title: id }));
        const ids = [{ id: 'all', title: this.t('code_examples_modal.category_all') }, ...baseIds];
        return html`
            <nav class="examples-categories content-panel" aria-label=${this.t('code_examples_modal.categories_aria')}>
                ${ids.map(({ id, title }) => html`
                    <div
                        class="examples-category"
                        role="button"
                        tabindex="0"
                        data-active=${id === active && this._search.trim().length === 0 ? 'true' : 'false'}
                        title=${title}
                        @click=${() => this._selectCategory(id)}
                        @keydown=${(event: KeyboardEvent) => {
                            if (event.key === 'Enter' || event.key === ' ') {
                                event.preventDefault();
                                this._selectCategory(id);
                            }
                        }}
                    >
                        <span>${title}</span>
                        <span class="examples-category-count">${this._categoryCount(id)}</span>
                    </div>
                `)}
            </nav>
        `;
    }

    _renderCard(template: ExampleTemplate, selected: ExampleTemplate | null): TemplateResult {
        const isPopular = template.tags.includes('popular');
        const isActive = selected !== null && selected.id === template.id;
        return html`
            <div
                class="examples-card"
                role="button"
                tabindex="0"
                data-active=${isActive ? 'true' : 'false'}
                title=${template.name}
                @click=${() => this._selectTemplate(template)}
                @dblclick=${() => this._insertTemplate(template)}
                @keydown=${(event: KeyboardEvent) => this._onCardKeydown(event, template)}
            >
                <span class="examples-card-title-row">
                    <span class="examples-card-title">${template.name}</span>
                    ${isPopular
                        ? html`<platform-icon class="examples-card-popular" name="star" size="13"></platform-icon>`
                        : nothing}
                </span>
                ${template.description.length > 0
                    ? html`<span class="examples-card-description">${template.description}</span>`
                    : nothing}
                ${this._search.trim().length > 0
                    ? html`<span class="examples-card-category">${this._categoryTitle(template.category)}</span>`
                    : nothing}
            </div>
        `;
    }

    _renderList(): TemplateResult {
        const visible = this._visibleTemplates();
        const selected = this._selectedTemplate();
        const searching = this._search.trim().length > 0;
        return html`
            <div class="examples-list-col">
                <div class="examples-search">
                    <platform-modal-search-field
                        layout="fill"
                        .value=${this._search}
                        placeholder=${this.t('code_examples_modal.search_placeholder')}
                        @change=${this._onSearchInput}
                    ></platform-modal-search-field>
                </div>
                <div class="examples-list" role="listbox" aria-label=${this.t('code_examples_modal.list_aria')}>
                    ${visible.length === 0
                        ? html`<platform-empty-state
                            icon="search"
                            title=${searching
                                ? this.t('code_examples_modal.empty_search')
                                : this.t('code_examples_modal.empty_category')}
                        ></platform-empty-state>`
                        : visible.map((template) => this._renderCard(template, selected))}
                </div>
            </div>
        `;
    }

    /**
     * Входы примера из parameters_schema: пользователь видит контракт args
     * до вставки — какие ключи читает код и зачем.
     */
    _renderInputs(template: ExampleTemplate): TemplateResult | typeof nothing {
        const schema = template.parametersSchema;
        if (!isPlainRecord(schema)) {
            return nothing;
        }
        const properties = schema.properties;
        if (!isPlainRecord(properties)) {
            return nothing;
        }
        const entries = Object.entries(properties).filter(
            (entry): entry is [string, Record<string, unknown>] =>
                typeof entry[1] === 'object' && entry[1] !== null && !Array.isArray(entry[1]),
        );
        if (entries.length === 0) {
            return nothing;
        }
        return html`
            <div class="examples-detail-inputs">
                <span class="examples-code-label">${this.t('code_examples_modal.inputs_label')}</span>
                <div class="examples-inputs-list">
                    ${entries.map(([name, spec]) => {
                        const title = typeof spec.title === 'string' && spec.title.length > 0 ? spec.title : name;
                        const description = typeof spec.description === 'string' ? spec.description : '';
                        const type = typeof spec.type === 'string' ? spec.type : 'any';
                        return html`
                            <div class="examples-input-row">
                                <code class="examples-input-name">${name}</code>
                                <span class="examples-input-type">${type}</span>
                                <span class="examples-input-title">${title}</span>
                                ${description.length > 0
                                    ? html`<span class="examples-input-description">${description}</span>`
                                    : nothing}
                            </div>
                        `;
                    })}
                </div>
            </div>
        `;
    }

    _renderDetail(): TemplateResult {
        const selected = this._selectedTemplate();
        if (selected === null) {
            return html`
                <div class="examples-detail">
                    <div class="examples-detail-empty">
                        <platform-empty-state
                            icon="code"
                            title=${this.t('code_examples_modal.empty_selection')}
                        ></platform-empty-state>
                    </div>
                </div>
            `;
        }
        const isPopular = selected.tags.includes('popular');
        const visibleTags = selected.tags.filter((tag) => tag !== 'popular');
        return html`
            <div class="examples-detail" aria-label=${this.t('code_examples_modal.detail_aria')}>
                <div class="examples-detail-head">
                    <div class="examples-detail-title-row">
                        <span class="examples-detail-title">${selected.name}</span>
                        ${isPopular
                            ? html`<span class="examples-popular-badge">
                                <platform-icon name="star" size="12"></platform-icon>
                                ${this.t('code_examples_modal.popular')}
                            </span>`
                            : nothing}
                    </div>
                    ${selected.description.length > 0
                        ? html`<div class="examples-detail-description">${selected.description}</div>`
                        : nothing}
                    ${visibleTags.length > 0
                        ? html`<div class="examples-detail-tags">
                            ${visibleTags.map((tag) => html`<span class="examples-tag">${tag}</span>`)}
                        </div>`
                        : nothing}
                </div>
                ${this._renderInputs(selected)}
                <div class="examples-detail-code">
                    <span class="examples-code-label">${this.t('code_examples_modal.code_label')}</span>
                    <div class="examples-code-preview">
                        <flows-code-editor
                            language=${flowCodeMirrorLanguage(selected.language)}
                            .value=${selected.code}
                            .readonly=${true}
                            .disableLsp=${true}
                            .showToolbar=${false}
                            .lineWrapping=${false}
                        ></flows-code-editor>
                    </div>
                </div>
                <div class="examples-detail-actions">
                    <span class="examples-insert-hint">${this.t('code_examples_modal.insert_hint')}</span>
                    <platform-button
                        variant="primary"
                        density="compact"
                        aria-label=${this.t('code_examples_modal.insert')}
                        @click=${() => this._insertTemplate(selected)}
                    >
                        <platform-icon name="import" size="15"></platform-icon>
                        ${this.t('code_examples_modal.insert')}
                    </platform-button>
                </div>
            </div>
        `;
    }

    override renderBody() {
        if (this._templatesOp.busy && this._templatesOp.lastResult === null) {
            return html`<div class="examples-loading"><platform-spinner></platform-spinner></div>`;
        }
        if (this._templatesOp.error !== null && this._templatesOp.lastResult === null) {
            return html`
                <div class="examples-loading">
                    <platform-empty-state
                        icon="alert-triangle"
                        title=${this.t('code_examples_modal.error_title')}
                    ></platform-empty-state>
                </div>
            `;
        }
        return html`
            <div class="examples-layout">
                ${this._renderCategories()}
                ${this._renderList()}
                ${this._renderDetail()}
            </div>
        `;
    }
}

customElements.define('flows-code-examples-modal', FlowsCodeExamplesModal);
registerModalKind(FlowsCodeExamplesModal.modalKind, 'flows-code-examples-modal');
