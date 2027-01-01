/**
 * flows-code-workbench — общий UI редактирования inline-кода для code-ноды и code-ресурса.
 *
 * variant `node` / `tool`: вкладки Код / Схема (parameters_schema JSON).
 * variant `resource`: вкладки Код / Параметры (язык).
 */

import type { CodePreview } from '@platform/lib/components/platform-draft-review.js';
import '@platform/lib/components/platform-draft-review.js';
import type { ExecutionIssues } from '../../_helpers/node-test-run-registry.js';
import { actionRow } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/platform-price-chip.js';
import { codeValidationStyles } from '@platform/lib/components/code-validation-status.js';
import { CodeEntrypoint } from '../common/code-entrypoint.js';
import { CodeValidation, validationStatus } from '../common/code-validation.js';
import { watchCodeAllowance } from '../../_helpers/code-allowance.js';
import { renderSandboxTime, sandboxTimeStyles } from '@platform/lib/components/sandbox-time.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { FlowsCodeEditor } from './flows-code-editor.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/schema/platform-schema-editor.js';
import { ref } from 'lit/directives/ref.js';
import { toolbarPopup, toolbarStyles, toolbarWidth } from '../common/code-toolbar.js';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import {
    FLOW_CODE_LANGUAGES,
    flowCodeLanguageOptions,
    flowCodeLanguageLabel,
    flowCodeLanguageIconName,
    flowCodeMirrorLanguage,
    isKnownStarterCode,
    normalizeFlowCodeLanguage,
    isKnownMapStarterCode,
    mapStarterCodeForLanguage,
    starterCodeForLanguage,
} from '../../_helpers/flows-code-languages.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import { panelShellStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const EMPTY_PARAMETERS_SCHEMA: Record<string, unknown> = Object.freeze({
    type: 'object',
    properties: {},
    required: [],
});

type WorkbenchChange =
    | { type: 'entrypoint'; value: string | null }
    | { type: 'language'; language: string; code?: string; parameters_schema?: unknown }
    | { type: 'code'; value: string; parameters_schema?: unknown }
    | { type: 'parameters_schema'; parameters_schema: unknown };

export class FlowsCodeWorkbench extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        /** @type {'node'|'resource'} */
        variant: { type: String },
        reviewTarget: { attribute: false },
        _preview: { state: true },
        changedLines: { attribute: false },
        code: { type: String },
        entrypoint: { type: String },
        language: { type: String },
        starterProfile: { type: String },
        /** Только variant=node; объект parameters_schema из конфига ноды */
        parametersSchema: { type: Object },
        /** flows.code_docs: node | editor */
        /** Ключи flow variables для автодополнения `variables.` / `state.variables.` */
        completionVariableKeys: { type: Array },
        /** Подгрузка `GET /code/editor-state` для ключей variables при наличии flow */
        completionFlowId: { type: String },
        completionBranchId: { type: String },
        /** Смена ключа сбрасывает вкладку и ошибку схемы */
        _breakOnException: { state: true },
        issues: { attribute: false },
        scopeKey: { type: String },
        _mainTab: { state: true },
        _schemaInvalid: { state: true },
        _schemaError: { state: true },
        _editorStateVarKeys: { state: true },
    }
    declare variant: string;
    declare reviewTarget?: object;
    declare _preview: CodePreview | undefined;
    private readonly _previewCode = (preview?: CodePreview) => {
        if (preview) this._mainTab = 'code';
        this._preview = preview;
    };
    declare changedLines?: readonly number[];
    declare code: string;
    declare entrypoint: string;
    declare language: string;
    declare starterProfile: string;
    declare parametersSchema: Record<string, unknown>;
    declare completionVariableKeys: string[];
    declare completionFlowId: string;
    declare completionBranchId: string;
    declare _breakOnException: boolean;
    declare issues?: ExecutionIssues;
    declare scopeKey: string;
    declare _mainTab: string;
    declare _schemaInvalid: boolean;
    declare _schemaError: string;
    declare _editorStateVarKeys: string[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        sandboxTimeStyles,
        codeValidationStyles,
        panelShellStyles,
        priceActionStyles,
        toolbarStyles,
        css`
            :host {
                display: block;
                min-height: 0;
            }
            .settings-wrap {
                display: flex;
                flex-direction: column;
                gap: 0;
            }
            /* In a stacked inspector the toolbar and source share half the panel with Lara. */
            @container node-panel (max-width: 820px) {
                .settings-wrap > .sandbox-time { order: 1; }
            }
            [data-break-exception][aria-pressed=true] { color: var(--error); background: var(--error-bg); }
            .toolbar-start-wrap, .toolbar-actions {
                ${actionRow}
            }
            .toolbar-start-wrap { flex: 1 1 0; min-width: 0; white-space: nowrap; }
            .toolbar-start-wrap > :not(.entrypoint) { flex: none; }
            .entrypoint { flex: 1 1 0; min-width: 0; }
            .entrypoint platform-icon, .language-picker { color: var(--accent); }
            .language-picker { background: var(--glass-tint-medium); }
            .toolbar-start-wrap .entrypoint { overflow: clip; }
            @container code-toolbar (max-width: 56rem) {
                .language-label { display: none; }
            }
            @container code-toolbar (max-width: 22rem) {
                .language-picker platform-icon[name="chevron-down"], .entrypoint platform-icon[slot="prefix"] { display: none; }
            }
            .toolbar-options .toolbar-actions { justify-content: space-between; }
            .code-validation-status[data-state='invalid'] { max-width: 100%; }
            .verify-code[icon-only] .code-validation-text { display: none; }
            .verify-code .code-validation-status {
                border: 0;
                background: transparent;
                padding: 0;
                height: auto;
                font-size: inherit;
            }
            .code-wrap { display: contents; }
            .schema-editor-wrap {
                display: flex;
                flex-direction: column;
                min-height: 0;
                gap: 0;
            }
            .schema-editor-wrap[data-invalid] {
                border-color: var(--error);
            }
            .schema-editor-wrap flows-code-editor {
                border: none;
                border-radius: 0;
            }
            .schema-body {
                padding: var(--space-3);
                box-sizing: border-box;
                min-height: 0;
            }
            .schema-error {
                color: var(--error);
                font-size: var(--text-xs);
                margin-top: var(--space-1);
            }
            .resource-secondary-wrap {
                overflow: hidden;
            }
            .resource-secondary-wrap flows-code-editor {
                border: none;
                border-radius: 0;
            }
            .params-panel {
                padding: var(--space-3);
                box-sizing: border-box;
            }
            .params-panel platform-field {
                max-width: 28rem;
            }
        `,
    ];
    private _allowanceOp: OpController;
    private _codeEditorStateOp: OpController;
    private readonly _entrypointPicker = new CodeEntrypoint(this);
    private readonly _validation: CodeValidation;
    private _editorStateFetchSeq: number;
    private _completionContextCache: { language: string; parameters_schema: Record<string, unknown> } | null;
    private _completionContextFingerprint: string;
    private _completionVariableKeysCache: string[];
    private _completionVariableKeysFingerprint: string;

    constructor() {
        super();
        this._allowanceOp = this.useOp('flows/code_allowance');
        this.variant = 'node';
        this.code = '';
        this.entrypoint = '';
        this.language = 'python';
        this.starterProfile = 'default';
        this.parametersSchema = EMPTY_PARAMETERS_SCHEMA;
        this.completionVariableKeys = [];
        this.completionFlowId = '';
        this.completionBranchId = '';
        this.scopeKey = '';
        this._breakOnException = false;
        this._mainTab = 'code';
        this._schemaInvalid = false;
        this._schemaError = '';
        this._editorStateVarKeys = [];
        /** @type {number} */
        this._editorStateFetchSeq = 0;
        this._completionContextCache = null;
        this._completionContextFingerprint = '';
        this._completionVariableKeysCache = [];
        this._completionVariableKeysFingerprint = '';
        this._codeEditorStateOp = this.useOp('flows/code_editor_state');
        this._validation = new CodeValidation(this);
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate?.(changed);
        if (changed.has('scopeKey')) {
            this._mainTab = 'code';
            this._schemaInvalid = false;
            this._schemaError = '';
        }
        if (changed.has('issues') || changed.has('code') || changed.has('entrypoint') || changed.has('language') || changed.has('variant') || changed.has('scopeKey')) {
            this._validation.reset();
        }
        if (changed.has('completionFlowId') || changed.has('completionBranchId')) {
            this._editorStateVarKeys = [];
            void this._syncEditorStateVariableKeys();
        }
    }

    override platformBusReady(): void {
        super.platformBusReady();
        watchCodeAllowance(this, this._allowanceOp);
    }

    _completionContextPayload() {
        const language = this._normalizedLanguage();
        const parametersSchema = this._parametersSchemaObject();
        const fingerprint = JSON.stringify({ language, parameters_schema: parametersSchema });
        if (
            this._completionContextCache !== null
            && fingerprint === this._completionContextFingerprint
        ) {
            return this._completionContextCache;
        }
        const payload = {
            language,
            parameters_schema: parametersSchema,
        };
        this._completionContextCache = payload;
        this._completionContextFingerprint = fingerprint;
        return payload;
    }

    _validationKind() {
        return this.variant === 'node' ? 'node' : 'tool';
    }

    _validationPayload() {
        const code = typeof this.code === 'string' ? this.code : '';
        const payload: Record<string, unknown> = {
            code,
            language: this._normalizedLanguage(),
            entrypoint: this.entrypoint || null,
            kind: this._validationKind(),
            node_type: this._validationKind() === 'tool' ? 'tool' : 'code',
        };
        if (typeof this.completionFlowId === 'string' && this.completionFlowId.trim().length > 0) {
            payload.flow_id = this.completionFlowId.trim();
        }
        if (typeof this.completionBranchId === 'string' && this.completionBranchId.trim().length > 0) {
            payload.branch_id = this.completionBranchId.trim();
        }
        return payload;
    }

    _runCodeValidation() {
        if (this._validation.status !== 'pending' && this.code.trim()) {
            void this._validation.run(this._validationPayload());
        }
    }

    _effectiveCompletionVariableKeys() {
        const manual = Array.isArray(this.completionVariableKeys)
            ? this.completionVariableKeys.filter((k): k is string => typeof k === 'string')
            : [];
        const fromState = Array.isArray(this._editorStateVarKeys)
            ? this._editorStateVarKeys.filter((k): k is string => typeof k === 'string')
            : [];
        const out: string[] = [];
        const seen = new Set<string>();
        for (const k of [...manual, ...fromState]) {
            if (seen.has(k)) {
                continue;
            }
            seen.add(k);
            out.push(k);
        }
        const fingerprint = JSON.stringify(out);
        if (fingerprint === this._completionVariableKeysFingerprint) {
            return this._completionVariableKeysCache;
        }
        this._completionVariableKeysCache = out;
        this._completionVariableKeysFingerprint = fingerprint;
        return out;
    }

    async _syncEditorStateVariableKeys() {
        const seq = this._editorStateFetchSeq + 1;
        this._editorStateFetchSeq = seq;
        const fid = typeof this.completionFlowId === 'string' ? this.completionFlowId.trim() : '';
        if (fid.length === 0) return;
        const bid =
            typeof this.completionBranchId === 'string' && this.completionBranchId.length > 0
                ? this.completionBranchId
                : 'default';
        const raw = await this._codeEditorStateOp.run({ flow_id: fid, branch_id: bid });
        if (seq !== this._editorStateFetchSeq) {
            return;
        }
        if (this._codeEditorStateOp.error !== null) {
            throw new Error(`code workbench: editor state failed: ${this._codeEditorStateOp.error}`);
        }
        if (raw === null || typeof raw !== 'object' || Array.isArray(raw) || !('variables' in raw)) {
            throw new Error('code workbench: editor state.variables required');
        }
        const variables = raw.variables;
        if (variables === null || typeof variables !== 'object' || Array.isArray(variables)) {
            throw new Error('code workbench: editor state.variables required');
        }
        const keys = Object.keys(variables);
        if (keys.length > 0) this._editorStateVarKeys = keys;
    }

    _normalizedLanguage() {
        const raw = typeof this.language === 'string' ? this.language : 'python';
        return normalizeFlowCodeLanguage(raw);
    }

    _cmLanguageForCodeTab() {
        return flowCodeMirrorLanguage(this._normalizedLanguage());
    }

    _secondTabLabel() {
        if (this.variant === 'resource') {
            return this.t('code_workbench.tab_params');
        }
        return this.t('code_node_editor.tab_schema');
    }

    _openDocs() {
        this.openModal('flows.code_docs', { language: this._normalizedLanguage() });
    }

    _openExamples() {
        const lang = this._normalizedLanguage();
        this.openModal('flows.code_examples', {
            language: lang,
            onInsert: (code: string, parametersSchema: Record<string, unknown> | null) => this._insertExampleCode(code, parametersSchema),
        });
    }

    /**
     * Вставка примера: в позицию курсора живого редактора, либо в начало кода,
     * если редактор не смонтирован (например активна вкладка schema).
     */
    _insertExampleCode(code: string, parametersSchema: Record<string, unknown> | null) {
        if (typeof code !== 'string' || code.length === 0) {
            throw new Error('flows-code-workbench: example code required');
        }
        const editor = this.renderRoot.querySelector('flows-code-editor');
        if (editor !== null && !(editor instanceof FlowsCodeEditor)) {
            throw new Error('flows-code-workbench: flows-code-editor element type mismatch');
        }
        // Атомарный patch целиком: вставка и schema входов уходят одним изменением
        // конфига. Раздельные emit'ы гонялись — roundtrip со старым кодом затирал
        // вставку; мутация редактора в обход patch-пайплайна создавала два источника
        // правды. Roundtrip вернёт документ уже со вставкой — editor применит его
        // штатным value-sync, без гонок по построению.
        const mergedSchema = this._mergedExampleParametersSchema(parametersSchema);
        const nextCode = editor !== null
            ? editor.computeInsertionAtCursor(code)
            : (() => {
                const current = typeof this.code === 'string' ? this.code : '';
                return current.length > 0 ? `${code}\n${current}` : code;
            })();
        const detail: WorkbenchChange = { type: 'code', value: nextCode };
        if (mergedSchema !== null) {
            detail.parameters_schema = mergedSchema;
        }
        this._emitWorkbench(detail);
        this.closeModal('flows.code_examples');
        this.toast(mergedSchema !== null ? 'code_workbench.example_inserted_with_schema' : 'code_workbench.example_inserted', { type: 'success' });
    }

    /**
     * Входы вставленного примера сливаются в parameters_schema ноды: без этого
     * args пуст и пример работает только на дефолтах. Пользовательские ключи
     * не перезаписываются — только недостающие.
     */
    _mergedExampleParametersSchema(exampleSchema: Record<string, unknown> | null): Record<string, unknown> | null {
        if (!isPlainObject(exampleSchema)) {
            return null;
        }
        const exampleProperties = isPlainObject(exampleSchema.properties) ? exampleSchema.properties : null;
        if (exampleProperties === null || Object.keys(exampleProperties).length === 0) {
            return null;
        }
        const current = this._parametersSchemaObject();
        const currentProperties = isPlainObject(current) && isPlainObject(current.properties)
            ? { ...current.properties }
            : {};
        const missing = Object.keys(exampleProperties).filter((key) => !(key in currentProperties));
        if (missing.length === 0) {
            return null;
        }
        for (const key of missing) {
            currentProperties[key] = exampleProperties[key];
        }
        const base: Record<string, unknown> = isPlainObject(current) ? { ...current } : {};
        base.type = 'object';
        base.properties = currentProperties;
        if (!Array.isArray(base.required)) {
            base.required = [];
        }
        return base;
    }

    _emitWorkbench(detail: WorkbenchChange) {
        if (!detail || typeof detail !== 'object' || !('type' in detail)) {
            throw new Error('flows-code-workbench: code-workbench-change detail');
        }
        this.emit('code-workbench-change', detail);
    }

    _onCodeEditorChange(e: CustomEvent) {
        if (e.target !== e.currentTarget) {
            return;
        }
        const value = asString(e.detail?.value);
        this._emitWorkbench({ type: 'code', value });
    }

    _onSchemaEditorChange(e: CustomEvent) {
        e.stopPropagation();
        const detail = e.detail;
        if (!detail || typeof detail !== 'object' || !('valid' in detail)) {
            throw new Error('flows-code-workbench: schema-change detail');
        }
        if (this.variant === 'tool') this.emit('tool-schema-validity', { valid: detail.valid === true });
        if (detail.valid !== true) {
            this._schemaInvalid = true;
            this._schemaError =
                typeof detail.error === 'string' && detail.error.length > 0
                    ? detail.error
                    : this.t('tool_settings.invalid_schema');
            return;
        }
        this._schemaInvalid = false;
        this._schemaError = '';
        this._emitWorkbench({
            type: 'parameters_schema',
            parameters_schema: detail.value,
        });
    }

    _emitLanguageChange(language: string) {
        const normalized = normalizeFlowCodeLanguage(language);
        const currentCode = typeof this.code === 'string' ? this.code : '';
        const detail: WorkbenchChange = { type: 'language', language: normalized };
        const mapProfile = this.starterProfile === 'map';
        if (
            currentCode.trim().length === 0
            || isKnownStarterCode(currentCode)
            || isKnownMapStarterCode(currentCode)
        ) {
            detail.code = mapProfile ? mapStarterCodeForLanguage(normalized) : starterCodeForLanguage(normalized);
        }
        this._emitWorkbench(detail);
    }

    _onLanguageFieldChange(e: CustomEvent) {
        const d = e.detail;
        if (!isPlainObject(d)) {
            throw new Error('flows-code-workbench: language change detail');
        }
        if (!('value' in d)) {
            throw new Error('flows-code-workbench: language detail.value');
        }
        const v = d.value;
        if (typeof v !== 'string') {
            throw new Error('flows-code-workbench: language string required');
        }
        if (!FLOW_CODE_LANGUAGES.some((lang) => lang.value === v)) {
            throw new Error('flows-code-workbench: language unknown');
        }
        this._emitLanguageChange(v);
    }

    private readonly toolbar = toolbarWidth(this, width =>
        width >= 730 ? 'wide' : width >= 360 ? 'compact' : 'small');

    private _renderLanguagePicker() {
        const value = this._normalizedLanguage();
        const label = flowCodeLanguageLabel(value);
        return toolbarPopup(this, html`
            <platform-menu radio compact .items=${FLOW_CODE_LANGUAGES.map(language => ({
                id: language.value, label: language.label, icon: language.icon, colored: true, selected: language.value === value,
            }))}
                @menu-select=${(event: CustomEvent<{id: string}>) => {
                    if (event.detail.id !== value) this._emitLanguageChange(event.detail.id);
                }}></platform-menu>
        `, {
            label: this.t('code_workbench.language_aria') + ' · ' + label,
            trigger: html`
                <platform-icon colored name=${flowCodeLanguageIconName(value)} size="18"></platform-icon>
                ${this.toolbar.value === 'wide' ? html`<span class="language-label">${label}</span>` : nothing}
                <platform-icon name="chevron-down" size="14"></platform-icon>
            `,
        });
    }

    private _renderTabs() {
        return html`
            <platform-segmented-control toolbar density="compact"
                .value=${this._mainTab}
                .items=${[
                    { value: 'code', label: this.t('code_node_editor.tab_code') },
                    { value: 'secondary', label: this._secondTabLabel() },
                ]}
                aria-label=${this.t('code_workbench.main_tab_aria')}
                @change=${(event: CustomEvent) => {
                    event.stopPropagation();
                    if (!this._preview) this._mainTab = event.detail.value;
                }}
            ></platform-segmented-control>
        `;
    }

    private _renderValidation() {
        const compact = this.toolbar.value === 'compact';
        return html`
            <span class="price-action">
                <platform-button toolbar class="verify-code" variant="ghost" density="compact"
                    ?icon-only=${compact} .loading=${this._validation.status === 'pending'} ?disabled=${!this.code.trim()}
                    aria-label=${this.t('code_workbench.verify')} @click=${this._runCodeValidation}>
                    ${this._validation.status === 'valid'
                        ? validationStatus(this, 'valid', '')
                        : html`<platform-icon name="check" size="16"></platform-icon>
                            ${compact ? nothing : this.t('code_workbench.verify')}`}
                </platform-button>
                <platform-price-chip action="sandbox" compact></platform-price-chip>
            </span>
        `;
    }

    private _renderActions() {
        return html`
            <div class="toolbar-actions">
                ${this.scopeKey && this.variant !== 'resource' ? html`
                    <platform-button toolbar variant="ghost" icon-only density="compact" icon="alert-circle"
                        data-break-exception title=${this.t('code_editor.break_exception')}
                        aria-label=${this.t('code_editor.break_exception')} aria-pressed=${String(this._breakOnException)}
                        @click=${() => { this._breakOnException = !this._breakOnException; }}>
                    </platform-button>` : nothing}
                <platform-button toolbar variant="ghost" density="compact" class="examples-button"
                    aria-label=${this.t('code_workbench.examples_aria')} @click=${this._openExamples}>
                    <platform-icon name="sparkle" size="15"></platform-icon>
                    ${this.t('code_workbench.examples')}
                </platform-button>
                <platform-button toolbar variant="ghost" icon-only density="compact" icon="book-open"
                    aria-label=${this.t('code_node_editor.docs')} @click=${this._openDocs}></platform-button>
            </div>
        `;
    }

    _renderToolbarStart() {
        const wide = this.toolbar.value === 'wide';
        const small = this.toolbar.value === 'small';
        return html`
            <div slot="toolbar-start">
                <div class="toolbar-start-wrap" ${ref(this.toolbar.observe)}>
                    ${wide ? this._renderTabs() : nothing}
                    ${this._renderLanguagePicker()}
                    ${this._entrypointPicker.render(
                        this._normalizedLanguage(), this.code, this.entrypoint,
                        value => this._emitWorkbench({ type: 'entrypoint', value: value || null }), true,
                    )}
                    ${small ? nothing : this._renderValidation()}
                    ${wide ? this._renderActions() : toolbarPopup(this, html`
                        ${this._renderTabs()}
                        ${small ? this._renderValidation() : nothing}
                        ${this._renderActions()}
                    `)}
                </div>
            </div>
            ${this._validation.status === 'invalid' && !this._validation.issues?.failures?.length
                ? html`<div slot="toolbar-feedback">${validationStatus(this, 'invalid', this._validation.message)}</div>`
                : nothing}
        `;
    }

    _parametersSchemaObject() {
        const a = this.parametersSchema;
        if (a !== null && typeof a === 'object' && !Array.isArray(a)) {
            return a;
        }
        return EMPTY_PARAMETERS_SCHEMA;
    }

    private _renderSecondaryTab() {
        const resource = this.variant === 'resource';
        return resource ? html`
            <div class="params-panel">
                <platform-field mode="edit" type="enum"
                    .label=${this.t('code_resource_editor.language')}
                    .value=${this._normalizedLanguage()}
                    .config=${{ values: flowCodeLanguageOptions() }}
                    @change=${this._onLanguageFieldChange}
                ></platform-field>
            </div>
        ` : html`
            <div class="schema-body">
                <platform-schema-editor
                    .value=${this._parametersSchemaObject()}
                    @schema-change=${this._onSchemaEditorChange}
                ></platform-schema-editor>
                ${this._schemaInvalid ? html`<div class="schema-error">${this._schemaError}</div>` : nothing}
            </div>
        `;
    }

    override render(): TemplateResult {
        const code = this._mainTab === 'code';
        const secondary = this.variant === 'resource' ? 'resource-secondary-wrap content-panel' : 'schema-editor-wrap';
        const debugScope = this.variant !== 'resource' && this.scopeKey
            ? JSON.stringify([this.scopeKey, this.entrypoint]) : '';
        return html`
            <div class="settings-wrap">
                ${renderSandboxTime(this, this._allowanceOp.lastResult)}
                <div class=${code ? 'code-wrap' : secondary}
                    ?data-invalid=${!code && this.variant !== 'resource' && this._schemaInvalid}>
                    <flows-code-editor
                        .headerOnly=${!code}
                        .codePreview=${this._preview}
                        .changedLines=${this.changedLines}
                        .debugScope=${debugScope}
                        .breakOnException=${this._breakOnException}
                        .issues=${this._validation.issues ?? this.issues}
                        .entrypoint=${this.entrypoint}
                        language=${this._cmLanguageForCodeTab()}
                        .value=${typeof this.code === 'string' ? this.code : ''}
                        .completionContext=${this._completionContextPayload()}
                        .completionVariableKeys=${this._effectiveCompletionVariableKeys()}
                        @change=${this._onCodeEditorChange}
                    >
                        <platform-draft-review slot="review" .revision=${this.reviewTarget}
                            .previewCode=${this._previewCode}></platform-draft-review>
                        ${this._renderToolbarStart()}
                    </flows-code-editor>
                    ${code ? nothing : this._renderSecondaryTab()}
                </div>
            </div>
        `;
    }
}

customElements.define('flows-code-workbench', FlowsCodeWorkbench);
