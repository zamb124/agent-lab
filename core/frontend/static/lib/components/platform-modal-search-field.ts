/**
 * Компактный поиск для header/toolbar/sidebar модалок: единая геометрия поля.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import './fields/platform-field.js';
import { deepFindFocusable } from './fields/platform-field-shell.js';

export class PlatformModalSearchField extends PlatformElement {
    static override properties: PropertyDeclarations = {
        value: { type: String },
        placeholder: { type: String },
        accessibleName: { type: String, attribute: 'accessible-name' },
        layout: { type: String, reflect: true },
    };

    declare value: string;
    declare placeholder: string;
    declare accessibleName: string;
    declare layout: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                box-sizing: border-box;
                font-size: var(--text-sm);
                line-height: 1;
            }

            :host([layout='header']) {
                flex: 0 1 220px;
                max-width: min(220px, 34vw);
                min-width: 120px;
            }

            :host([layout='toolbar']) {
                flex: 0 0 170px;
                max-width: 170px;
                min-width: 140px;
            }

            :host([layout='fill']) {
                width: 100%;
                min-width: 0;
            }

            @media (max-width: 767px) {
                :host([layout='fill']) {
                    --control-height-compact: var(--platform-bottom-nav-tap-target);
                }
            }

            platform-field {
                --field-pill-compact-radius: var(--radius-full);
                display: block;
                width: 100%;
            }

            platform-icon[slot='prefix'] {
                color: var(--text-tertiary);
            }

            platform-help-hint[slot='suffix'] {
                flex-shrink: 0;
                margin-inline-start: var(--space-1);
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.placeholder = '';
        this.accessibleName = '';
        this.layout = 'header';
    }

    override focus(options?: FocusOptions): void {
        deepFindFocusable(this.renderRoot)?.focus(options);
    }

    _onChange(e: CustomEvent<{ value?: unknown }>): void {
        e.stopPropagation();
        const rawValue = e.detail?.value;
        if (typeof rawValue !== 'string') {
            throw new TypeError('platform-modal-search-field: change expects string detail.value');
        }
        this.emit('change', { value: rawValue });
    }

    override render(): TemplateResult {
        return html`
            <platform-field
                type="string"
                mode="edit"
                pill-density="compact"
                input-type="search"
                .value=${this.value}
                aria-label=${this.accessibleName || this.placeholder}
                .placeholder=${this.placeholder}
                @change=${this._onChange}
            >
                <platform-icon slot="prefix" name="search" size="16"></platform-icon>
                <slot name="suffix" slot="suffix"></slot>
            </platform-field>
        `;
    }
}

customElements.define('platform-modal-search-field', PlatformModalSearchField);
