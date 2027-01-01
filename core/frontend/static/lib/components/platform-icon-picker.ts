import { responsiveColumns } from '../styles/shared/grid.styles.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import './platform-popover.js';

export class PlatformIconPicker extends PlatformElement {
    static override properties: PropertyDeclarations = {
        value: { type: String },
        icons: { type: Array },
        placeholder: { type: String },
        disabled: { type: Boolean, reflect: true },
        _open: { state: true },
    };
    declare value: string;
    declare icons: unknown[];
    declare placeholder: string;
    declare disabled: boolean;
    declare _open: unknown;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                position: relative;
                width: 100%;
            }

            .trigger {
                width: 100%;
                min-height: var(--control-height);
                border: 1px solid var(--networkle-stroke);
                border-radius: var(--control-radius);
                background: var(--networkle-surface-elevated);
                color: var(--text-primary);
                padding: var(--space-2) var(--space-3);
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                cursor: pointer;
            }

            .trigger:focus-visible {
                outline: none;
                border-color: var(--accent);
                box-shadow: 0 0 0 1px var(--accent);
            }

            :host([disabled]) .trigger {
                opacity: 0.6;
                cursor: not-allowed;
            }

            .value-wrap {
                min-width: 0;
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                color: var(--text-primary);
            }

            .value-text {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                font-size: var(--text-base);
            }

            .chevron {
                color: var(--text-secondary);
                flex-shrink: 0;
            }

            .panel {
                width: min(560px, 90vw);
                padding: var(--space-2);
                display: grid;
                ${responsiveColumns('auto-fill', 132)}
                gap: var(--space-2);
            }

            .option {
                border: 1px solid var(--networkle-stroke);
                border-radius: var(--radius-md);
                background: var(--networkle-surface-elevated);
                color: var(--text-primary);
                min-height: 36px;
                padding: 0 var(--space-2);
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                cursor: pointer;
                font-size: var(--text-sm);
            }

            .option:hover {
                border-color: var(--selection-stroke);
            }

            .option.active {
                border-color: var(--selection-stroke);
                background: var(--selection-bg);
                color: var(--selection-text);
            }

            .option-label {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.icons = [];
        this.placeholder = 'Выберите иконку';
        this.disabled = false;
        this._open = false;
    }

    _onPopoverDismiss() {
        this._open = false;
    }

    _toggleOpen() {
        if (this.disabled) {
            return;
        }
        this._open = !this._open;
    }

    _selectIcon(iconName: string): void {
        if (this.disabled) {
            return;
        }
        this.value = iconName;
        this._open = false;
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: iconName },
            bubbles: true,
            composed: true,
        }));
    }

    _onTriggerKeyDown(event: KeyboardEvent): void {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            this._toggleOpen();
        }
        if (event.key === 'Escape') {
            this._open = false;
        }
    }

    _renderCurrentValue() {
        const selected = typeof this.value === 'string' ? this.value.trim() : '';
        if (!selected) {
            return html`<span class="value-text">${this.placeholder}</span>`;
        }
        return html`
            <platform-icon name=${selected} size="18"></platform-icon>
            <span class="value-text">${selected}</span>
        `;
    }

    override render(): TemplateResult {
        const options: string[] = Array.isArray(this.icons) ? (this.icons as string[]) : [];
        return html`
            <button
                type="button"
                class="trigger" aria-haspopup="listbox"
                ?disabled=${this.disabled}
                @click=${this._toggleOpen}
                @keydown=${this._onTriggerKeyDown}
                aria-expanded=${this._open ? 'true' : 'false'}
            >
                <span class="value-wrap">${this._renderCurrentValue()}</span>
                <platform-icon class="chevron" name="chevron-down" size="16"></platform-icon>
            </button>

            <platform-popover
                trigger="manual"
                role="listbox"
                placement="bottom-start"
                offset="8"
                .anchor=${this._open ? this.renderRoot.querySelector<HTMLElement>('.trigger') : null}
                ?open=${this._open && !this.disabled}
                @popover-dismiss=${this._onPopoverDismiss}
            >
                ${this._open ? html`
                    <div class="panel">
                        ${options.map((iconName: string) => html`
                            <button
                                type="button"
                                class="option ${this.value === iconName ? 'active' : ''}"
                                @click=${() => this._selectIcon(iconName)}
                            >
                                <platform-icon name=${iconName} size="16"></platform-icon>
                                <span class="option-label">${iconName}</span>
                            </button>
                        `)}
                    </div>
                ` : ''}
            </platform-popover>
        `;
    }
}

customElements.define('platform-icon-picker', PlatformIconPicker);
