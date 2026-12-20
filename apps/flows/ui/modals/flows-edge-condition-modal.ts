/**
 * flows-edge-condition-modal — редактирование условия перехода ребра.
 *
 * Открывается:
 *   - кликом по подписи ребра на канвасе (если condition уже задан);
 *   - из контекстного меню ребра (`edit_condition`).
 *
 * Два режима:
 *   - Простой: variable + operator + value → сохраняется как
 *     `{type: 'simple', variable, operator, value}`.
 *   - Code: функция `check(args, state)` в языке isolated runner → сохраняется
 *     как `{type: 'code', language, code}`.
 *
 * Ссылка пропуска очищает условие (`null`).
 *
 * Сохранение идёт в editor-resource: `updateBranchData` с новым
 * `edges[edgeIndex].condition` + `setDirty: true`.
 */

import { CodeValidation, codeField, codeFieldStyles } from '../components/common/code-validation.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import type { TemplateResult } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-segmented-control.js';
import { getEdgeEndpoints, isPlainObject } from '../_helpers/flows-resolvers.js';
import {
    listReflectionExits,
    syncReflectionEdgeFromPort,
} from '../_helpers/flows-reflection-defaults.js';
import {
    edgeConditionStarterCodeForLanguage,
    isKnownEdgeConditionStarterCode,
    normalizeFlowCodeLanguage,
} from '../_helpers/flows-code-languages.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

function branchRecord(value: unknown): Record<string, unknown> | null {
    if (!isPlainObject(value)) return null;
    const row: Record<string, unknown> = {};
    for (const [key, field] of Object.entries(value)) row[key] = field;
    return row;
}

const OPERATORS = Object.freeze(['==', '!=', '>', '<', '>=', '<=', 'in']);

const STD_STATE_FIELDS = Object.freeze([
    'content',
    'route',
    'status',
    'result',
    'category',
    'type',
]);

function quoteValue(value: unknown) {
    if (value === null || value === undefined) return "''";
    const str = String(value);
    if (str.length === 0) return "''";
    if (!Number.isNaN(Number(str))) return str;
    return `'${str}'`;
}

export class FlowsEdgeConditionModal extends PlatformFormModal {
    static modalKind = 'flows.edge_condition';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        edgeIndex: { type: Number },
        _mode: { state: true },
        _variable: { state: true },
        _operator: { state: true },
        _value: { state: true },
        _conditionCode: { state: true },
        _codeLanguage: { state: true },
        _hydrated: { state: true },
    }
    declare edgeIndex: number;
    declare _mode: string;
    declare _variable: string;
    declare _operator: string;
    declare _value: string;
    declare _conditionCode: string;
    declare _codeLanguage: string;
    declare _hydrated: boolean;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        glassStyles,
        codeFieldStyles,
        css`
            .modal-content { container: condition / inline-size; }

            .condition-mode {
                margin-bottom: var(--space-4);
            }

            .builder-row {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(88px, 120px) minmax(0, 1fr);
                gap: var(--space-3);
                align-items: start;
            }
            @container condition (max-width: 480px) {
                .builder-row { grid-template-columns: minmax(0, 1fr); }
            }
            .builder-cell {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }

            .code-mode { display: grid; gap: var(--space-1); grid-template-columns: minmax(0, 1fr); margin-top: var(--space-2); }
            .code-hint {
                margin-top: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                line-height: 1.5;
            }

            .condition-preview {
                margin-top: var(--space-4);
                padding: var(--space-3);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
            }
            .preview-label {
                margin-bottom: var(--space-1);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.05em;
            }
            .preview-code {
                font-family: var(--font-mono);
                font-size: var(--text-sm);
                color: var(--accent);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-sm);
            }
            .preview-code.empty { color: var(--text-tertiary); font-style: italic; }

            .skip-condition { margin-top: var(--space-3); text-align: center; }
            .variables-hint {
                overflow-wrap: anywhere;
                margin-top: var(--space-2);
                padding: var(--space-2) var(--space-3);
                background: var(--glass-tint-subtle);
                border-radius: var(--radius-sm);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .variables-hint strong { color: var(--text-primary); }
        `,
    ];
    private _editor: ControllerFor<'flows/editor'>;
    private readonly _validation: CodeValidation;

    constructor() {
        super();
        this.edgeIndex = -1;
        this._mode = 'simple';
        this._variable = '';
        this._operator = '==';
        this._value = '';
        this._codeLanguage = 'python';
        this._conditionCode = edgeConditionStarterCodeForLanguage(this._codeLanguage);
        this._hydrated = false;
        this._editor = this.useOp('flows/editor');
        this._validation = new CodeValidation(this);
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (!this._hydrated && this.edgeIndex >= 0) {
            const edge = this._currentEdges()[this.edgeIndex];
            if (isPlainObject(edge)) {
                this._loadCondition(edge.condition);
                this._hydrated = true;
            }
        }
        if (changed.has('_conditionCode') || changed.has('_codeLanguage') || changed.has('_mode')) {
            this._validation.schedule(this._mode === 'code' && this._conditionCode.trim() ? this._validationPayload() : null);
        }
    }

    _currentEdges(): unknown[] {
        const data = branchRecord(this._editor.state?.branchData);
        if (data === null || !Array.isArray(data.edges)) return [];
        return data.edges;
    }

    _currentEdge() {
        const edges = this._currentEdges();
        if (this.edgeIndex < 0 || this.edgeIndex >= edges.length) return null;
        return edges[this.edgeIndex];
    }

    _loadCondition(condition: unknown) {
        if (condition === null || condition === undefined || condition === '') {
            this._mode = 'simple';
            this._variable = '';
            this._operator = '==';
            this._value = '';
            this._codeLanguage = 'python';
            this._conditionCode = edgeConditionStarterCodeForLanguage(this._codeLanguage);
            return;
        }
        if (isPlainObject(condition)) {
            const type = condition.type;
            if (type === 'code') {
                this._mode = 'code';
                this._codeLanguage = normalizeFlowCodeLanguage(condition.language);
                this._conditionCode = typeof condition.code === 'string' && condition.code.length > 0
                    ? condition.code
                    : edgeConditionStarterCodeForLanguage(this._codeLanguage);
                return;
            }
            if (type === 'simple') {
                this._mode = 'simple';
                this._variable = typeof condition.variable === 'string' ? condition.variable : '';
                this._operator = typeof condition.operator === 'string' ? condition.operator : '==';
                this._value = condition.value === undefined || condition.value === null
                    ? ''
                    : String(condition.value);
                return;
            }
        }
        throw new TypeError('flows-edge-condition-modal: edge.condition must be a typed object');
    }

    _collectVariables() {
        const set = new Set<string>();
        const data = branchRecord(this._editor.state?.branchData);
        if (data !== null) {
            const variables = data.variables;
            if (isPlainObject(variables)) {
                for (const key of Object.keys(variables)) {
                    set.add(`variables.${key}`);
                }
            }
            const edge = this._currentEdge();
            if (isPlainObject(edge)) {
                const { from_node: fromId } = getEdgeEndpoints(edge);
                const nodes = data.nodes;
                const sourceNode = fromId.length > 0 && isPlainObject(nodes) ? nodes[fromId] : null;
                if (isPlainObject(sourceNode) && isPlainObject(sourceNode.config)) {
                    const mapping = sourceNode.config.output_mapping;
                    if (isPlainObject(mapping)) {
                        for (const target of Object.values(mapping)) {
                            if (typeof target === 'string' && target.length > 0) {
                                set.add(target);
                            }
                        }
                    }
                    const schema = sourceNode.config.output_schema;
                    if (sourceNode.config.structured_output === true && isPlainObject(schema) && isPlainObject(schema.properties) && !isPlainObject(mapping)) {
                        for (const prop of Object.keys(schema.properties)) {
                            set.add(prop);
                        }
                    }
                }
            }
        }
        for (const std of STD_STATE_FIELDS) set.add(std);
        return Array.from(set).sort();
    }

    _buildConditionValue() {
        if (this._mode === 'code') {
            return {
                type: 'code',
                language: normalizeFlowCodeLanguage(this._codeLanguage),
                code: this._conditionCode,
            };
        }
        if (this._variable.length === 0 || this._value.length === 0) {
            return null;
        }
        return {
            type: 'simple',
            variable: this._variable,
            operator: this._operator,
            value: this._value,
        };
    }

    _previewText() {
        if (this._mode === 'code') return this.t('edge_condition_modal.preview_code');
        if (this._variable.length === 0 || this._value.length === 0) return '';
        return `${this._variable} ${this._operator} ${quoteValue(this._value)}`;
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (this._mode === 'simple') {
            if (this._variable.length === 0 && this._value.length > 0) {
                errors.variable = this.t('edge_condition_modal.err_variable');
            }
            if (this._variable.length > 0 && this._value.length === 0) {
                errors.value = this.t('edge_condition_modal.err_value');
            }
        } else if (this._mode === 'code') {
            if (this._conditionCode.trim().length === 0) {
                errors.code = this.t('edge_condition_modal.err_code');
            } else if (this._validation.status === 'pending') {
                errors.code = this.t('code_workbench.validation_checking');
            } else if (this._validation.status === 'invalid') {
                errors.code = this._validation.message;
            }
        }
        return errors;
    }

    override async handleSubmit() {
        this._persist(this._buildConditionValue());
    }

    _persist(condition: unknown) {
        const data = branchRecord(this._editor.state?.branchData);
        if (data === null || this.edgeIndex < 0) {
            this.closeAfterSave();
            return;
        }
        const edges: unknown[] = Array.isArray(data.edges) ? [...data.edges] : [];
        if (this.edgeIndex >= edges.length) {
            this.closeAfterSave();
            return;
        }
        const currentEdge = edges[this.edgeIndex];
        edges[this.edgeIndex] = syncReflectionEdgeFromPort(
            currentEdge,
            condition,
            this._reflectionAllowedExitIds(data, currentEdge),
        );
        this._editor.updateBranchData({ data: { ...data, edges } });
        this.closeAfterSave();
    }

    _reflectionAllowedExitIds(branchData: Record<string, unknown>, edge: unknown): string[] | null {
        if (!isPlainObject(edge)) {
            return null;
        }
        const fromNodeId = typeof edge.from_node === 'string' && edge.from_node.length > 0 ? edge.from_node : null;
        if (fromNodeId === null) {
            return null;
        }
        const nodes = branchData.nodes;
        if (!isPlainObject(nodes)) {
            return null;
        }
        const node = nodes[fromNodeId];
        if (!isPlainObject(node) || node.node_type !== 'reflection') {
            return null;
        }
        const policy = isPlainObject(node.critic_policy) ? node.critic_policy : null;
        return listReflectionExits(policy).map((item: { id: unknown }) => {
            if (typeof item.id !== 'string' || item.id.length === 0) {
                throw new Error('flows-edge-condition-modal: reflection exit id required');
            }
            return item.id;
        });
    }

    _onModeChange(mode: string) {
        if (this._mode === mode) return;
        this._mode = mode;
        this.isDirty = true;
    }

    _onVariableChange(e: CustomEvent) {
        const v = e.detail.value;
        if (typeof v !== 'string') {
            throw new TypeError('flows-edge-condition-modal: variable change expects string detail.value');
        }
        this._variable = v;
        this.isDirty = true;
    }

    _onOperatorChange(e: CustomEvent) {
        const v = e.detail.value;
        if (typeof v !== 'string') {
            throw new TypeError('flows-edge-condition-modal: operator change expects string detail.value');
        }
        this._operator = v;
        this.isDirty = true;
    }

    _onValueInput(e: CustomEvent) {
        const v = e.detail.value;
        if (typeof v !== 'string') {
            throw new TypeError('flows-edge-condition-modal: value change expects string detail.value');
        }
        this._value = v;
        this.isDirty = true;
    }

    _setCodeLanguage(language: unknown) {
        const normalized = normalizeFlowCodeLanguage(language);
        if (this._codeLanguage === normalized) {
            return;
        }
        const currentCode = this._conditionCode;
        this._codeLanguage = normalized;
        if (currentCode.trim().length === 0 || isKnownEdgeConditionStarterCode(currentCode)) {
            this._conditionCode = edgeConditionStarterCodeForLanguage(normalized);
        }
        this.isDirty = true;
    }

    _validationPayload() {
        return {
            code: this._conditionCode,
            language: normalizeFlowCodeLanguage(this._codeLanguage),
            kind: 'node',
            node_type: 'code',
            entrypoint: 'check',
        };
    }

    _onSkip() {
        this._persist(null);
    }

    override renderHeader() {
        const edge = this._currentEdge();
        const title = this.t('edge_condition_modal.heading');
        if (!edge) return title;
        const { from_node, to_node } = getEdgeEndpoints(edge);
        if (!from_node || !to_node) return title;
        return html`${title}
            <span class="modal-subtitle">${from_node} ${this.t('edge_condition_modal.subtitle_separator')} ${to_node}</span>
        `;
    }

    override renderBody() {
        const preview = this._previewText();
        return html`
            <platform-segmented-control
                class="condition-mode"
                full-width
                density="compact"
                .value=${this._mode}
                .items=${[
                    { value: 'simple', label: this.t('edge_condition_modal.mode_simple') },
                    { value: 'code', label: this.t('edge_condition_modal.mode_code') },
                ]}
                aria-label=${this.t('edge_condition_modal.mode_aria')}
                @change=${(e: CustomEvent) => this._onModeChange(e.detail.value)}
            ></platform-segmented-control>

            <form @submit=${(e: Event) => { e.preventDefault(); this._performSave(); }}>
                ${this._mode === 'simple' ? this._renderSimple() : this._renderCode()}

                <div class="condition-preview">
                    <div class="preview-label">${this.t('edge_condition_modal.preview_label')}</div>
                    <div class="preview-code glass-subtle ${preview.length === 0 ? 'empty' : ''}">${preview.length === 0 ? this.t('edge_condition_modal.preview_empty') : preview}</div>
                </div>

                <div class="skip-condition">
                    <platform-button variant="ghost" @click=${this._onSkip}>
                        ${this.t('edge_condition_modal.skip_no_condition')}
                    </platform-button>
                </div>
            </form>
        `;
    }

    _renderSimple() {
        const variables = this._collectVariables();
        const variableEnumConfig = {
            values: [
                { value: '', label: this.t('edge_condition_modal.select_placeholder') },
                ...variables.map((v) => ({ value: v, label: v })),
            ],
        };
        const operatorEnumConfig = {
            values: OPERATORS.map((op) => ({ value: op, label: op })),
        };
        return html`
            <div class="builder-row">
                <div class="builder-cell">
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this.t('edge_condition_modal.label_variable')}
                        .value=${this._variable}
                        .config=${variableEnumConfig}
                        .error=${this.fieldError('variable')}
                        @change=${this._onVariableChange}
                    ></platform-field>
                </div>
                <div class="builder-cell">
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this.t('edge_condition_modal.label_operator')}
                        .value=${this._operator}
                        .config=${operatorEnumConfig}
                        @change=${this._onOperatorChange}
                    ></platform-field>
                </div>
                <div class="builder-cell">
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('edge_condition_modal.label_value')}
                        .value=${this._value}
                        placeholder=${this.t('edge_condition_modal.value_placeholder')}
                        .error=${this.fieldError('value')}
                        @change=${this._onValueInput}
                    ></platform-field>
                </div>
            </div>
            ${variables.length > 0 ? html`
                <div class="variables-hint">
                    <strong>${this.t('edge_condition_modal.variables_available')}</strong>
                    ${variables.slice(0, 6).join(', ')}${variables.length > 6 ? '…' : ''}
                </div>
            ` : ''}
        `;
    }

    _renderCode() {
        return html`
            <div class="code-mode">
                ${codeField(this, {
                    label: this.t('edge_condition_modal.field_condition'),
                    language: this._codeLanguage,
                    code: this._conditionCode,
                    status: this._validation.status,
                    message: this._validation.message,
                    setLanguage: value => this._setCodeLanguage(value),
                    setCode: value => { this._conditionCode = value; this.isDirty = true; },
                })}
                <div class="code-hint">
                    ${this.t('edge_condition_modal.code_hint_1')}
                </div>
                ${this.renderFieldError('code')}
            </div>
        `;
    }

}

customElements.define('flows-edge-condition-modal', FlowsEdgeConditionModal);
registerModalKind(FlowsEdgeConditionModal.modalKind, 'flows-edge-condition-modal');
