/**
 * platform-field -- универсальный компонент для ввода и отображения
 * типизированных значений атрибутов.
 *
 * Делегирует рендеринг типовому подкомпоненту (platform-field-string,
 * platform-field-number и т.д.) на основании свойства `type`.
 * Рамка и подпись принадлежат platform-field-shell.
 */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import type { FieldFeedback } from '../../platform-element/field-feedback.js';
import { toolbarFieldRadii } from '../../styles/shared/field-pill.styles.js';
import '../platform-help-hint.js';
import './platform-field-shell.js';

import './platform-field-string.js';
import './platform-field-text.js';
import './platform-field-number.js';
import './platform-field-boolean.js';
import './platform-field-date.js';
import './platform-field-enum.js';
import './platform-field-array.js';
import './platform-field-object.js';
import './platform-field-external-refs.js';

const FIELD_TYPE_MAP: Record<string, string> = {
    string:   'platform-field-string',
    text:     'platform-field-text',
    number:   'platform-field-number',
    integer:  'platform-field-number',
    boolean:  'platform-field-boolean',
    date:     'platform-field-date',
    datetime: 'platform-field-date',
    enum:     'platform-field-enum',
    array:    'platform-field-array',
    object:   'platform-field-object',
    external_refs: 'platform-field-external-refs',
};

function presentValue(value: unknown): unknown {
    return value === undefined || value === null ? '' : value;
}

export class PlatformField extends PlatformElement {
    static override properties: PropertyDeclarations = {
        type: { type: String },
        value: {},
        mode: { type: String },
        label: { type: String },
        disabled: { type: Boolean },
        config: { type: Object },
        placeholder: { type: String },
        ariaLabel: { type: String, attribute: 'aria-label' },
        inputType: { type: String, attribute: 'input-type' },
        suggestions: { type: Array },
        required: { type: Boolean },
        pattern: { type: String },
        minLength: { type: Number, attribute: 'minlength' },
        maxLength: { type: Number, attribute: 'maxlength' },
        hint: { type: String },
        hintSummary: { type: String, attribute: 'hint-summary' },
        hintDetails: { type: String, attribute: 'hint-details' },
        hintDocHref: { type: String, attribute: 'hint-doc-href' },
        hintDocLabel: { type: String, attribute: 'hint-doc-label' },
        pillDensity: { type: String, attribute: 'pill-density' },
        pillEmbed: { type: Boolean, attribute: 'pill-embed' },
        toolbar: { type: Boolean, reflect: true },
        error: { type: String },
    };

    declare type: string;
    declare value: unknown;
    declare mode: string;
    declare label: string;
    declare disabled: boolean;
    declare config: Record<string, unknown>;
    declare placeholder: string;
    declare inputType: string;
    declare required: boolean;
    declare pattern?: string;
    declare minLength?: number;
    declare maxLength?: number;
    declare suggestions: unknown[];
    declare hint: string;
    declare hintSummary: string;
    declare hintDetails: string;
    declare hintDocHref: string;
    declare hintDocLabel: string;
    declare pillDensity: string;
    declare pillEmbed: boolean;
    declare toolbar: boolean;
    declare error: string;
    private feedback: FieldFeedback | undefined;
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
            }

            /* Media surfaces stay dark even when the workspace is light. */
            :host([on-media]) {
                color-scheme: dark;
                --text-primary: var(--media-paper);
                --text-secondary: color-mix(in srgb, var(--media-paper) 70%, transparent);
                --text-tertiary: var(--text-secondary);
                --field-pill-bg: var(--media-control-bg);
                --field-pill-border: var(--media-control-border);
                --field-pill-input-color: var(--text-primary);
                --glass-solid-strong: var(--media-control-bg);
                --glass-border-medium: var(--media-control-border);
                --glass-solid-subtle: color-mix(in srgb, var(--media-paper) 10%, transparent);
                --accent: var(--media-control-accent);
                --accent-subtle: color-mix(in srgb, var(--accent) 18%, transparent);
                --border-focus: var(--accent);
                --field-focus-ring: var(--media-control-focus-ring);
            }

            :host([toolbar]) {
                ${toolbarFieldRadii}
                --field-pill-bg: var(--glass-solid-subtle);
                --field-pill-border: var(--border-subtle);
                --field-pill-inset: inset 0 0 transparent;
            }

            @media (max-width: 767px) {
                :host([toolbar]) {
                    --control-height-compact: var(--toolbar-action-height);
                    --control-min-tap-target: var(--toolbar-action-height);
                }
            }

            :host([heading]) {
                width: 100%;
                --field-pill-textarea-min-height: 1.2em;
                --field-pill-textarea-resize: none;
                --field-pill-input-size: var(--title-size, var(--text-2xl));
                --field-pill-compact-input-size: var(--text-xl);
                --field-pill-input-weight: var(--font-semibold);
                --field-pill-compact-input-weight: var(--font-semibold);
                --field-pill-input-line: 1.25;
            }

            :host([touch]) {
                --control-min-height: var(--control-height-touch);
                --field-pill-input-size: var(--text-2xl);
                --field-pill-input-weight: var(--font-semibold);
            }

            @media (pointer: coarse), (hover: none) {
                /* Embedded fields have no outer padding to extend the touch target. */
                platform-field-shell[embed][editable] > :is(platform-field-date:not([datetime]), platform-field-array, platform-field-string) {
                    --field-pill-number-spin-height: var(--control-min-tap-target);
                    --field-pill-input-size: max(16px, 1rem);
                }
            }

            /* Boolean edit — строка переключателя без pill-оболочки
               (ui_fields.mdc: switch-строки shell не использует): label слева,
               hint у label, switch на правом краю. */
            .bool-row {
                -webkit-tap-highlight-color: transparent;
                display: flex;
                align-items: center;
                gap: var(--space-3);
                min-height: 40px;
                padding: var(--space-1) 0;
                box-sizing: border-box;
                cursor: pointer;
                user-select: none;
                border-radius: var(--radius-md);
                transition: background var(--motion-duration-micro) var(--motion-ease-standard);
            }
            @media (hover: hover) and (pointer: fine) {
                .bool-row:hover:not(.bool-row--disabled) { background: var(--glass-tint-medium); }
            }
            .bool-row:active:not(.bool-row--disabled) {
                transition: none;
                background: var(--glass-tint-strong);
            }
            .bool-row--disabled {
                cursor: default;
            }
            .bool-label {
                overflow-wrap: anywhere;
                flex: 1 1 auto;
                min-width: 0;
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
            }
            .bool-row--disabled .bool-label {
                color: var(--text-tertiary);
            }
            .bool-row platform-field-boolean {
                flex-shrink: 0;
            }
            .bool-error {
                margin-top: var(--space-1);
                font-size: var(--text-xs);
                color: var(--error);
            }
        `,
    ];

    constructor() {
        super();
        this.type = 'string';
        this.value = null;
        this.mode = 'view';
        this.label = '';
        this.disabled = false;
        this.config = {};
        this.placeholder = '';
        this.inputType = 'text';
        this.required = false;
        this.suggestions = [];
        this.hint = '';
        this.hintSummary = '';
        this.hintDetails = '';
        this.hintDocHref = '';
        this.hintDocLabel = '';
        this.pillDensity = 'default';
        this.pillEmbed = false;
        this.toolbar = false;
        this.error = '';
    }

    override willUpdate(changedProps: PropertyValues<this>): void {
        super.willUpdate(changedProps);
        const hint = this.hintSummary || this.hint || this.hintDetails;
        if (this.feedback?.error !== this.error || this.feedback?.hint !== hint) {
            this.feedback = this.error || hint ? { error: this.error, hint } : undefined;
        }
        if (!Object.hasOwn(FIELD_TYPE_MAP, this.type)) {
            throw new TypeError(`platform-field: unknown type "${this.type}"`);
        }
        if (this.mode !== 'view' && this.mode !== 'edit') {
            throw new TypeError(`platform-field: invalid mode "${this.mode}"`);
        }
        if (changedProps.has('pillDensity')) {
            const v = this.pillDensity;
            if (v !== 'default' && v !== 'compact' && v !== 'dense') {
                throw new Error(
                    `platform-field: pillDensity must be "default", "compact" or "dense", got "${v}"`,
                );
            }
        }
    }

    _onChange(e: CustomEvent<unknown>): void {
        e.stopPropagation();
        if (e.detail !== null && typeof e.detail === 'object' && 'value' in e.detail) {
            this.value = (e.detail as { value: unknown }).value;
        }
        this.dispatchEvent(new CustomEvent('change', {
            detail: e.detail,
            bubbles: true,
            composed: true,
        }));
    }

    _renderField(): TemplateResult {
        const ph = this.placeholder;
        const name = this.label !== '' ? this.label : (this.ariaLabel ? this.ariaLabel : ph);
        switch (this.type) {
            case 'string':
                return html`<platform-field-string
                    .value=${presentValue(this.value)}
                    .mode=${this.mode}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    .inputType=${this.inputType}
                    .inputMode=${this.inputMode}
                    .suggestions=${this.suggestions}
                    ?required=${this.required}
                    .pattern=${this.pattern}
                    .minLength=${this.minLength}
                    .maxLength=${this.maxLength}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-string>`;

            case 'text':
                return html`<platform-field-text
                    ?heading=${this.hasAttribute('heading')}
                    .value=${presentValue(this.value)}
                    .mode=${this.mode}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-text>`;

            case 'number':
            case 'integer':
                return html`<platform-field-number
                    .value=${this.value}
                    .mode=${this.mode}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    ?disabled=${this.disabled}
                    ?integer=${this.type === 'integer'}
                    @change=${this._onChange}
                ></platform-field-number>`;

            case 'boolean':
                return html`<platform-field-boolean
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .value=${this.value}
                    .mode=${this.mode}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-boolean>`;

            case 'date':
            case 'datetime':
                return html`<platform-field-date
                    .zone=${this.config.timezone}
                    .value=${this.value}
                    .mode=${this.mode}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    ?disabled=${this.disabled}
                    ?required=${this.required}
                    ?datetime=${this.type === 'datetime'}
                    @change=${this._onChange}
                ></platform-field-date>`;

            case 'enum':
                return html`<platform-field-enum
                    .menuAnchor=${this.toolbar ? this : null}
                    .value=${presentValue(this.value)}
                    .mode=${this.mode}
                    .config=${this.config}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-enum>`;

            case 'array':
                return html`<platform-field-array
                    .value=${this.value}
                    .mode=${this.mode}
                    .config=${this.config}
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .placeholder=${ph}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-array>`;

            case 'object':
                return html`<platform-field-object
                    .ariaLabel=${name}
                    .fieldFeedback=${this.feedback}
                    .value=${this.value}
                    .mode=${this.mode}
                    ?disabled=${this.disabled}
                    @change=${this._onChange}
                ></platform-field-object>`;

            case 'external_refs':
                return html`<platform-field-external-refs
                    .value=${this.value}
                    .mode=${this.mode}
                    ?disabled=${this.disabled}
                ></platform-field-external-refs>`;

            default:
                throw new TypeError(`platform-field: unknown type "${this.type}"`);
        }
    }

    _onBoolRowClick(e: Event): void {
        // Клик по самому switch или hint-иконке — не переключение из строки
        // (switch переключается сам, hint открывает подсказку).
        const skipTags = new Set(['platform-switch', 'platform-help-hint']);
        if (e.composedPath().some((n) => n instanceof Element && skipTags.has(n.tagName.toLowerCase()))) {
            return;
        }
        const boolField = this.renderRoot?.querySelector('platform-field-boolean') as
            (HTMLElement & { renderRoot?: ShadowRoot | null }) | null;
        const sw = boolField?.renderRoot?.querySelector('platform-switch') as
            ({ toggle?: () => void } & Element) | null;
        sw?.toggle?.();
    }

    /** Boolean edit — строка switch, а не pill: контрол внутри контрола запрещён. */
    _renderBooleanEdit(): TemplateResult {
        const hasHint =
            (typeof this.hint === 'string' && this.hint !== '')
            || (typeof this.hintSummary === 'string' && this.hintSummary !== '')
            || (typeof this.hintDetails === 'string' && this.hintDetails !== '');
        const hasError = typeof this.error === 'string' && this.error !== '';
        return html`
            <div
                class="bool-row ${this.disabled ? 'bool-row--disabled' : ''}"
                @click=${this.disabled ? null : this._onBoolRowClick}
            >
                <span class="bool-label">
                    ${this.label}${hasHint
                        ? html`<platform-help-hint
                            .text=${this.hint}
                            .summary=${this.hintSummary}
                            .details=${this.hintDetails}
                            .docHref=${this.hintDocHref}
                            .docLabel=${this.hintDocLabel}
                        ></platform-help-hint>`
                        : nothing}
                </span>
                ${this._renderField()}
            </div>
            ${hasError
                ? html`<div class="bool-error" role="alert">${this.error}</div>`
                : nothing}
        `;
    }

    override render(): TemplateResult {
        if (this.type === 'boolean' && this.mode === 'edit') {
            return this._renderBooleanEdit();
        }
        const multiline = this.type === 'text' || this.type === 'object';
        return html`
            <platform-field-shell
                .label=${this.label}
                density=${this.pillDensity}
                ?embed=${this.pillEmbed}
                ?editable=${this.mode === 'edit'}
                ?disabled=${this.disabled}
                ?multiline=${multiline}
                .error=${this.error}
                .hint=${this.hint}
                .hintSummary=${this.hintSummary}
                .hintDetails=${this.hintDetails}
                .hintDocHref=${this.hintDocHref}
                .hintDocLabel=${this.hintDocLabel}
            >
                <slot name="prefix" slot="prefix"></slot>
                ${this._renderField()}
                <slot name="suffix" slot="suffix"></slot>
            </platform-field-shell>
        `;
    }
}

customElements.define('platform-field', PlatformField);
