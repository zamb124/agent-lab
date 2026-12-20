/**
 * flows-parameters-schema-form — форма по parameters_schema.properties.
 *
 * Схема: { key: { type, description?, default?, required?, enum?, items?, properties? } }
 * Типы: string | number | integer | boolean | object | array | <enum>.
 *
 * Свойства (API):
 *   - schema: object
 *   - values: object
 *   - readonly: boolean
 *
 * События (emit):
 *   - 'change' { values }
 */

import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-json-editor.js';
import '@platform/lib/components/platform-empty-state.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';

function fieldDef(raw: unknown): Record<string, unknown> {
    return isPlainObject(raw) ? raw : {};
}

export class FlowsParametersSchemaForm extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        schema: { type: Object },
        values: { type: Object },
        readonly: { type: Boolean },
    }
    declare schema: Record<string, unknown> | null;
    declare values: Record<string, unknown> | null;
    declare readonly: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; }
            .field { display: flex; flex-direction: column; gap: var(--space-1); margin-bottom: var(--space-2); }
            .row { display: flex; align-items: center; gap: var(--space-2); }
            label { font-size: var(--text-sm); color: var(--text-secondary); }
            label .req { color: var(--error); margin-left: 2px; }
            .desc { font-size: var(--text-xs); color: var(--text-tertiary); }
            .empty {
                font-size: var(--text-sm);
                color: var(--text-tertiary);
                padding: var(--space-2);
            }
        `,
    ];

    constructor() {
        super();
        this.schema = null;
        this.values = null;
        this.readonly = false;
    }

    _entries() {
        const s = this.schema;
        if (!s || typeof s !== 'object') return [];
        return Object.entries(s).map(([key, raw]) => {
            const def = fieldDef(raw);
            const type = def.type;
            const description = def.description;
            const enumValues = def.enum;
            return {
                key,
                type: typeof type === 'string' ? type : 'string',
                description: typeof description === 'string' ? description : '',
                required: Boolean(def.required),
                defaultValue: 'default' in def ? def.default : undefined,
                enumValues: Array.isArray(enumValues) ? enumValues : null,
            };
        });
    }

    _value(key: string, def: unknown) {
        const v = this.values && typeof this.values === 'object' ? this.values[key] : undefined;
        if (v !== undefined) return v;
        return def;
    }

    _emit(key: string, value: unknown) {
        const base = this.values && typeof this.values === 'object' ? this.values : {};
        const next = { ...base, [key]: value };
        this.emit('change', { values: next });
    }

    _renderField(it: ReturnType<FlowsParametersSchemaForm['_entries']>[number]) {
        const value = this._value(it.key, it.defaultValue);
        if (it.enumValues) {
            const enumStrings = it.enumValues.map((opt) => String(opt));
            const optObjects = enumStrings.map((s) => ({ value: s, label: s }));
            const strVal = value === undefined || value === null ? '' : String(value);
            return html`<platform-field
                type="enum"
                mode="edit"
                label=""
                ?disabled=${this.readonly}
                .value=${strVal}
                .config=${{ values: optObjects }}
                @change=${(e: CustomEvent) => this._emit(it.key, e.detail.value)}
            ></platform-field>`;
        }
        if (it.type === 'boolean') {
            return html`<platform-field
                type="boolean"
                mode="edit"
                .label=${it.key}
                ?disabled=${this.readonly}
                .value=${Boolean(value)}
                @change=${(e: CustomEvent) => this._emit(it.key, e.detail.value === true)}
            ></platform-field>`;
        }
        if (it.type === 'number' || it.type === 'integer') {
            const numVal = value === undefined || value === null
                ? null
                : (typeof value === 'number' && Number.isFinite(value) ? value : null);
            return html`<platform-field
                type=${it.type === 'integer' ? 'integer' : 'number'}
                mode="edit"
                .label=${it.key}
                ?disabled=${this.readonly}
                .value=${numVal}
                @change=${(e: CustomEvent) => this._emit(it.key, e.detail.value)}
            ></platform-field>`;
        }
        if (it.type === 'object' || it.type === 'array') {
            const json = value === undefined || value === null
                ? (it.type === 'array' ? '[]' : '{}')
                : JSON.stringify(value, null, 2);
            return html`<platform-json-editor validate-json .showToolbar=${false}
                ?readonly=${this.readonly}
                .value=${json}
                @change=${(e: CustomEvent) => {
                    if (e.detail && 'parsed' in e.detail) this._emit(it.key, e.detail.parsed);
                }}
            ></platform-json-editor>`;
        }
        return html`<platform-field
            type="string"
            mode="edit"
            .label=${it.key}
            ?disabled=${this.readonly}
            .value=${value === undefined || value === null ? '' : String(value)}
            @change=${(e: CustomEvent) => this._emit(it.key, typeof e.detail.value === 'string' ? e.detail.value : '')}
        ></platform-field>`;
    }

    override render(): TemplateResult {
        const items = this._entries();
        if (items.length === 0) {
            return html`<platform-empty-state title=${this.t('parameters_schema_form.empty')}></platform-empty-state>`;
        }
        return html`
            ${items.map((it) => html`
                <div class="field">
                    ${it.type === 'object' || it.type === 'array'
                        ? html`<label>${it.key}${it.required ? html`<span class="req">*</span>` : ''}</label>`
                        : ''}
                    ${this._renderField(it)}
                    ${it.description ? html`<div class="desc">${it.description}</div>` : ''}
                </div>
            `)}
        `;
    }
}

customElements.define('flows-parameters-schema-form', FlowsParametersSchemaForm);
