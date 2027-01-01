import { css, html, nothing } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { MOBILE_MAX_WIDTH_PX } from '../utils/viewport-breakpoints.js';
import { toolbarFieldRadii } from '../styles/shared/field-pill.styles.js';
import './platform-icon.js';

/** Поиск остаётся в строке. Дополнительные поля сохраняют состояние в одном слоте. */
export class PlatformFilterBar extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = {
        activeCount: { type: Number, attribute: 'active-count' },
        expanded: { state: true },
    };
    declare activeCount: number;
    declare private expanded: boolean;

    constructor() {
        super();
        this.activeCount = 0;
        this.expanded = false;
    }

    static override styles = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                container: filter-bar / inline-size;
                margin-bottom: var(--page-section-gap);
            }
            .bar {
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            ::slotted([slot="search"]) {
                min-width: 0;
                flex: 1 1 220px;
                max-width: 360px;
            }
            .options, .fields { display: contents; }
            :host([grid]) .options {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-2);
                width: 100%;
            }
            :host([grid]) .fields {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-2);
                padding: var(--space-3);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
            }
            .options ::slotted(*) { min-width: 0; max-width: 100%; }
            .options ::slotted(platform-searchable-combobox) { flex: 0 1 220px; }
            ::slotted(platform-field[slot="search"]),
            :host(:not([grid])) .fields ::slotted(:is(platform-field, platform-searchable-combobox, platform-date-picker)) {
                ${toolbarFieldRadii}
            }
            .toggle.btn { display: none; }
            @container filter-bar (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
                :host([grid]) .fields { grid-template-columns: repeat(2, minmax(0, 1fr)); }
                ::slotted([slot="search"]) { flex: 1 1 0; max-width: none; }
                :where(:host(:not([pinned]))) .toggle.btn {
                    display: inline-flex;
                    min-height: var(--control-height);
                    padding: 0 var(--space-3);
                    font-size: var(--text-sm);
                }
                slot[data-filled] + .toggle {
                    min-height: var(--control-height-compact);
                    min-width: var(--control-height-compact);
                    padding-inline: var(--space-2);
                    border-radius: var(--radius-full);
                }
                :host(:has(platform-modal-search-field[slot="search"])) slot[data-filled] + .toggle {
                    min-height: var(--toolbar-action-height);
                    min-width: var(--toolbar-action-height);
                }
                slot[data-regular-field] + .toggle {
                    align-self: flex-end;
                    min-height: var(--control-height);
                    min-width: var(--control-height);
                }
                slot[data-filled] + .toggle .caption,
                slot[data-filled] + .toggle .chevron { display: none; }
                .toggle[aria-expanded="true"], .toggle.active {
                    background: var(--selection-bg);
                    color: var(--selection-text);
                }
                .options {
                    display: grid;
                    grid-template-columns: minmax(0, 1fr);
                    flex: 0 0 100%;
                    min-width: 0;
                    gap: var(--space-2);
                }
                :host(:not([pinned])) .bar .toggle[aria-expanded="false"] + .options { display: none; }
                @media (prefers-reduced-motion: no-preference) {
                    .toggle[aria-expanded="true"] + .options {
                        animation: platformMotionEnterUp var(--motion-duration-enter) var(--motion-ease-decelerate);
                    }
                }
            }
            @media (pointer: coarse), (hover: none) {
                .bar .toggle.btn {
                    min-inline-size: var(--control-min-tap-target);
                    min-block-size: var(--control-min-tap-target);
                }
            }
            @container filter-bar (max-width: 480px) {
                :host([grid]) .fields { grid-template-columns: minmax(0, 1fr); }
            }
        `,
    ];

    private onSearchSlotChange(event: Event): void {
        const slot = event.currentTarget;
        if (slot instanceof HTMLSlotElement) {
            const [search] = slot.assignedElements({ flatten: true });
            slot.toggleAttribute('data-filled', Boolean(search));
            slot.toggleAttribute('data-regular-field', Boolean(search?.matches('platform-field:not([pill-density])')));
        }
    }

    collapse(): void {
        if (!this.expanded) return;
        const restoreFocus = this.matches(':focus-within');
        this.expanded = false;
        const toggle = this.renderRoot.querySelector<HTMLButtonElement>('.toggle');
        if (restoreFocus && toggle?.offsetWidth) toggle.focus({ preventScroll: true });
    }

    override render() {
        return html`
            <div class="bar">
                <slot name="search" @slotchange=${this.onSearchSlotChange}></slot>
                <button type="button" class="btn btn-secondary toggle ${this.activeCount ? 'active' : ''}"
                    title=${this.t('platform.filters')}
                    aria-label=${this.activeCount ? `${this.t('platform.filters')} (${this.activeCount})` : this.t('platform.filters')}
                    aria-expanded=${String(this.expanded)} aria-controls="filters"
                    @click=${() => { this.expanded = !this.expanded; }}>
                    <platform-icon name="filter" size="16"></platform-icon>
                    <span class="caption">${this.t('platform.filters')}</span>
                    ${this.activeCount > 0 ? html`<strong>${this.activeCount}</strong>` : nothing}
                    <platform-icon class="chevron" name=${this.expanded ? 'chevron-up' : 'chevron-down'} size="14"></platform-icon>
                </button>
                <div id="filters" class="options">
                    <slot name="hint"></slot>
                    <div class="fields"><slot></slot></div>
                    <slot name="actions"></slot>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-filter-bar', PlatformFilterBar);
