import { rowMeta } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import { iconCommandStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/platform-empty-state.js';
import { evaluationCatalogCategoryKey, evaluationCatalogNameKey } from '../../_helpers/evaluation-catalog-labels.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

function isRecord(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function asArray(value: unknown): unknown[] {
    if (!Array.isArray(value)) {
        return [];
    }
    const items: unknown[] = [];
    for (const item of value) {
        items.push(item);
    }
    return items;
}

function stringValue(record: unknown, field: string): string {
    if (!isRecord(record)) {
        return '';
    }
    const value = record[field];
    return typeof value === 'string' ? value : '';
}

function lower(value: string): string {
    return value.toLocaleLowerCase();
}

function enabledCount(cases: unknown): number {
    return asArray(cases).filter((item) => isRecord(item) && item.enabled === true).length;
}

export class FlowsEvaluationSuiteSidebar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        suites: { type: Array },
        cases: { type: Array },
        catalog: { type: Array },
        selectedSuiteId: { type: String },
        selectedCaseId: { type: String },
        activePanel: { type: String },
        _query: { state: true },
        _catalogOpen: { state: true },
    }
    declare suites: unknown[];
    declare cases: unknown[];
    declare catalog: unknown[];
    declare selectedSuiteId: string;
    declare selectedCaseId: string;
    declare activePanel: string;
    declare _query: string;
    declare private _catalogOpen: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                min-width: 0;
                min-height: 0;
                height: 100%;
                color: var(--text-primary);
            }

            .rail {
                width: var(--flows-side-panel-width);
                min-width: var(--flows-side-panel-min-width);
                max-width: var(--flows-side-panel-max-width);
                flex: 0 0 auto;
                display: flex;
                flex-direction: column;
                gap: 12px;
                padding: 12px;
                border-right: 1px solid color-mix(in srgb, var(--border-subtle), transparent 12%);
                background: color-mix(in srgb, var(--bg-surface), transparent 4%);
                box-sizing: border-box;
            }

            .section-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }

            .section-title {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0;
                font-weight: var(--font-semibold);
            }

            .section-title platform-help-hint {
                text-transform: none;
            }

            .scroll {
                flex: 1;
                min-height: 0;
                overflow: auto;
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                padding-right: 2px;
            }

            .suite-list,
            .case-list,
            .panel-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }

            article.row {
                appearance: none;
                margin: 0;
                font: inherit;
                box-sizing: border-box;
            }

            .row {
                width: 100%;
                display: grid;
                grid-template-columns: auto 1fr auto;
                align-items: center;
                gap: var(--space-2);
                min-height: var(--flows-sidebar-row-min-height);
                padding: var(--space-2);
                border-radius: var(--radius-md);
                border: 1px solid transparent;
                background: transparent;
                color: var(--text-secondary);
                text-align: left;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            .row:hover {
                color: var(--text-primary);
                background: var(--glass-solid-subtle);
            }

            .row[data-active="true"] {
                color: var(--text-primary);
                border-color: color-mix(in srgb, var(--accent), transparent 58%);
                background: color-mix(in srgb, var(--accent), transparent 90%);
                box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent), transparent 86%) inset;
            }

            .row-main {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }

            .row-title {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }

            .row-sub { ${rowMeta} }

            .badge {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                min-width: 22px;
                height: 22px;
                padding: 0 7px;
                border-radius: var(--radius-full);
                background: var(--glass-solid-medium);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
            }

            .section-head .catalog-toggle { display: none; }
            .catalog-head .badge { margin-inline-start: auto; }

            .catalog-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            .catalog-chip {
                min-width: 0;
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: 7px 9px;
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                overflow: hidden;
            }

            .catalog-chip span {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            @media (max-width: 1024px) {
                .rail {
                    width: var(--flows-side-panel-min-width);
                    padding: var(--space-3);
                }
            }

            @media (max-width: 767px) {
                .rail {
                    width: 100%;
                    min-width: 0;
                    max-width: none;
                    border-right: 0;
                    border-bottom: 1px solid var(--border-subtle);
                    max-height: 42dvh;
                    padding: var(--space-2);
                    gap: var(--space-2);
                }
                .section-head .catalog-toggle { display: inline-flex; }
                .catalog-head:not([data-open]) + .catalog-list { display: none; }
                .catalog-chip span { white-space: normal; overflow-wrap: anywhere; }
                .scroll { gap: var(--space-2); }
                .scroll[data-empty] {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    grid-auto-rows: max-content;
                }
                .scroll[data-empty] section:nth-child(n+3) { grid-column: 1 / -1; }
                .section-head { gap: var(--space-1); }
                .section-title { gap: var(--space-1); }
                .section-head platform-button {
                    ${iconCommandStyles}
                    flex: 0 0 var(--control-height);
                }
                .panel-list {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                }
                .panel-list .row {
                    grid-template-columns: auto minmax(0, 1fr);
                    gap: var(--space-1);
                    padding-inline: var(--space-1);
                    min-height: var(--control-height);
                }
                .panel-list .row > platform-icon:last-child { display: none; }
                .panel-list .row-title { white-space: normal; overflow-wrap: anywhere; }
            }
        `,
    ];

    constructor() {
        super();
        this.suites = [];
        this.cases = [];
        this.catalog = [];
        this.selectedSuiteId = '';
        this.selectedCaseId = '';
        this.activePanel = 'case';
        this._query = '';
        this._catalogOpen = false;
    }

    _filteredCases() {
        const query = lower(this._query.trim());
        if (query.length === 0) {
            return asArray(this.cases);
        }
        return asArray(this.cases).filter((item) => {
            const name = lower(stringValue(item, 'name'));
            const description = lower(stringValue(item, 'description'));
            return name.includes(query) || description.includes(query);
        });
    }

    _selectSuite(suiteId: string) {
        this.emit('suite-select', { suite_id: suiteId });
    }

    _selectCase(caseId: string) {
        this.emit('case-select', { case_id: caseId });
    }

    _selectPanel(panel: string) {
        this.emit('panel-select', { panel });
    }

    _createSuite() {
        this.emit('suite-create', null);
    }

    _createCase() {
        this.emit('case-create', null);
    }

    _onSearchChange(event: CustomEvent) {
        const rawValue = event.detail?.value;
        if (typeof rawValue !== 'string') {
            throw new TypeError('FlowsEvaluationSuiteSidebar._onSearchChange: string detail.value required');
        }
        this._query = rawValue;
    }

    _onSelectableKeydown(event: KeyboardEvent, handler: (this: FlowsEvaluationSuiteSidebar) => void) {
        if (event.key !== 'Enter' && event.key !== ' ') {
            return;
        }
        event.preventDefault();
        handler.call(this);
    }

    override render(): TemplateResult {
        const suites = asArray(this.suites);
        const cases = this._filteredCases();
        const catalog = asArray(this.catalog);
        return html`
            <aside class="rail">
                ${this.cases.length || this._query ? html`<platform-modal-search-field
                    layout="fill"
                    .value=${this._query}
                    placeholder=${this.t('evaluation.sidebar.search')}
                    @change=${this._onSearchChange}
                ></platform-modal-search-field>` : nothing}

                <div class="scroll" ?data-empty=${!suites.length && !this.cases.length && !this._query}>
                    <section>
                        <div class="section-head">
                            <div class="section-title">
                                <platform-icon name="database" size="14"></platform-icon>
                                ${this.t('evaluation.sidebar.suites')}
                                <platform-help-hint
                                    .text=${this.t('evaluation.hints.sidebar_suites')}
                                    .label=${this.t('evaluation.hints.sidebar_suites_label')}
                                    placement="bottom"
                                ></platform-help-hint>
                            </div>
                            ${this._renderCreateAction(this.t('evaluation.sidebar.new_suite'), suites.length === 0, this._createSuite)}
                        </div>
                        <div class="suite-list">
                            ${suites.map((suiteItem) => this._renderSuite(suiteItem))}
                        </div>
                    </section>

                    <section>
                        <div class="section-head">
                            <div class="section-title">
                                <platform-icon name="list-checks" size="14"></platform-icon>
                                ${this.t('evaluation.sidebar.cases')}
                                <platform-help-hint
                                    .text=${this.t('evaluation.hints.sidebar_cases')}
                                    .label=${this.t('evaluation.hints.sidebar_cases_label')}
                                    placement="bottom"
                                ></platform-help-hint>
                            </div>
                            ${this._renderCreateAction(this.t('evaluation.sidebar.new_case'), cases.length === 0, this._createCase)}
                        </div>
                        <div class="case-list">
                            ${!cases.length && this._query.trim() ? this._renderEmpty(this.t('evaluation.sidebar.no_matches')) : nothing}
                            ${cases.map((caseItem) => this._renderCase(caseItem))}
                        </div>
                    </section>

                    <section>
                        <div class="section-head">
                            <div class="section-title">
                                <platform-icon name="layers" size="14"></platform-icon>
                                ${this.t('evaluation.sidebar.workspace')}
                                <platform-help-hint
                                    .text=${this.t('evaluation.hints.sidebar_workspace')}
                                    .label=${this.t('evaluation.hints.sidebar_workspace_label')}
                                    placement="bottom"
                                ></platform-help-hint>
                            </div>
                        </div>
                        <div class="panel-list">
                            ${this._renderPanel('case', 'edit', this.t('evaluation.panels.case'))}
                            ${this._renderPanel('compare', 'git-compare', this.t('evaluation.panels.compare'))}
                            ${this._renderPanel('trace', 'activity', this.t('evaluation.panels.trace'))}
                            ${this._renderPanel('monitoring', 'shield', this.t('evaluation.panels.monitoring'))}
                        </div>
                    </section>

                    <section>
                        <div class="section-head catalog-head" ?data-open=${this._catalogOpen}>
                            <div class="section-title">
                                <platform-icon name="sparkles" size="14"></platform-icon>
                                ${this.t('evaluation.sidebar.evaluator_pack')}
                                <platform-help-hint
                                    .text=${this.t('evaluation.hints.sidebar_evaluators')}
                                    .label=${this.t('evaluation.hints.sidebar_evaluators_label')}
                                    placement="bottom"
                                ></platform-help-hint>
                            </div>
                            <span class="badge">${catalog.length}</span>
                            <platform-button class="catalog-toggle" variant="ghost" icon-only
                                icon=${this._catalogOpen ? 'chevron-up' : 'chevron-down'}
                                aria-label=${this.t('evaluation.sidebar.evaluator_pack')}
                                aria-expanded=${String(this._catalogOpen)} aria-controls="catalog"
                                @click=${() => { this._catalogOpen = !this._catalogOpen; }}
                            ></platform-button>
                        </div>
                        <div class="catalog-list motion-fade-in" id="catalog">
                            ${catalog.length > 0 ? catalog.map((item) => this._renderCatalogChip(item)) : this._renderEmpty(this.t('evaluation.sidebar.empty_catalog'))}
                        </div>
                    </section>
                </div>
            </aside>
        `;
    }

    _renderSuite(suite: unknown) {
        const suiteId = stringValue(suite, 'suite_id');
        const name = stringValue(suite, 'name');
        const description = stringValue(suite, 'description');
        const active = suiteId === this.selectedSuiteId;
        return html`
            <article
                class="row"
                tabindex="0"
                role="button"
                data-active=${active ? 'true' : 'false'}
                @click=${() => this._selectSuite(suiteId)}
                @keydown=${(event: KeyboardEvent) => this._onSelectableKeydown(event, () => this._selectSuite(suiteId))}
            >
                <platform-icon name="folder" size="15"></platform-icon>
                <span class="row-main">
                    <span class="row-title">${name}</span>
                    <span class="row-sub">${description}</span>
                </span>
                <span class="badge">${enabledCount(this.cases)}</span>
            </article>
        `;
    }

    _renderCase(testCase: unknown) {
        if (!isRecord(testCase)) {
            throw new Error('flows-evaluation-suite-sidebar: case must be an object');
        }
        const caseId = stringValue(testCase, 'case_id');
        const name = stringValue(testCase, 'name');
        const tags = asArray(testCase.tags);
        const tagLabels: string[] = [];
        for (const tag of tags) {
            if (typeof tag !== 'string') {
                throw new Error('flows-evaluation-suite-sidebar: case tag must be a string');
            }
            tagLabels.push(tag);
        }
        const subtitle = tagLabels.length > 0 ? tagLabels.join(', ') : this.t('evaluation.sidebar.case_no_tags');
        const active = caseId === this.selectedCaseId;
        return html`
            <article
                class="row"
                tabindex="0"
                role="button"
                data-active=${active ? 'true' : 'false'}
                @click=${() => this._selectCase(caseId)}
                @keydown=${(event: KeyboardEvent) => this._onSelectableKeydown(event, () => this._selectCase(caseId))}
            >
                <platform-icon name=${testCase.enabled === true ? 'check-circle' : 'circle'} size="15"></platform-icon>
                <span class="row-main">
                    <span class="row-title">${name}</span>
                    <span class="row-sub">${subtitle}</span>
                </span>
                <span class="badge">${asArray(testCase.turns).length}</span>
            </article>
        `;
    }

    _renderPanel(panel: string, icon: string, label: string) {
        const active = panel === this.activePanel;
        return html`
            <article
                class="row"
                tabindex="0"
                role="button"
                data-active=${active ? 'true' : 'false'}
                @click=${() => this._selectPanel(panel)}
                @keydown=${(event: KeyboardEvent) => this._onSelectableKeydown(event, () => this._selectPanel(panel))}
            >
                <platform-icon name=${icon} size="15"></platform-icon>
                <span class="row-main">
                    <span class="row-title">${label}</span>
                </span>
                <platform-icon name="chevron-right" size="14"></platform-icon>
            </article>
        `;
    }

    _renderCatalogChip(item: unknown) {
        const evaluatorId = stringValue(item, 'evaluator_id');
        const category = stringValue(item, 'category');
        const name = this.t(evaluationCatalogNameKey(evaluatorId));
        return html`
            <span class="catalog-chip" title=${name}>
                <platform-icon name="badge-check" size="13"></platform-icon>
                <span>${this.t(evaluationCatalogCategoryKey(category))}: ${name}</span>
            </span>
        `;
    }

    _renderEmpty(message: string) {
        return html`<platform-empty-state title=${message}></platform-empty-state>`;
    }

    private _renderCreateAction(label: string, empty: boolean, create: () => void) {
        return html`
            <platform-button variant=${empty ? 'secondary' : 'ghost'} density="compact"
                icon="plus" ?icon-only=${!empty} aria-label=${label} @click=${create}></platform-button>
        `;
    }
}

customElements.define('flows-evaluation-suite-sidebar', FlowsEvaluationSuiteSidebar);
