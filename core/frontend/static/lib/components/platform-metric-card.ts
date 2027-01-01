/**
 * platform-metric-card — метрика с анимированным значением.
 */

import { metricCaption, metricSurface } from '../styles/shared/metric.styles.js';
import { statusDot } from '../styles/shared/badge.styles.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import './platform-animated-number.js';

export class PlatformMetricCard extends PlatformElement {
    static override properties: PropertyDeclarations = {
        label: { type: String },
        value: { type: Number },
        displayValue: { type: String, attribute: 'display-value' },
        locale: { type: String },
        tone: { type: String },
        refreshing: { type: Boolean },
    };

    declare label: string;
    declare value: number;
    declare displayValue: string | null;
    declare locale: string;
    declare tone: string;
    declare refreshing: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                height: 100%;
                min-width: 0;
            }
            .card {
                ${metricSurface}
                position: relative;
                height: 100%;
                display: flex;
                flex-direction: column;
                overflow: hidden;
            }
            /* The grid reserves only as much space as the tallest label in this row. */
            :host([grouped]), :host([grouped]) .card {
                display: grid;
                grid-template-rows: subgrid;
                grid-row: span 3;
                row-gap: 0;
                height: auto;
            }
            :host([grouped]) .label { min-height: 0; align-self: start; }
            .card.tone-accent {
                border-color: color-mix(in srgb, var(--accent) 40%, transparent);
            }
            .card.tone-warn {
                border-color: color-mix(in srgb, var(--warning) 45%, transparent);
            }
            .card.tone-danger {
                border-color: color-mix(in srgb, var(--error) 45%, transparent);
            }
            .label {
                flex: 0 0 auto;
                min-height: calc(1.35em * 2);
                ${metricCaption}
            }
            @media (max-width: 480px) {
                .label { text-transform: none; letter-spacing: normal; }
            }
            :host([density="compact"]) .label {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-height: 0;
                text-transform: none;
                letter-spacing: normal;
                color: var(--text-secondary);
                font-weight: var(--font-medium);
            }
            :host(:is([grouped], [density="compact"])) .value-row,
            :host(:is([grouped], [density="compact"])) ::slotted(:not([slot])) { margin-block-start: var(--space-1); }
            :host([grouped][density="compact"]) .card { padding: var(--space-2); }
            :host([grouped][density="compact"]) .value { font-size: var(--text-lg); }
            .value-row {
                flex: 0 0 auto;
                display: flex;
                align-items: baseline;
                gap: var(--space-2);
                margin-top: var(--space-2);
            }
            ::slotted(*) { margin-block-start: var(--space-2); }
            .label ::slotted([slot="icon"]) { margin: 0; flex: none; }
            .value {
                min-width: 0;
                overflow-wrap: anywhere;
                font-variant-numeric: tabular-nums;
                font-size: var(--text-xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .refresh-indicator {
                ${statusDot}
                position: absolute;
                top: var(--space-3);
                right: var(--space-3);
                background: var(--accent);
                opacity: 0;
                transform: scale(0.8);
                transition: opacity var(--motion-duration-micro) var(--motion-ease-standard);
            }
            .refresh-indicator.active {
                opacity: 1;
                animation: metric-card-pulse var(--motion-duration-loading) var(--motion-ease-standard) infinite;
            }
            @media (prefers-reduced-motion: reduce) {
                .refresh-indicator { transition: none; transform: none; }
                .refresh-indicator.active { animation: none; }
            }
            @keyframes metric-card-pulse {
                0%, 100% { transform: scale(0.85); opacity: 0.35; }
                50% { transform: scale(1); opacity: 1; }
            }
        `,
    ];

    constructor() {
        super();
        this.label = '';
        this.value = 0;
        this.displayValue = null;
        this.locale = 'en';
        this.tone = '';
        this.refreshing = false;
    }

    override render(): TemplateResult {
        const toneClass = this.tone ? `tone-${this.tone}` : '';
        return html`
            <div class="card ${toneClass}">
                <div class="label"><slot name="icon"></slot>${this.label}</div>
                <div class="value-row" aria-busy=${String(this.refreshing)}>
                    <div class="value">
                        ${this.displayValue ?? html`
                            <platform-animated-number .value=${this.value} .locale=${this.locale}></platform-animated-number>
                        `}
                    </div>
                    <span class="refresh-indicator ${this.refreshing ? 'active' : ''}"></span>
                </div>
                <slot></slot>
            </div>
        `;
    }
}

customElements.define('platform-metric-card', PlatformMetricCard);
