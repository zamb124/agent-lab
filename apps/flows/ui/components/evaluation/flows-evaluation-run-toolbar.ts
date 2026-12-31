import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import { rowMeta } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { toolbarShellStyles } from '@platform/lib/styles/shared/toolbar-shell.styles.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-price-chip.js';
import { iconCommandStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-segmented-control.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface EvaluationTemplate {
    id: string;
    category: string;
    icon: string;
    name: string;
    description: string;
}

function isEvaluationTemplate(value: unknown): value is EvaluationTemplate {
    return isPlainRecord(value)
        && typeof value.id === 'string'
        && typeof value.category === 'string'
        && typeof value.icon === 'string'
        && typeof value.name === 'string'
        && typeof value.description === 'string';
}

function stringValue(record: unknown, field: string) {
    if (!isPlainRecord(record)) {
        return '';
    }
    const value = record[field];
    return typeof value === 'string' ? value : '';
}

function numberValue(record: unknown, field: string) {
    if (!isPlainRecord(record)) {
        return 0;
    }
    const value = record[field];
    return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

function isRunning(run: unknown) {
    const state = stringValue(run, 'state');
    return state === 'queued' || state === 'running';
}

const EVALUATION_DOCS_HREF = '/documentation/scenarios/flows/eval-first-case/';

export class FlowsEvaluationRunToolbar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        branchId: { type: String },
        selectedSuite: { type: Object },
        selectedCase: { type: Object },
        selectedRun: { type: Object },
        caseTemplates: { type: Array },
        runScope: { type: String },
        trials: { type: Number },
        maxConcurrency: { type: Number },
        busy: { type: Boolean },
        _optionsOpen: { state: true },
        _templatesOpen: { state: true },
    }
    declare branchId: string;
    declare selectedSuite: Record<string, unknown> | null;
    declare selectedCase: Record<string, unknown> | null;
    declare selectedRun: Record<string, unknown> | null;
    declare caseTemplates: unknown[];
    declare runScope: string;
    declare trials: number;
    declare maxConcurrency: number;
    declare busy: boolean;
    declare _optionsOpen: boolean;
    declare _templatesOpen: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        toolbarShellStyles,
        css`
        ${priceActionStyles}
            :host {
                container: evaluation-toolbar / inline-size;
                display: block;
                min-width: 0;
                color: var(--text-primary);
            }

            .context {
                min-width: 0;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: 0 var(--space-2);
            }

            .context > platform-icon {
                color: var(--accent);
            }

            .context-main {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }

            .title {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                font-size: var(--text-sm);
                color: var(--text-primary);
                font-weight: var(--font-semibold);
            }

            .sub { ${rowMeta} }
            .context .options-toggle { display: none; }

            .templates {
                position: relative;
            }

            .scope-segment {
                flex: 1 0 12rem;
                min-width: 0;
            }

            .docs-link,
            .template-item {
                min-height: var(--flows-chrome-control-size);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-1);
                border-radius: var(--radius-full);
                border: 1px solid transparent;
                background: transparent;
                color: var(--text-secondary);
                font: inherit;
                font-size: var(--text-sm);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }

            .template-item:hover {
                color: var(--text-primary);
                background: var(--glass-solid-medium);
            }

            .numbers {
                padding: 0;
            }

            .stepper {
                min-height: var(--flows-chrome-control-size);
                min-width: 0;
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                align-items: center;
                gap: var(--space-1);
                padding-inline-start: var(--space-2);
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
                box-sizing: border-box;
                overflow: hidden;
            }

            .step-copy {
                min-width: 0;
                display: flex;
                flex-direction: column;
                justify-content: center;
                gap: 1px;
                line-height: 1;
            }

            .step-label {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1;
                font-weight: var(--font-semibold);
            }

            .step-value {
                color: var(--text-primary);
                font-size: var(--text-sm);
                line-height: 1;
                font-weight: var(--font-semibold);
            }

            .step-actions {
                display: flex;
                align-items: center;
            }

            .step-actions platform-button {
                color: var(--text-secondary);
            }

            .docs-link {
                padding: 0 var(--space-3);
                border-color: var(--border-subtle);
                background: var(--glass-solid-subtle);
                text-decoration: none;
            }

            .template-menu {
                position: absolute;
                right: 0;
                top: calc(100% + 8px);
                z-index: var(--z-dropdown);
                width: min(420px, calc(100vw - 32px));
                max-height: min(540px, calc(100vh - 128px));
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-2);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-strong);
                box-shadow: var(--glass-shadow-strong);
                overflow: auto;
            }

            .template-menu-head {
                display: flex;
                align-items: flex-start;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
            }

            .template-menu-title {
                display: flex;
                flex-direction: column;
                gap: 2px;
                min-width: 0;
            }

            .template-menu-title strong {
                font-size: var(--text-sm);
                color: var(--text-primary);
            }

            .template-menu-title span {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1.35;
            }

            .template-section {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }

            .template-section-title {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: 4px var(--space-2);
                color: var(--text-tertiary);
                font-size: 10px;
                font-weight: var(--font-semibold);
            }

            .template-item {
                width: 100%;
                min-height: 48px;
                text-align: left;
            }

            .template-copy {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }

            .template-name {
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .template-description {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: 1.35;
            }

            .status-pill {
                white-space: nowrap;
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                height: 30px;
                padding: 0 var(--space-2);
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                background: var(--glass-solid-subtle);
            }

            .status-pill[data-state="passed"] {
                color: var(--success);
                border-color: color-mix(in srgb, var(--success), transparent 58%);
            }

            .status-pill[data-state="failed"],
            .status-pill[data-state="cancelled"] {
                color: var(--error);
                border-color: color-mix(in srgb, var(--error), transparent 58%);
            }

            .status-pill[data-state="running"],
            .status-pill[data-state="queued"] {
                color: var(--warning);
                border-color: color-mix(in srgb, var(--warning), transparent 58%);
            }

            @container evaluation-toolbar (max-width: 767px) {
                .toolbar-shell > .context {
                    flex-basis: 100%;
                    padding: 0;
                }
                .context .options-toggle {
                    display: inline-flex;
                    margin-inline-start: auto;
                    flex: none;
                }
                .context > platform-icon, .context .sub:not([data-case]),
                .toolbar-shell:not([data-options-open]) :is(.templates, .scope) {
                    display: none;
                }
                .toolbar-shell .toolbar-group { gap: var(--space-1); }
                .toolbar-shell .scope { flex: 1 1 100%; }
                .scope-segment, .numbers { flex: 1 1 calc(100% - var(--control-height)); }
                .stepper { flex: 1 1 8.5rem; }
                .toolbar-shell > .actions { flex: 1 1 100%; }
                .toolbar-shell { gap: var(--space-1); }
                .toolbar-shell > :is(.templates, .scope) { order: 1; }
                .toolbar-shell:not(:has(.status-pill)) > .actions { flex: none; }
                .toolbar-shell:not(:has(.status-pill)) > .context { flex: 1 1 0; }
                .actions platform-button, .context .options-toggle {
                    ${iconCommandStyles}
                    width: var(--control-height);
                }
                .status-pill { margin-inline-end: auto; }
            }

            @media (max-width: 767px) {
                .template-menu {
                    position: fixed;
                    inset: var(--space-3);
                    width: auto;
                    max-height: none;
                }
            }
        `,
    ];

    constructor() {
        super();
        this.branchId = 'default';
        this.selectedSuite = null;
        this.selectedCase = null;
        this.selectedRun = null;
        this.caseTemplates = [];
        this.runScope = 'suite';
        this.trials = 1;
        this.maxConcurrency = 1;
        this.busy = false;
        this._optionsOpen = false;
        this._templatesOpen = false;
    }

    _setScope(scope: unknown) {
        if (typeof scope !== 'string' || scope.length === 0) {
            throw new Error('flows-evaluation-run-toolbar: scope required');
        }
        this.emit('scope-change', { scope });
    }

    _scopeItems(caseScopeDisabled: boolean) {
        return [
            {
                value: 'suite',
                label: this.t('evaluation.toolbar.scope_suite'),
                icon: 'database',
            },
            {
                value: 'selected_case',
                label: this.t('evaluation.toolbar.scope_case'),
                icon: 'target',
                disabled: caseScopeDisabled,
            },
        ];
    }

    _stepTrials(delta: number) {
        const next = Math.max(1, Math.trunc(this.trials) + delta);
        this.emit('options-change', { trials: next, max_concurrency: this.maxConcurrency });
    }

    _stepConcurrency(delta: number) {
        const next = Math.max(1, Math.trunc(this.maxConcurrency) + delta);
        this.emit('options-change', { trials: this.trials, max_concurrency: next });
    }

    _run() {
        this.emit('run-request', null);
    }

    _cancel() {
        const runId = stringValue(this.selectedRun, 'run_id');
        if (runId.length === 0) {
            return;
        }
        this.emit('cancel-request', { run_id: runId });
    }

    _reload() {
        this.emit('reload-request', null);
    }

    _toggleOptions() {
        this._optionsOpen = !this._optionsOpen;
        this._closeTemplates();
    }

    _toggleTemplates() {
        this._templatesOpen = !this._templatesOpen;
    }

    _closeTemplates() {
        this._templatesOpen = false;
    }

    _createFromTemplate(templateId: string) {
        this._templatesOpen = false;
        this.emit('template-create-request', { template_id: templateId });
    }

    override render(): TemplateResult {
        const suiteName = stringValue(this.selectedSuite, 'name');
        const caseName = stringValue(this.selectedCase, 'name');
        const runState = stringValue(this.selectedRun, 'state');
        const runActive = isRunning(this.selectedRun);
        const suiteDisabled = !this.selectedSuite || suiteName.length === 0;
        const caseScopeDisabled = !this.selectedCase || caseName.length === 0;
        const total = numberValue(this.selectedRun, 'total_cases');
        const passed = numberValue(this.selectedRun, 'passed_cases');
        const failed = numberValue(this.selectedRun, 'failed_cases');
        return html`
            <div class="toolbar-shell" ?data-options-open=${this._optionsOpen}>
                <div class="context toolbar-context">
                    <platform-icon name="science" size="18"></platform-icon>
                    <div class="context-main">
                        <div class="title">${suiteName.length > 0 ? suiteName : this.t('evaluation.toolbar.no_suite')}</div>
                        <div class="sub" ?data-case=${caseName.length > 0}>
                            ${this.t('evaluation.toolbar.branch')} ${this.branchId}
                            ${caseName.length > 0 ? html` · ${caseName}` : ''}
                        </div>
                    </div>
                    <platform-button toolbar class="options-toggle" variant="secondary" density="compact"
                        aria-expanded=${String(this._optionsOpen)}
                        aria-label=${this.t('evaluation.toolbar.options')}
                        title=${this.t('evaluation.toolbar.options')}
                        icon=${this._optionsOpen ? 'chevron-up' : this.runScope === 'selected_case' ? 'target' : 'settings'} icon-only
                        @click=${this._toggleOptions}></platform-button>
                </div>

                <div class="templates toolbar-group">
                    <a
                        class="docs-link"
                        href=${EVALUATION_DOCS_HREF}
                        target="_blank"
                        rel="noopener noreferrer"
                        title=${this.t('evaluation.toolbar.docs_title')}
                    >
                        <platform-icon name="book-open" size="14"></platform-icon>
                        ${this.t('evaluation.toolbar.docs')}
                    </a>
                    <platform-button toolbar variant="secondary" density="compact" ?disabled=${suiteDisabled || this.busy} @click=${this._toggleTemplates}>
                        <platform-icon name="plus" size="14"></platform-icon>
                        ${this.t('evaluation.templates.button')}
                    </platform-button>
                    <platform-help-hint
                        .text=${this.t('evaluation.hints.templates')}
                        .label=${this.t('evaluation.hints.templates_label')}
                        placement="bottom"
                    ></platform-help-hint>
                    ${this._templatesOpen ? this._renderTemplatesMenu() : ''}
                </div>

                <div class="scope toolbar-group motion-fade-in">
                    <div class="scope-segment">
                        <platform-segmented-control toolbar
                            full-width
                            density="compact"
                            .value=${this.runScope}
                            .items=${this._scopeItems(caseScopeDisabled)}
                            aria-label=${this.t('evaluation.toolbar.scope_aria')}
                            @change=${(event: CustomEvent) => this._setScope(event.detail.value)}
                        ></platform-segmented-control>
                    </div>
                    <platform-help-hint
                        .text=${this.t('evaluation.hints.run_scope')}
                        .label=${this.t('evaluation.hints.run_scope_label')}
                        placement="bottom"
                    ></platform-help-hint>
                    <div class="numbers toolbar-group">
                        ${this._renderStepper(this.t('evaluation.toolbar.trials'), this.trials, () => this._stepTrials(1), () => this._stepTrials(-1))}
                        ${this._renderStepper(this.t('evaluation.toolbar.concurrency'), this.maxConcurrency, () => this._stepConcurrency(1), () => this._stepConcurrency(-1))}
                    </div>
                    <platform-help-hint
                        .text=${this.t('evaluation.hints.run_options')}
                        .label=${this.t('evaluation.hints.run_options_label')}
                        placement="bottom"
                    ></platform-help-hint>
                </div>

                <div class="actions toolbar-group toolbar-actions">
                    ${runState.length > 0 ? html`
                        <span class="status-pill" data-state=${runState}>
                            <platform-icon name="activity" size="13"></platform-icon>
                            ${runState} · ${passed}/${total} · ${failed}
                        </span>
                    ` : ''}
                    <platform-button toolbar
                        variant="ghost"
                        icon-only
                        density="compact"
                        aria-label=${this.t('evaluation.toolbar.reload')}
                        @click=${this._reload}
                    >
                        <platform-icon name="refresh" size="14"></platform-icon>
                    </platform-button>
                    ${runActive ? html`
                        <platform-button toolbar variant="danger" density="compact" icon="square"
                            aria-label=${this.t('evaluation.toolbar.cancel')} ?disabled=${this.busy} @click=${this._cancel}></platform-button>
                    ` : html`
                        <span class="price-action">
                            <platform-button toolbar variant="primary" density="compact" icon-only icon="play"
                                aria-label=${this.t('evaluation.toolbar.run')} ?disabled=${suiteDisabled || this.busy} @click=${this._run}></platform-button>
                            <platform-price-chip action="evaluation" compact></platform-price-chip>
                        </span>
                    `}
                </div>
            </div>
        `;
    }

    _renderTemplatesMenu() {
        const templates = this.caseTemplates.filter(isEvaluationTemplate);
        const groups: Array<[string, string]> = [
            ['deterministic', this.t('evaluation.templates.group_deterministic')],
            ['quality', this.t('evaluation.templates.group_quality')],
            ['safety', this.t('evaluation.templates.group_safety')],
            ['trace', this.t('evaluation.templates.group_trace')],
            ['advanced', this.t('evaluation.templates.group_advanced')],
        ];
        return html`
            <div class="template-menu">
                <div class="template-menu-head">
                    <span class="template-menu-title">
                        <strong>${this.t('evaluation.templates.menu_title')}</strong>
                        <span>${this.t('evaluation.templates.menu_subtitle')}</span>
                    </span>
                    <platform-button
                        variant="ghost"
                        icon-only
                        density="compact"
                        title=${this.t('evaluation.templates.close')}
                        aria-label=${this.t('evaluation.templates.close')}
                        @click=${this._closeTemplates}
                    >
                        <platform-icon name="close" size="12"></platform-icon>
                    </platform-button>
                </div>
                ${groups.map(([groupId, label]) => this._renderTemplateGroup(groupId, label, templates))}
            </div>
        `;
    }

    _renderTemplateGroup(groupId: string, label: string, templates: readonly EvaluationTemplate[]) {
        const items = templates.filter((template) => template.category === groupId);
        if (items.length === 0) {
            return '';
        }
        return html`
            <section class="template-section">
                <div class="template-section-title">
                    <platform-icon name="list" size="12"></platform-icon>
                    ${label}
                </div>
                ${items.map((template) => this._renderTemplateItem(template))}
            </section>
        `;
    }

    _renderTemplateItem(template: EvaluationTemplate) {
        return html`
            <platform-button
                class="template-item"
                variant="ghost"
                block
                ?disabled=${this.busy}
                @click=${() => this._createFromTemplate(template.id)}
            >
                <platform-icon name=${template.icon} size="15"></platform-icon>
                <span class="template-copy">
                    <span class="template-name">${template.name}</span>
                    <span class="template-description">${template.description}</span>
                </span>
            </platform-button>
        `;
    }

    _renderStepper(label: string, value: unknown, increment: () => void, decrement: () => void) {
        return html`
            <div class="stepper">
                <span class="step-copy">
                    <span class="step-label">${label}</span>
                    <span class="step-value">${value}</span>
                </span>
                <span class="step-actions">
                    <platform-button variant="ghost" icon-only aria-label=${this.t('evaluation.toolbar.decrease', { label })} @click=${decrement}>
                        <platform-icon name="minus" size="14"></platform-icon>
                    </platform-button>
                    <platform-button variant="ghost" icon-only aria-label=${this.t('evaluation.toolbar.increase', { label })} @click=${increment}>
                        <platform-icon name="plus" size="14"></platform-icon>
                    </platform-button>
                </span>
            </div>
        `;
    }
}

customElements.define('flows-evaluation-run-toolbar', FlowsEvaluationRunToolbar);
