/**
 * platform-sparkline — мини line/area chart для time series.
 */

import { html, css, svg } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';

const SVG_WIDTH = 240;
const SVG_HEIGHT = 64;
const SVG_PADDING = 4;

export interface SparklinePoint {
    value: number | null;
    label?: string;
}

export class PlatformSparkline extends PlatformElement {
    static override properties: PropertyDeclarations = {
        points: { type: Array },
        locale: { type: String },
        stroke: { type: String },
        fill: { type: String },
        emptyLabel: { type: String },
    };

    declare points: SparklinePoint[];
    declare locale: string;
    declare stroke: string;
    declare fill: string;
    declare emptyLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
            }
            svg {
                width: 100%;
                height: auto;
                display: block;
            }
            .empty {
                font-size: var(--text-sm);
                color: var(--text-tertiary);
            }
        `,
    ];

    constructor() {
        super();
        this.points = [];
        this.locale = 'en';
        this.stroke = 'var(--accent)';
        this.fill = 'color-mix(in srgb, var(--accent) 18%, transparent)';
        this.emptyLabel = '';
    }

    override render(): TemplateResult {
        const values = this.points.flatMap(({ value }) => value === null ? [] : [value]);
        if (values.length === 0) return html`<div class="empty">${this.emptyLabel}</div>`;
        if (!values.every(Number.isFinite)) throw new Error('platform-sparkline: expected finite values or null');
        const min = Math.min(...values, 0);
        const range = Math.max(...values, 1) - min;
        const bottom = SVG_HEIGHT - SVG_PADDING;
        const runs: { x: number; y: number }[][] = [];
        const description = this.points.map(({label, value}, index) => {
            if (value !== null) {
                const offset = this.points.length === 1 ? 0.5 : index / (this.points.length - 1);
                const x = SVG_PADDING + offset * (SVG_WIDTH - 2 * SVG_PADDING);
                const y = bottom - ((value - min) / range) * (bottom - SVG_PADDING);
                const run = runs.at(-1);
                if (!run || this.points[index - 1]?.value === null) runs.push([{ x, y }]);
                else run.push({ x, y });
            }
            const formatted = formatPlatformNumber(value, this.locale);
            return label ? `${label}: ${formatted}` : formatted;
        }).join(' · ');
        return html`
            <svg viewBox="0 0 ${SVG_WIDTH} ${SVG_HEIGHT}" preserveAspectRatio="none" role="img" aria-label=${description}>
                ${runs.map(run => {
                    const first = run[0];
                    const last = run.at(-1);
                    if (!first || !last) return null;
                    if (run.length === 1) return svg`<circle cx=${first.x} cy=${first.y} r="3" fill=${this.stroke}></circle>`;
                    const line = 'M ' + run.map(({x, y}) => `${x} ${y}`).join(' L ');
                    const area = `${line} L ${last.x} ${bottom} L ${first.x} ${bottom} Z`;
                    return svg`
                        <path d=${area} fill=${this.fill} stroke="none"></path>
                        <path d=${line} fill="none" stroke=${this.stroke} stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path>`;
                })}
            </svg>
        `;
    }
}

customElements.define('platform-sparkline', PlatformSparkline);
