/**
 * flows-tool-create-modal — создание inline tool.
 */

import { CodeEntrypoint } from '../components/common/code-entrypoint.js';
import { CodeValidation, codeField, codeFieldStyles } from '../components/common/code-validation.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/schema/platform-schema-editor.js';
import { asString, isPlainObject } from '../_helpers/flows-resolvers.js';
import {
    isKnownStarterCode,
    normalizeFlowCodeLanguage,
    starterCodeForLanguage,
} from '../_helpers/flows-code-languages.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

const TOOL_ID_PATTERN = /^[a-z][a-z0-9_]*$/;
const EMPTY_PARAMETERS_SCHEMA = Object.freeze({ type: 'object', properties: {} });

export class FlowsToolCreateModal extends PlatformFormModal {
    static modalKind = 'flows.tool_create';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        _toolId: { state: true },
        _name: { state: true },
        _description: { state: true },
        _code: { state: true },
        _entrypoint: { state: true },
        _language: { state: true },
        _parametersSchema: { state: true },
        _schemaValid: { state: true },
    }
    declare _toolId: string;
    declare _name: string;
    declare _description: string;
    declare _code: string;
    declare _entrypoint: string;
    declare _language: string;
    declare _parametersSchema: Record<string, unknown>;
    declare _schemaValid: boolean;

    static override styles: CSSResultGroup = [
        ...(PlatformFormModal.styles ? [PlatformFormModal.styles] : []),
        codeFieldStyles,
        css`
            .tool-identity {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 8rem), 1fr));
                gap: var(--space-3);
                align-items: end;
                margin-bottom: var(--space-3);
            }
            .tool-identity platform-field { min-width: 0; }
            .field {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                margin-bottom: var(--space-3);
            }
        `,
    ];
    private _tools: ResourceController;
    private readonly _entrypointPicker = new CodeEntrypoint(this);
    private readonly _validation: CodeValidation;

    constructor() {
        super();
        this._toolId = '';
        this._name = '';
        this._description = '';
        this._language = 'python';
        this._entrypoint = '';
        this._code = starterCodeForLanguage(this._language);
        this._parametersSchema = { ...EMPTY_PARAMETERS_SCHEMA, properties: {} };
        this._schemaValid = true;
        this._tools = this.useResource('flows/tools');
        this._validation = new CodeValidation(this);
    }

    override renderHeader() { return this.t('tool_create_modal.title'); }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('_code') || changed.has('_entrypoint') || changed.has('_language')) {
            this._validation.schedule(this._code.trim() ? this._validationPayload() : null);
        }
    }

    _setLanguage(language: unknown) {
        const normalized = normalizeFlowCodeLanguage(language);
        if (this._language === normalized) {
            return;
        }
        const currentCode = typeof this._code === 'string' ? this._code : '';
        this._language = normalized;
        if (currentCode.trim().length === 0 || isKnownStarterCode(currentCode)) {
            this._code = starterCodeForLanguage(normalized);
            this._entrypoint = '';
        }
        this.isDirty = true;
    }

    _validationPayload() {
        return {
            code: this._code,
            language: this._language,
            entrypoint: this._entrypoint || null,
            kind: 'tool',
            node_type: 'tool',
        };
    }

    override renderBody() {
        return html`
            <div class="tool-identity">
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('tool_create_modal.field_id')}
                    .value=${this._toolId}
                    @change=${(e: CustomEvent) => { this._toolId = asString(e.detail.value); this.isDirty = true; }}
                ></platform-field>
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('tool_create_modal.field_name')}
                    .value=${this._name}
                    @change=${(e: CustomEvent) => { this._name = asString(e.detail.value); this.isDirty = true; }}
                ></platform-field>
            </div>
            <div class="field">
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('tool_create_modal.field_description')}
                    .value=${this._description}
                    @change=${(e: CustomEvent) => { this._description = asString(e.detail.value); this.isDirty = true; }}
                ></platform-field>
            </div>
            <div class="field">
                ${this._entrypointPicker.render(this._language, this._code, this._entrypoint, value => {
                    this._entrypoint = value;
                    this.isDirty = true;
                })}
                ${codeField(this, {
                    label: this.t('tool_create_modal.field_code'),
                    language: this._language,
                    code: this._code,
                    status: this._validation.status,
                    message: this._validation.message,
                    setLanguage: value => this._setLanguage(value),
                    setCode: value => { this._code = value; this.isDirty = true; },
                })}
            </div>
            <div class="field">
                <div class="code-field-caption">${this.t('tool_create_modal.field_schema')}</div>
                <platform-schema-editor
                    .value=${this._parametersSchema}
                    @schema-change=${(e: CustomEvent) => {
                        const detail = e.detail;
                        if (!isPlainObject(detail) || !('valid' in detail)) {
                            throw new Error('flows-tool-create-modal: schema-change detail');
                        }
                        this._schemaValid = detail.valid === true;
                        if (detail.valid === true) {
                            const value = detail.value;
                            this._parametersSchema = isPlainObject(value)
                                ? value
                                : { ...EMPTY_PARAMETERS_SCHEMA, properties: {} };
                        }
                        this.isDirty = true;
                    }}
                ></platform-schema-editor>
            </div>
        `;
    }

    override renderFooter() {
        const valid = TOOL_ID_PATTERN.test(this._toolId)
            && this._name.trim().length > 0
            && this._schemaValid
            && this._validation.status !== 'pending'
            && this._validation.status !== 'invalid';
        return this.renderSubmitFooter({
            label: this.t('tool_create_modal.action_create'),
            cancelLabel: this.t('common.action_cancel'),
            busy: this.loading,
            disabled: !valid,
            submit: () => this._save(),
        });
    }

    _save() {
        if (!this._schemaValid) {
            this.toast('flows:tool_create_modal.toast_schema_invalid', { type: 'error' });
            return;
        }
        const parameters_schema = this._parametersSchema;
        const properties = parameters_schema.properties;
        if (parameters_schema.type !== 'object' || !isPlainObject(properties)) {
            this.toast('flows:tool_create_modal.toast_schema_invalid', { type: 'error' });
            return;
        }
        this._tools.create({
            tool_id: this._toolId.trim(),
            entrypoint: this._entrypoint || null,
            title: this._name.trim(),
            description: this._description,
            code: this._code,
            language: this._language,
            parameters_schema,
        });
        this.closeAfterSave();
    }
}

customElements.define('flows-tool-create-modal', FlowsToolCreateModal);
registerModalKind(FlowsToolCreateModal.modalKind, 'flows-tool-create-modal');
