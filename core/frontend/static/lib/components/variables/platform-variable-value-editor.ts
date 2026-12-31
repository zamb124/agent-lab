/**
 * Static vs expression value editor for PlatformVariable payload.base.
 */

import { surfaceActionStyles } from '../../styles/shared/button.styles.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import '../fields/platform-field.js';

interface VariableValueChangeDetail {
    value_kind: 'static' | 'expression';
    value: string;
    expression: string;
}

export class PlatformVariableValueEditor extends PlatformElement {
    static i18nNamespace = 'company_variables';

    static override properties: PropertyDeclarations = {
        valueKind: { type: String, attribute: 'value-kind' },
        value: { type: String },
        expression: { type: String },
        readonly: { type: Boolean, reflect: true },
    };

    declare valueKind: string;
    declare value: string;
    declare expression: string;
    declare readonly: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, surfaceActionStyles, css`
        :host { display: block; }
        .tabs {
            display: flex;
            flex-wrap: wrap;
            gap: var(--space-2);
            margin-bottom: var(--space-3);
        }
        .tab {
            padding: var(--space-2) var(--space-3);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--text-secondary);
            cursor: pointer;
            font-size: var(--text-sm);
        }
        .tab:disabled { cursor: default; opacity: 0.6; }
        .tab[aria-pressed="true"] {
            --_surface-hover: var(--accent-subtle);
            --_surface-hover-border: var(--accent);
            border-color: var(--accent);
            color: var(--accent);
            background: var(--accent-subtle);
        }
        .field { margin-bottom: var(--space-3); }
    `];

    constructor() {
        super();
        this.valueKind = 'static';
        this.value = '';
        this.expression = '';
        this.readonly = false;
    }

    _emitChange(next: VariableValueChangeDetail): void {
        if (this.readonly) return;
        this.dispatchEvent(new CustomEvent('change', {
            bubbles: true,
            composed: true,
            detail: next,
        }));
    }

    _setKind(kind: string): void {
        if (this.readonly || kind === this.valueKind) {
            return;
        }
        if (kind !== 'static' && kind !== 'expression') {
            throw new Error('platform-variable-value-editor: invalid value_kind');
        }
        this._emitChange({
            value_kind: kind,
            value: this.value,
            expression: this.expression,
        });
    }

    override render(): TemplateResult {
        const kind = this.valueKind === 'expression' ? 'expression' : 'static';
        return html`
            <div class="tabs">
                ${(['static', 'expression'] as const).map(option => html`
                    <button type="button" class="tab surface-action" aria-pressed=${String(kind === option)}
                        ?disabled=${this.readonly} @click=${() => this._setKind(option)}>
                        ${this.t(option === 'static' ? 'editor.value_kind_static' : 'editor.value_kind_expression')}
                    </button>
                `)}
            </div>
            <div class="field">
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t(kind === 'static' ? 'editor.field_static_value' : 'editor.field_expression')}
                    .value=${kind === 'static' ? this.value : this.expression}
                    ?disabled=${this.readonly}
                    @change=${(e: CustomEvent<{ value?: unknown }>) => {
                        e.stopPropagation();
                        const text = typeof e.detail.value === 'string' ? e.detail.value : '';
                        this._emitChange({
                            value_kind: kind,
                            value: kind === 'static' ? text : this.value,
                            expression: kind === 'expression' ? text : this.expression,
                        });
                    }}
                ></platform-field>
            </div>
        `;
    }
}

customElements.define('platform-variable-value-editor', PlatformVariableValueEditor);
