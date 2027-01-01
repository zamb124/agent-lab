/** Общая оболочка поля. Слоты prefix и suffix находятся в строке ввода. */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import '../platform-help-hint.js';

const EDITABLE = 'input:not([type="hidden"]), textarea, select, [contenteditable="true"]';
const FOCUSABLE = `${EDITABLE}, button, [tabindex]`;

export function deepFindFocusable(root: ParentNode): HTMLElement | SVGElement | null {
    // Compound fields may render a remove or clear button before their input.
    const direct = root.querySelector(EDITABLE) ?? root.querySelector(FOCUSABLE);
    if (direct instanceof HTMLElement || direct instanceof SVGElement) {
        return direct;
    }
    for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot) {
            const found = deepFindFocusable(el.shadowRoot);
            if (found) return found;
        }
    }
    return null;
}

export class PlatformFieldShell extends PlatformElement {
    static override properties: PropertyDeclarations = {
        label: { type: String },
        density: { type: String },
        embed: { type: Boolean },
        editable: { type: Boolean },
        disabled: { type: Boolean },
        multiline: { type: Boolean },
        /** Растянуть pill на всю высоту хоста (редакторы: markdown, CodeMirror). */
        fill: { type: Boolean, reflect: true },
        error: { type: String },
        hint: { type: String },
        hintSummary: { type: String, attribute: 'hint-summary' },
        hintDetails: { type: String, attribute: 'hint-details' },
        hintDocHref: { type: String, attribute: 'hint-doc-href' },
        hintDocLabel: { type: String, attribute: 'hint-doc-label' },
    };

    declare label: string;
    declare density: string;
    declare embed: boolean;
    declare editable: boolean;
    declare disabled: boolean;
    declare multiline: boolean;
    declare fill: boolean;
    declare error: string;
    declare hint: string;
    declare hintSummary: string;
    declare hintDetails: string;
    declare hintDocHref: string;
    declare hintDocLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
            }

            :host([fill]) {
                display: flex;
                flex-direction: column;
            }

            :host([fill]) fieldset.field-pill {
                flex: 1 1 auto;
                min-height: 0;
                display: flex;
                flex-direction: column;
            }

            :host([fill]) .field-pill-body,
            :host([fill]) .field-pill-control,
            :host([fill]) .field-pill-control-main,
            :host([fill]) slot:not([name])::slotted(*) {
                display: flex;
                flex-direction: column;
                flex: 1 1 auto;
                min-height: 0;
            }
            :host([fill]) .field-pill-control {
                flex-direction: row;
                align-items: stretch;
            }
        `,
    ];

    constructor() {
        super();
        this.label = '';
        this.density = 'default';
        this.embed = false;
        this.editable = false;
        this.disabled = false;
        this.multiline = false;
        this.fill = false;
        this.error = '';
        this.hint = '';
        this.hintSummary = '';
        this.hintDetails = '';
        this.hintDocHref = '';
        this.hintDocLabel = '';
    }

    override willUpdate(changedProps: PropertyValues<this>): void {
        super.willUpdate(changedProps);
        if (changedProps.has('density')) {
            const v = this.density;
            if (v !== 'default' && v !== 'compact' && v !== 'dense') {
                throw new Error(
                    `platform-field-shell: density must be "default", "compact" or "dense", got "${v}"`,
                );
            }
        }
    }

    _onPillClick(e: MouseEvent): void {
        if (!this.editable || this.disabled) return;
        const path = e.composedPath();
        for (const node of path) {
            if (node === this.renderRoot?.querySelector('fieldset')) break;
            if (node instanceof HTMLElement
                && node.matches('input, textarea, select, button, a[href], [tabindex], [contenteditable="true"], platform-help-hint, platform-popover')) {
                return;
            }
        }
        const slot = this.renderRoot?.querySelector('.field-pill-control-main slot:not([name])');
        if (!(slot instanceof HTMLSlotElement)) return;
        for (const el of slot.assignedElements({ flatten: true })) {
            let target: Element | null = null;
            if (el.matches?.(FOCUSABLE)) {
                target = el;
            } else if (el.shadowRoot) {
                target = deepFindFocusable(el.shadowRoot);
            } else {
                target = typeof el.querySelector === 'function' ? el.querySelector(FOCUSABLE) : null;
            }
            if (target instanceof HTMLElement) {
                e.preventDefault();
                if (target instanceof HTMLButtonElement) {
                    target.click();
                } else {
                    target.focus();
                    if (target.matches('input[role="combobox"]')) target.click();
                }
                return;
            }
        }
    }

    override render(): TemplateResult {
        const hasLabel = typeof this.label === 'string' && this.label !== '';
        const hasHint =
            (typeof this.hint === 'string' && this.hint !== '')
            || (typeof this.hintSummary === 'string' && this.hintSummary !== '')
            || (typeof this.hintDetails === 'string' && this.hintDetails !== '');
        const hasError = typeof this.error === 'string' && this.error !== '';
        const density =
            this.density === 'dense'
                ? 'field-pill--compact field-pill--dense'
                : this.density === 'compact'
                  ? 'field-pill--compact'
                  : '';
        const classes = [
            'field-pill',
            density,
            this.embed ? 'field-pill--embed' : '',
            this.multiline ? 'field-pill--textarea' : '',
            hasError ? 'field-pill--error' : '',
            this.disabled ? 'field-pill--disabled' : '',
        ].filter(Boolean).join(' ');
        return html`
            ${hasLabel || hasHint ? html`
                <div class="field-pill-caption" @click=${this._onPillClick}>
                    ${hasLabel ? html`<span class="field-pill-label">${this.label}</span>` : nothing}
                    ${hasHint ? html`<platform-help-hint
                        .text=${this.hint}
                        .summary=${this.hintSummary}
                        .details=${this.hintDetails}
                        .docHref=${this.hintDocHref}
                        .docLabel=${this.hintDocLabel}
                    ></platform-help-hint>` : nothing}
                </div>` : nothing}
            <fieldset
                class=${classes}
                data-mode=${this.editable ? 'edit' : 'view'}
                aria-label=${hasLabel ? this.label : nothing}
                aria-invalid=${hasError ? 'true' : nothing}
                aria-describedby=${hasError ? 'field-error' : nothing}
                @click=${this._onPillClick}
            >
                <div class="field-pill-body">
                    <div class="field-pill-control">
                        <slot name="prefix"></slot>
                        <div class="field-pill-control-main"><slot></slot></div>
                        <slot name="suffix"></slot>
                    </div>
                </div>
            </fieldset>
            ${hasError
                ? html`<div id="field-error" class="field-pill-message" role="alert">${this.error}</div>`
                : nothing}
        `;
    }
}

customElements.define('platform-field-shell', PlatformFieldShell);
