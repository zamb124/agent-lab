/**
 * platform-segmented-control — pill segmented selector (tabs / mode toggle).
 *
 * Items: { value, label?, icon?, colored?, title?, tone?, disabled?, indicator?, closable? }
 * colored — brand/logo SVG через <platform-icon colored> (без monochrome fill override)
 * tone ∈ success | warning | error | info | accent | accent-secondary | accent-tertiary
 * Events: change { value }, segment-close { value }
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';

const SEGMENT_TONES = Object.freeze([
    'success',
    'warning',
    'error',
    'info',
    'accent',
    'accent-secondary',
    'accent-tertiary',
]);

export interface SegmentItem {
    value: string;
    label: string;
    icon: string;
    colored: boolean;
    title: string;
    tone: string;
    disabled: boolean;
    indicator: boolean;
    closable: boolean;
}

function _normalizeItem(item: Partial<SegmentItem> | null | undefined): SegmentItem | null {
    if (!item || typeof item !== 'object') {
        return null;
    }
    const value = item.value;
    if (typeof value !== 'string' || value.length === 0) {
        return null;
    }
    const label = typeof item.label === 'string' ? item.label : '';
    const icon = typeof item.icon === 'string' ? item.icon : '';
    const title = typeof item.title === 'string' && item.title.length > 0
        ? item.title
        : (label.length > 0 ? label : value);
    const toneRaw = typeof item.tone === 'string' ? item.tone : '';
    const tone = SEGMENT_TONES.includes(toneRaw) ? toneRaw : '';
    return {
        value,
        label,
        icon,
        colored: Boolean(item.colored),
        title,
        tone,
        disabled: Boolean(item.disabled),
        indicator: Boolean(item.indicator),
        closable: Boolean(item.closable),
    };
}

export class PlatformSegmentedControl extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        value: { type: String },
        items: { type: Array },
        density: { type: String, reflect: true },
        iconOnly: { type: Boolean, attribute: 'icon-only', reflect: true },
        fullWidth: { type: Boolean, attribute: 'full-width', reflect: true },
        orientation: { type: String, reflect: true },
        ariaLabel: { type: String, attribute: 'aria-label' },
        /** (item) => TemplateResult — кастомная иконка вместо platform-icon */
        renderIcon: { attribute: false },
    };
    declare value: string;
    declare items: Array<Partial<SegmentItem> | null | undefined>;
    declare density: string;
    declare iconOnly: boolean;
    declare fullWidth: boolean;
    declare orientation: string;
    declare ariaLabel: string;
    declare renderIcon: ((item: SegmentItem) => unknown) | null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: inline-flex;
                max-width: 100%;
                min-width: 0;
            }
            :host([full-width]) {
                display: flex;
                width: 100%;
            }
            .root {
                display: inline-flex;
                align-items: stretch;
                gap: 2px;
                padding: 3px;
                border-radius: var(--radius-full);
                border: 1px solid var(--border-subtle);
                background: var(--glass-solid-subtle);
                max-width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
            :host(:not([orientation='vertical'])) .root {
                overflow-x: auto;
                overscroll-behavior-inline: contain;
            }
            :host([full-width]) .root {
                width: 100%;
            }
            :host([orientation='vertical']) {
                display: flex;
                width: 100%;
            }
            :host([orientation='vertical']) .root {
                border-radius: var(--radius-lg);
                flex-direction: column;
                width: 100%;
                align-items: stretch;
            }
            :host([orientation='vertical']) .segment-wrap {
                border-radius: var(--radius-md);
                width: 100%;
            }
            :host([orientation='vertical']) .segment {
                width: 100%;
                justify-content: flex-start;
                padding: 0 var(--space-3);
            }
            .segment-wrap {
                display: inline-flex;
                align-items: stretch;
                border-radius: var(--radius-full);
                flex-shrink: 0;
                max-width: 100%;
            }
            :host([full-width]) .segment-wrap {
                flex: 1 1 0;
                min-width: 0;
            }
            .segment {
                position: relative;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-1);
                border: none;
                border-radius: inherit;
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
                font: inherit;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                transition: var(--motion-transition-colors);
                box-sizing: border-box;
                white-space: nowrap;
            }
            :host([density='dense']) .segment {
                min-height: 32px;
                padding: 0 var(--space-2);
            }
            :host([density='compact']) .segment {
                min-height: 28px;
                padding: 0 var(--space-2);
                font-size: var(--text-xs);
            }
            :host([full-width][density='compact']:not([orientation='vertical'])) .segment {
                padding-inline: var(--space-1);
            }
            :host(:not([density])) .segment,
            :host([density='default']) .segment {
                min-height: 36px;
                padding: 0 var(--space-3);
            }
            :host([icon-only]) .segment {
                width: 36px;
                min-width: 36px;
                padding: 0;
            }
            :host([icon-only][density='dense']) .segment {
                width: 32px;
                min-width: 32px;
            }
            :host([full-width]) .segment {
                flex: 1 1 0;
                min-width: 0;
            }
            @media (max-width: 767px), (pointer: coarse), (hover: none) {
                :host([density]) .segment,
                :host(:not([density])) .segment {
                    min-height: var(--control-height);
                }
                :host(:not([full-width])) .segment-wrap { min-width: var(--control-height); }
                :host(:not([full-width])) .segment { flex: 1; }
            }
            @media (hover: hover) and (pointer: fine) {
                .segment:enabled:hover:not([data-active='true']) { background: var(--glass-solid-medium); }
                .segment:enabled:hover:not([data-active='true'], [data-tone]) { color: var(--text-primary); }
                .segment:enabled:hover:not(:active)[data-active='true'] { background-image: linear-gradient(var(--glass-tint-medium), var(--glass-tint-medium)); }
            }
            .segment[data-active='true'] {
                background: var(--accent-subtle);
                color: var(--accent);
                box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 24%, transparent);
            }
            .segment[data-tone='success'] { color: var(--success); }
            .segment[data-tone='warning'] { color: var(--warning); }
            .segment[data-tone='error'] { color: var(--error); }
            .segment[data-tone='info'] { color: var(--text-blue); }
            .segment[data-tone='accent'] { color: var(--accent); }
            .segment[data-tone='accent-secondary'] { color: var(--accent-secondary); }
            .segment[data-tone='accent-tertiary'] { color: var(--accent-tertiary); }
            .segment[data-active='true'][data-tone='success'] {
                background: var(--success-bg);
                color: var(--success);
                box-shadow: inset 0 0 0 1px var(--success-border);
            }
            .segment[data-active='true'][data-tone='warning'] {
                background: var(--warning-bg);
                color: var(--warning);
                box-shadow: inset 0 0 0 1px var(--warning-border);
            }
            .segment[data-active='true'][data-tone='error'] {
                background: var(--error-bg);
                color: var(--error);
                box-shadow: inset 0 0 0 1px var(--error-border);
            }
            .segment[data-active='true'][data-tone='info'] {
                background: var(--info-bg);
                color: var(--text-blue);
                box-shadow: inset 0 0 0 1px var(--info-border);
            }
            .segment[data-active='true'][data-tone='accent'] {
                background: var(--accent-subtle);
                color: var(--accent);
                box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 24%, transparent);
            }
            .segment[data-active='true'][data-tone='accent-secondary'] {
                background: var(--accent-secondary-subtle);
                color: var(--accent-secondary);
                box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent-secondary) 35%, transparent);
            }
            .segment[data-active='true'][data-tone='accent-tertiary'] {
                background: var(--accent-tertiary-subtle);
                color: var(--accent-tertiary);
                box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent-tertiary) 35%, transparent);
            }
            .segment:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
            .segment-label {
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .indicator {
                position: absolute;
                top: 2px;
                right: 2px;
                width: 8px;
                height: 8px;
                border-radius: 50%;
                background: var(--warning);
                box-shadow: 0 0 6px var(--warning);
                pointer-events: none;
            }
            .segment-close {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 24px;
                min-width: 24px;
                border: none;
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
                font: inherit;
                font-size: 16px;
                line-height: 1;
                padding: 0;
            }
            .segment-wrap[data-active='true'] .segment-close { color: var(--text-secondary); }
            @media (hover: hover) and (pointer: fine) {
                .segment-wrap .segment-close:hover { color: var(--error); }
            }
            .segment-wrap :is(.segment, .segment-close):enabled:active {
                background-image: linear-gradient(var(--glass-tint-strong), var(--glass-tint-strong));
                box-shadow: var(--platform-btn-edge-pressed);
                transition: none;
            }
            :is(.segment, .segment-close) { -webkit-tap-highlight-color: transparent; }
            :is(.segment, .segment-close):focus-visible {
                outline: var(--focus-outline);
                outline-offset: -2px;
            }
            @media (pointer: coarse), (hover: none) {
                :host([density]) .segment, :host(:not([density])) .segment, .segment-close {
                    min-height: var(--control-min-tap-target);
                    min-width: var(--control-min-tap-target);
                }
                :host([full-width]) .segment-wrap { min-width: min-content; }
                :host([full-width]:not([orientation='vertical'])) .segment-wrap:has(.segment-close) {
                    flex-basis: var(--control-min-tap-target);
                }
            }
            @media (forced-colors: active) {
                .segment[aria-pressed="true"] { text-decoration: underline; outline: 1px solid Highlight; }
                .segment:focus-visible { outline: 2px dashed ButtonText; }
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.items = [];
        this.density = 'default';
        this.iconOnly = false;
        this.fullWidth = false;
        this.orientation = 'horizontal';
        this.ariaLabel = '';
        this.renderIcon = null;
    }

    _normalizedItems() {
        const out = [];
        for (const raw of this.items) {
            const item = _normalizeItem(raw);
            if (item) {
                out.push(item);
            }
        }
        return out;
    }

    _select(item: SegmentItem): void {
        if (item.disabled || item.value === this.value) {
            return;
        }
        this.value = item.value;
        this.emit('change', { value: item.value });
    }

    private _navigate(event: KeyboardEvent, items: SegmentItem[]): void {
        if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const vertical = this.orientation === 'vertical';
        const previous = vertical ? 'ArrowUp' : 'ArrowLeft';
        const next = vertical ? 'ArrowDown' : 'ArrowRight';
        if (![previous, next, 'Home', 'End'].includes(event.key)) return;
        const buttons = Array.from(this.renderRoot.querySelectorAll<HTMLButtonElement>('.segment'));
        const enabled = buttons.filter(button => !button.disabled);
        const index = enabled.findIndex(button => button === event.currentTarget);
        if (index < 0) return;
        const direction = !vertical && this.matches(':dir(rtl)') ? -1 : 1;
        const step = event.key === previous ? -direction : direction;
        const target = event.key === 'Home' ? enabled[0] : event.key === 'End' ? enabled.at(-1)
            : enabled[(index + step + enabled.length) % enabled.length];
        if (!target) return;
        const item = items[buttons.indexOf(target)];
        if (!item) return;
        event.preventDefault();
        event.stopPropagation();
        target.focus();
        this._select(item);
    }

    _close(e: Event, item: SegmentItem): void {
        e.stopPropagation();
        this.emit('segment-close', { value: item.value });
    }

    _renderSegmentIcon(item: SegmentItem): unknown {
        if (typeof this.renderIcon === 'function') {
            return this.renderIcon(item);
        }
        if (!item.icon) {
            return nothing;
        }
        return html`<platform-icon
            aria-hidden="true"
            name=${item.icon}
            size=${this.iconOnly ? 20 : 14}
            ?colored=${item.colored}
        ></platform-icon>`;
    }

    override render(): TemplateResult {
        const items = this._normalizedItems();
        const groupLabel = typeof this.ariaLabel === 'string' && this.ariaLabel.length > 0
            ? this.ariaLabel
            : nothing;
        return html`
            <div class="root" part="group" role="group" aria-label=${groupLabel}>
                ${items.map((item) => {
                    const active = item.value === this.value;
                    return html`
                        <div class="segment-wrap" data-active=${active ? 'true' : 'false'}>
                            <button
                                type="button"
                                class="segment"
                                data-active=${active ? 'true' : 'false'}
                                data-tone=${item.tone.length > 0 ? item.tone : nothing}
                                title=${item.title}
                                aria-label=${item.title}
                                aria-pressed=${active ? 'true' : 'false'}
                                ?disabled=${item.disabled}
                                @keydown=${(event: KeyboardEvent) => this._navigate(event, items)}
                                @click=${() => this._select(item)}
                            >
                                ${this._renderSegmentIcon(item)}
                                ${!this.iconOnly && item.label
                                    ? html`<span class="segment-label">${item.label}</span>`
                                    : nothing}
                                ${item.indicator ? html`<span class="indicator"></span>` : nothing}
                            </button>
                            ${item.closable
                                ? html`
                                    <button
                                        type="button"
                                        class="segment-close"
                                        title=${this.t('platform.segmented_close')}
                                        aria-label=${`${this.t('platform.segmented_close')} ${item.title}`}
                                        @click=${(e: Event) => this._close(e, item)}
                                    >×</button>
                                `
                                : nothing}
                        </div>
                    `;
                })}
            </div>
        `;
    }
}

customElements.define('platform-segmented-control', PlatformSegmentedControl);
