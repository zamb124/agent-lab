/**
 * flows-code-workbench — общий UI редактирования inline-кода для code-ноды и code-ресурса.
 *
 * variant `node`: вкладки Код / Схема (parameters_schema JSON).
 * variant `resource`: вкладки Код / Параметры (язык).
 */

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
import '../common/flows-code-language-segment.js';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import {
    FLOW_CODE_LANGUAGES,
    flowCodeLanguageOptions,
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
        scopeKey: { type: String },
        _mainTab: { state: true },
        _schemaInvalid: { state: true },
        _schemaError: { state: true },
        _editorStateVarKeys: { state: true },
    }
    declare variant: string;
    declare code: string;
    declare entrypoint: string;
    declare language: string;
    declare starterProfile: string;
    declare parametersSchema: Record<string, unknown>;
    declare completionVariableKeys: string[];
    declare completionFlowId: string;
    declare completionBranchId: string;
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
            .toolbar-start-wrap, .toolbar-function { display: contents; }
            .entrypoint { flex: 1 1 9rem; min-width: 0; }
            .entrypoint platform-icon { color: var(--accent); }
            .toolbar-start-actions {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                flex: none;
            }
            .code-validation-status[data-state='invalid'] { order: 2; flex-basis: 100%; max-width: 100%; }
            .verify-code .code-validation-status {
                border: 0;
                background: transparent;
                padding: 0;
                height: auto;
                font-size: inherit;
            }
            @container code-toolbar (max-width: 820px) {
                .examples-button span { display: none; }
            }
            @container code-toolbar (min-width: 451px) and (max-width: 760px) {
                .toolbar-function {
                    display: flex;
                    align-items: center;
                    flex: 1 0 100%;
                    gap: var(--space-1);
                    order: 1;
                }
            }
            @container code-toolbar (max-width: 450px) {
                .toolbar-start-wrap > platform-segmented-control, .toolbar-start-actions { order: -2; }
                .toolbar-start-actions { margin-inline-start: auto; }
                flows-code-language-segment { flex: 1 0 100%; justify-content: center; }
                .entrypoint { flex-basis: 7rem; }
            }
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
        if (changed.has('code') || changed.has('entrypoint') || changed.has('language') || changed.has('variant') || changed.has('scopeKey')) {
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
        return this.variant === 'resource' ? 'tool' : 'node';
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
        if (detail.valid !== true) {
            this._schemaInvalid = true;
            this._schemaError =
                typeof detail.error === 'string' && detail.error.length > 0
                    ? detail.error
                    : this.t('tool_create_modal.toast_schema_invalid');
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

    _renderLanguageSegment() {
        const current = this._normalizedLanguage();
        return html`
            <flows-code-language-segment
                .value=${current}
                aria-label=${this.t('code_workbench.language_aria')}
                @change=${(e: CustomEvent) => {
                    e.stopPropagation();
                    this._emitLanguageChange(e.detail.value);
                }}
            ></flows-code-language-segment>
        `;
    }

    _renderToolbarStart() {
        const secondaryLabel = this._secondTabLabel();
        const mainTabItems = [
            { value: 'code', label: this.t('code_node_editor.tab_code') },
            { value: 'secondary', label: secondaryLabel },
        ];
        return html`
            <div class="toolbar-start-wrap">
                <platform-segmented-control toolbar
                    density="compact"
                    .value=${this._mainTab}
                    .items=${mainTabItems}
                    aria-label=${this.t('code_workbench.main_tab_aria')}
                    @change=${(e: CustomEvent) => {
                        e.stopPropagation();
                        this._mainTab = e.detail.value;
                    }}
                ></platform-segmented-control>
                ${this._renderLanguageSegment()}
                <div class="toolbar-function">
                    ${this._entrypointPicker.render(
                        this._normalizedLanguage(), this.code, this.entrypoint,
                        value => this._emitWorkbench({ type: 'entrypoint', value: value || null }), true,
                    )}
                    <span class="price-action">
                        <platform-button toolbar class="verify-code" variant="ghost" density="compact"
                            .loading=${this._validation.status === 'pending'} ?disabled=${!this.code.trim()}
                            aria-label=${this.t('code_workbench.verify')}
                            @click=${this._runCodeValidation}
                        >${this._validation.status === 'valid'
                            ? validationStatus(this, 'valid', '')
                            : this.t('code_workbench.verify')}</platform-button>
                        <platform-price-chip action="sandbox" compact></platform-price-chip>
                    </span>
                    <div class="toolbar-start-actions">
                        <platform-button toolbar
                            variant="ghost"
                            density="compact"
                            class="examples-button"
                            title=${this.t('code_workbench.examples_aria')}
                            aria-label=${this.t('code_workbench.examples_aria')}
                            @click=${this._openExamples}
                        >
                            <platform-icon name="sparkle" size="15"></platform-icon>
                            <span>${this.t('code_workbench.examples')}</span>
                        </platform-button>
                        <platform-button toolbar
                            variant="ghost"
                            icon-only
                            density="compact"
                            title=${this.t('code_node_editor.docs')}
                            aria-label=${this.t('code_node_editor.docs')}
                            @click=${this._openDocs}
                        >
                            <platform-icon name="book-open" size="16"></platform-icon>
                        </platform-button>
                    </div>
                </div>
                ${this._validation.status === 'invalid'
                    ? validationStatus(this, 'invalid', this._validation.message)
                    : nothing}
            </div>
        `;
    }

    _parametersSchemaObject() {
        const a = this.parametersSchema;
        if (a !== null && typeof a === 'object' && !Array.isArray(a)) {
            return a;
        }
        return EMPTY_PARAMETERS_SCHEMA;
    }

    override render(): TemplateResult {
        const code = typeof this.code === 'string' ? this.code : '';
        const parametersSchema = this._parametersSchemaObject();
        const cmLang = this._cmLanguageForCodeTab();
        const completionCtx = this._completionContextPayload();
        const varKeysEff = this._effectiveCompletionVariableKeys();

        if (this.variant === 'resource') {
            const lang = this._normalizedLanguage();
            const langValues = flowCodeLanguageOptions();
            return html`
                <div class="settings-wrap">
                    ${renderSandboxTime(this, this._allowanceOp.lastResult)}
                    ${this._mainTab === 'code'
                        ? html`
                            <flows-code-editor
                                language=${cmLang}
                                .value=${code}
                                .completionContext=${completionCtx}
                                .completionVariableKeys=${varKeysEff}
                                @change=${this._onCodeEditorChange}
                            >
                                <div slot="toolbar-start">${this._renderToolbarStart()}</div>
                            </flows-code-editor>
                        `
                        : html`
                            <div class="resource-secondary-wrap content-panel">
                                <flows-code-editor
                                    .headerOnly=${true}
                                    language="text"
                                    .value=${''}
                                >
                                    <div slot="toolbar-start">${this._renderToolbarStart()}</div>
                                </flows-code-editor>
                                <div class="params-panel">
                                    <platform-field
                                        mode="edit"
                                        type="enum"
                                        .label=${this.t('code_resource_editor.language')}
                                        .value=${lang}
                                        .config=${{ values: langValues }}
                                        @change=${this._onLanguageFieldChange}
                                    ></platform-field>
                                </div>
                            </div>
                        `}
                </div>
            `;
        }

        return html`
            <div class="settings-wrap">
                ${renderSandboxTime(this, this._allowanceOp.lastResult)}
                ${this._mainTab === 'code'
                    ? html`
                        <flows-code-editor
                            .debugScope=${this.scopeKey && JSON.stringify([this.scopeKey, this.entrypoint])}
                            language=${cmLang}
                            .value=${code}
                            .completionContext=${completionCtx}
                            .completionVariableKeys=${varKeysEff}
                            @change=${this._onCodeEditorChange}
                        >
                            <div slot="toolbar-start">${this._renderToolbarStart()}</div>
                        </flows-code-editor>
                    `
                    : html`
                        <div class="schema-editor-wrap" ?data-invalid=${this._schemaInvalid}>
                            <flows-code-editor
                                .headerOnly=${true}
                                language="text"
                                .value=${''}
                            >
                                <div slot="toolbar-start">${this._renderToolbarStart()}</div>
                            </flows-code-editor>
                            <div class="schema-body">
                                <platform-schema-editor
                                    .value=${parametersSchema}
                                    @schema-change=${this._onSchemaEditorChange}
                                ></platform-schema-editor>
                                ${this._schemaInvalid ? html`<div class="schema-error">${this._schemaError}</div>` : ''}
                            </div>
                        </div>
                    `}
            </div>
        `;
    }
}

customElements.define('flows-code-workbench', FlowsCodeWorkbench);
