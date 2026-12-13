import { html, nothing, type TemplateResult } from 'lit';
import './fields/platform-field.js';
import './platform-button.js';
import './platform-icon.js';

export interface IdentityFields {
    name: string;
    description: string;
    id: string;
}

interface CommonOptions {
    value: IdentityFields;
    labels: IdentityFields;
    nameError: string;
    disabled: boolean;
    onField: (key: keyof IdentityFields, value: string) => void;
}

interface Options extends CommonOptions {
    toggleLabel: string;
    idHint: string;
    idError: string;
    submitError: string;
    expanded: boolean;
    onToggle: () => void;
}

function field(options: CommonOptions, key: keyof IdentityFields, error: string): TemplateResult {
    return html`
        <platform-field data-field=${key} type=${key === 'description' ? 'text' : 'string'}
            mode="edit" pill-density="compact" ?disabled=${options.disabled}
            .label=${options.labels[key]} .value=${options.value[key]} .error=${error}
            @change=${(event: CustomEvent<{ value: unknown }>) => {
                if (typeof event.detail.value !== 'string') throw new TypeError(`identity field ${key} requires a string`);
                options.onField(key, event.detail.value);
            }}>
        </platform-field>
    `;
}

export function renderNameFields(options: CommonOptions): TemplateResult {
    return html`${field(options, 'name', options.nameError)}${field(options, 'description', '')}`;
}

/** The owner supplies the identifier and validation rules. Invalid IDs stay visible. */
export function renderIdentityFields(options: Options): TemplateResult {
    const expanded = options.expanded || options.idError.length > 0;
    return html`
        <div class="form-identity">
            ${renderNameFields(options)}
            <platform-button variant="ghost" density="compact" data-action="advanced"
                aria-expanded=${String(expanded)} ?disabled=${options.disabled || Boolean(options.idError)}
                @click=${options.onToggle}>
                <platform-icon name=${expanded ? 'chevron-down' : 'chevron-right'} size="16"></platform-icon>
                ${options.toggleLabel}
            </platform-button>
            ${expanded ? html`
                <div class="form-identity-note">${options.idHint}</div>
                ${field(options, 'id', options.idError)}
            ` : nothing}
            ${options.submitError ? html`<div class="form-identity-note" role="alert">${options.submitError}</div>` : nothing}
        </div>
    `;
}
