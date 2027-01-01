/**
 * platform-variables-panel — inline редактор VariableMap { key: { value, secret, ... } }.
 */

import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { repeat } from 'lit/directives/repeat.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import './platform-icon.js';
import './fields/platform-field.js';

export interface VariableMapEntry {
    value: unknown;
    secret: boolean;
    public?: boolean;
    title?: string | undefined;
    description?: string | undefined;
}

function _normalizeEntry(raw: unknown): VariableMapEntry {
    if (raw === null || raw === undefined) {
        return { value: '', secret: false };
    }
    if (isPlainRecord(raw) && 'value' in raw) {
        return {
            value: raw.value,
            secret: Boolean(raw.secret),
            public: Boolean(raw.public),
            title: typeof raw.title === 'string' ? raw.title : undefined,
            description: typeof raw.description === 'string' ? raw.description : undefined,
        };
    }
    return { value: raw, secret: false };
}

function fieldString(detail: unknown): string {
    if (!isPlainRecord(detail) || typeof detail.value !== 'string') {
        throw new Error('platform-variables-panel: field change value must be a string');
    }
    return detail.value;
}

function _editValue(entry: VariableMapEntry | null | undefined): string {
    if (!entry || typeof entry !== 'object') {
        return '';
    }
    const value = entry.value;
    if (value === null || value === undefined) {
        return '';
    }
    if (typeof value === 'string') {
        return value;
    }
    return JSON.stringify(value);
}

export function variableMapToPromptValues(variables: unknown): Record<string, unknown> {
    if (!variables || typeof variables !== 'object' || Array.isArray(variables)) {
        return {};
    }
    const promptValues: Record<string, unknown> = {};
    for (const [key, raw] of Object.entries(variables)) {
        const entry = _normalizeEntry(raw);
        promptValues[key] = entry.value;
    }
    return promptValues;
}

export class PlatformVariablesPanel extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        variables: { type: Object, attribute: false },
        readonly: { type: Boolean, reflect: true },
        compact: { type: Boolean, reflect: true },
        sectionTitle: { type: String, attribute: 'section-title' },
    };
    declare variables: Record<string, unknown>;
    declare readonly: boolean;
    declare compact: boolean;
    declare sectionTitle: string;

    private _valueDrafts: Record<string, string>;
    private _keyDrafts: Record<string, string>;

    static override styles: CSSResultGroup = [PlatformElement.styles, surfaceActionStyles, css`
        :host {
            display: block;
        }
        .section-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: var(--space-2);
            margin-bottom: var(--space-2);
        }
        .section-title {
            font-size: var(--text-xs);
            font-weight: var(--font-semibold);
            color: var(--text-tertiary);
            text-transform: uppercase;
            letter-spacing: 0.04em;
            margin: 0;
            min-width: 0;
        }
        .add-btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            box-sizing: border-box;
            width: var(--toolbar-action-height);
            height: var(--toolbar-action-height);
            padding: 0;
            flex-shrink: 0;
            border: none;
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--text-secondary);
            cursor: pointer;
        }
        .rows {
            display: flex;
            flex-direction: column;
            gap: var(--space-2);
        }
        .row {
            display: grid;
            grid-template-columns: minmax(72px, 0.9fr) minmax(0, 1.6fr) auto auto;
            gap: var(--space-2);
            align-items: center;
        }
        .field-key,
        .field-value {
            min-width: 0;
        }
        .field-key platform-field,
        .field-value platform-field {
            width: 100%;
        }
        .secret-toggle {
            border: 0;
            background: transparent;
            color: var(--text-tertiary);
            cursor: pointer;
            padding: var(--space-1);
            border-radius: var(--radius-full);
        }
        .secret-toggle[aria-pressed="true"] {
            color: var(--accent);
        }
        .empty {
            font-size: var(--text-sm);
            color: var(--text-tertiary);
        }
        .company-vars-help {
            margin-bottom: var(--space-2);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            line-height: 1.4;
        }
        .company-vars-help button {
            border: none;
            background: none;
            padding: 0;
            color: var(--accent);
            cursor: pointer;
            font: inherit;
            text-decoration: underline;
        }
    `];

    constructor() {
        super();
        this.variables = {};
        this.readonly = false;
        this.compact = false;
        this.sectionTitle = '';
        this._valueDrafts = {};
        this._keyDrafts = {};
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.readonly && changed.has('readonly')) {
            this._valueDrafts = {};
            this._keyDrafts = {};
        }
    }

    _displayKey(key: string): string {
        const draft = this._keyDrafts[key];
        if (Object.prototype.hasOwnProperty.call(this._keyDrafts, key) && typeof draft === 'string') {
            return draft;
        }
        return key;
    }

    _displayValue(key: string, entry: VariableMapEntry): string {
        if (entry.secret && this.readonly) return '***';
        const draft = this._valueDrafts[key];
        if (Object.prototype.hasOwnProperty.call(this._valueDrafts, key) && typeof draft === 'string') {
            return draft;
        }
        return _editValue(entry);
    }

    _setValueDraft(key: string, value: unknown): void {
        if (typeof key !== 'string' || typeof value !== 'string') {
            return;
        }
        this._valueDrafts = { ...this._valueDrafts, [key]: value };
        this.requestUpdate();
    }

    _setKeyDraft(key: string, value: unknown): void {
        if (typeof key !== 'string' || typeof value !== 'string') {
            return;
        }
        this._keyDrafts = { ...this._keyDrafts, [key]: value };
        this.requestUpdate();
    }

    _commitValueDraft(key: string): void {
        if (!Object.prototype.hasOwnProperty.call(this._valueDrafts, key)) {
            return;
        }
        const value = this._valueDrafts[key];
        if (typeof value !== 'string') return;
        const nextDrafts = { ...this._valueDrafts };
        delete nextDrafts[key];
        this._valueDrafts = nextDrafts;
        const current = _editValue(_normalizeEntry(this.variables[key]));
        if (value !== current) {
            this._updateValue(key, value);
        }
    }

    _commitKeyDraft(key: string): void {
        if (!Object.prototype.hasOwnProperty.call(this._keyDrafts, key)) {
            return;
        }
        const value = this._keyDrafts[key];
        if (typeof value !== 'string') return;
        const nextDrafts = { ...this._keyDrafts };
        delete nextDrafts[key];
        this._keyDrafts = nextDrafts;
        this._updateKey(key, value);
    }

    _commitRowDrafts(key: string): void {
        this._commitValueDraft(key);
        this._commitKeyDraft(key);
    }

    _onFieldFocusOut(key: string, container: EventTarget | null, commitFn: (key: string) => void, e: FocusEvent) {
        const relatedTarget = e.relatedTarget;
        if (container instanceof Node && relatedTarget instanceof Node && container.contains(relatedTarget)) {
            return;
        }
        commitFn.call(this, key);
    }

    _emitChange(nextVariables: Record<string, unknown>): void {
        if (this.readonly) return;
        this.emit('variables-change', { variables: nextVariables });
    }

    _entries(): Array<{ key: string; entry: VariableMapEntry }> {
        if (!this.variables || typeof this.variables !== 'object' || Array.isArray(this.variables)) {
            return [];
        }
        const entries: Array<{ key: string; entry: VariableMapEntry }> = [];
        for (const [key, raw] of Object.entries(this.variables)) {
            entries.push({ key, entry: _normalizeEntry(raw) });
        }
        return entries;
    }

    _updateKey(currentKey: string, requestedKey: string): void {
        if (typeof currentKey !== 'string' || typeof requestedKey !== 'string') {
            return;
        }
        const trimmed = requestedKey.trim();
        if (!trimmed || trimmed === currentKey) {
            return;
        }
        const next = { ...this.variables };
        if (trimmed in next) {
            return;
        }
        next[trimmed] = next[currentKey];
        delete next[currentKey];
        if (Object.prototype.hasOwnProperty.call(this._valueDrafts, currentKey)) {
            const nextValueDrafts = { ...this._valueDrafts };
            const draft = nextValueDrafts[currentKey];
            if (typeof draft === 'string') nextValueDrafts[trimmed] = draft;
            delete nextValueDrafts[currentKey];
            this._valueDrafts = nextValueDrafts;
        }
        this._emitChange(next);
    }

    _updateValue(key: string, value: string): void {
        const next = { ...this.variables };
        const entry = _normalizeEntry(next[key]);
        entry.value = value;
        next[key] = entry;
        this._emitChange(next);
    }

    _toggleSecret(key: string): void {
        this._commitRowDrafts(key);
        const next = { ...this.variables };
        const entry = _normalizeEntry(next[key]);
        entry.secret = !entry.secret;
        next[key] = entry;
        this._emitChange(next);
    }

    _remove(key: string): void {
        this._commitRowDrafts(key);
        const next = { ...this.variables };
        delete next[key];
        const nextValueDrafts = { ...this._valueDrafts };
        delete nextValueDrafts[key];
        this._valueDrafts = nextValueDrafts;
        const nextKeyDrafts = { ...this._keyDrafts };
        delete nextKeyDrafts[key];
        this._keyDrafts = nextKeyDrafts;
        this._emitChange(next);
    }

    _add() {
        const next = { ...this.variables };
        let index = 1;
        let candidate = 'var';
        while (candidate in next) {
            candidate = `var_${index}`;
            index += 1;
        }
        next[candidate] = { value: '', secret: false };
        this._emitChange(next);
    }

    override render(): TemplateResult {
        const entries = this._entries();
        const sectionTitle = typeof this.sectionTitle === 'string' ? this.sectionTitle.trim() : '';
        return html`
            <p class="company-vars-help">
                ${this.t('variables_panel.company_variables_hint')}
                <button type="button" @click=${() => this.navigate('company-variables')}>
                    ${this.t('variables_panel.company_variables_link')}
                </button>
            </p>
            ${sectionTitle.length > 0 ? html`
                <div class="section-head">
                    <h4 class="section-title">${sectionTitle}</h4>
                    ${this.readonly ? nothing : html`
                        <button
                            type="button"
                            class="add-btn surface-action"
                            title=${this.t('variables_panel.add')}
                            aria-label=${this.t('variables_panel.add')}
                            @click=${() => this._add()}
                        >
                            <platform-icon name="plus" size="16"></platform-icon>
                        </button>
                    `}
                </div>
            ` : nothing}
            <div class="rows">
                ${entries.length === 0
                    ? html`<div class="empty">${this.t('variables_panel.empty')}</div>`
                    : repeat(entries, ({ key }) => key, ({ key, entry }) => html`
                        <div class="row">
                            <div
                                class="field-key"
                                @focusout=${(e: FocusEvent) => this._onFieldFocusOut(key, e.currentTarget, this._commitKeyDraft, e)}
                            >
                                <platform-field
                                    type="string"
                                    mode="edit"
                                    pill-density="dense"
                                    pill-embed
                                    .label=${''}
                                    .value=${this._displayKey(key)}
                                    .placeholder=${this.t('variables_panel.key_placeholder')}
                                    ?disabled=${this.readonly}
                                    @change=${(e: CustomEvent) => {
                                        e.stopPropagation();
                                        if (this.readonly) return;
                                        this._setKeyDraft(key, fieldString(e.detail));
                                    }}
                                ></platform-field>
                            </div>
                            <div
                                class="field-value"
                                @focusout=${(e: FocusEvent) => this._onFieldFocusOut(key, e.currentTarget, this._commitValueDraft, e)}
                            >
                                <platform-field
                                    type="string"
                                    mode="edit"
                                    pill-density="dense"
                                    .label=${''}
                                    .value=${this._displayValue(key, entry)}
                                    .placeholder=${this.t('variables_panel.value_placeholder')}
                                    input-type=${entry.secret ? 'password' : 'text'}
                                    ?disabled=${this.readonly}
                                    @change=${(e: CustomEvent) => {
                                        e.stopPropagation();
                                        if (this.readonly) return;
                                        this._setValueDraft(key, fieldString(e.detail));
                                    }}
                                ></platform-field>
                            </div>
                            ${this.readonly ? nothing : html`
                                <button
                                    type="button"
                                    class="secret-toggle surface-action"
                                    aria-pressed=${entry.secret ? 'true' : 'false'}
                                    title=${this.t('variables_panel.secret')}
                                    @click=${() => this._toggleSecret(key)}
                                >
                                    <platform-icon name=${entry.secret ? 'lock' : 'unlock'} size="16"></platform-icon>
                                </button>
                                <button
                                    type="button"
                                    class="secret-toggle surface-action"
                                    title=${this.t('variables_panel.remove')}
                                    @click=${() => this._remove(key)}
                                >
                                    <platform-icon name="trash" size="16"></platform-icon>
                                </button>
                            `}
                        </div>
                    `)}
            </div>
        `;
    }
}

customElements.define('platform-variables-panel', PlatformVariablesPanel);
