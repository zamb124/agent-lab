/**
 * platform-animated-number — плавная смена числового значения.
 */

import { html, css } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { styleMap } from 'lit/directives/style-map.js';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';

export class PlatformAnimatedNumber extends PlatformElement {
    static override properties: PropertyDeclarations = {
        value: { type: Number },
        locale: { type: String },
        durationMs: { type: Number },
        maximumFractionDigits: { type: Number },
    };

    declare value: number;
    declare locale: string;
    declare durationMs: number | null;
    declare maximumFractionDigits: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: inline-block;
                font-variant-numeric: tabular-nums;
            }
            .value { display: inline-block; }
            @media (prefers-reduced-motion: no-preference) {
                .changed {
                    animation: metric-update var(--motion-duration-enter) var(--motion-ease-decelerate);
                }
            }
            @keyframes metric-update {
                from { opacity: 0.64; transform: translateY(0.12em); }
                to { opacity: 1; transform: translateY(0); }
            }
        `,
    ];

    constructor() {
        super();
        this.value = 0;
        this.locale = 'en';
        this.durationMs = null;
        this.maximumFractionDigits = 0;
    }

    override render(): TemplateResult {
        if (!Number.isFinite(this.value)) {
            throw new Error('platform-animated-number: value must be finite number');
        }
        const formatted = formatPlatformNumber(this.value, this.locale, {
            maximumFractionDigits: this.maximumFractionDigits,
        });
        const animationDuration = this.durationMs === null ? null : `${this.durationMs}ms`;
        return html`${keyed(formatted, html`
            <span class="value ${this.hasUpdated ? 'changed' : ''}"
                style=${styleMap({ animationDuration })}>${formatted}</span>
        `)}`;
    }
}

customElements.define('platform-animated-number', PlatformAnimatedNumber);
