/**
 * graph-timeline — вертикальный ползунок временного диапазона графа.
 *
 * Композиционный child-компонент: эмитит `timeline-change`
 * (detail = { startPercent, endPercent }).
 */

import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import { compactGraphPanel } from '../styles/networkle-shared.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import { clampTimelinePercents } from '../_helpers/networkle-timeline-range.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

function inputNumber(event: Event): number {
    const input = event.target;
    if (!(input instanceof HTMLInputElement)) {
        throw new Error('graph-timeline: input required');
    }
    return Number(input.value);
}

export class NetworkleGraphTimeline extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        minTimestamp: { type: Number },
        maxTimestamp: { type: Number },
        startPercent: { type: Number },
        endPercent: { type: Number },
    };
    declare minTimestamp: number;
    declare maxTimestamp: number;
    declare startPercent: number;
    declare endPercent: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                align-items: center;
                width: var(--graph-rail-width);
                padding: var(--space-2) var(--space-1);
                gap: var(--space-2);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 14px;
                backdrop-filter: blur(6px);
                pointer-events: none;
            }

            .title {
                font-size: 9px;
                color: var(--text-secondary);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }

            .sliders {
                position: relative;
                width: 28px;
                height: 220px;
                display: flex;
                align-items: center;
                justify-content: center;
            }

            .track {
                position: absolute;
                width: 3px;
                height: 100%;
                border-radius: 2px;
                background: var(--glass-border-subtle);
            }

            .track-active {
                position: absolute;
                top: var(--range-end);
                bottom: var(--range-start);
                width: 3px;
                border-radius: 2px;
                background: var(--accent);
                opacity: 0.55;
            }

            .slider {
                position: absolute;
                width: 220px;
                height: 28px;
                margin: 0;
                transform: rotate(-90deg);
                transform-origin: center center;
                background: transparent;
                pointer-events: none;
                -webkit-appearance: none;
                appearance: none;
            }

            .slider::-webkit-slider-runnable-track {
                background: transparent;
                height: 4px;
            }

            .slider::-webkit-slider-thumb {
                pointer-events: auto;
                -webkit-appearance: none;
                appearance: none;
                width: 16px;
                height: 16px;
                border-radius: 50%;
                background: var(--info);
                cursor: pointer;
                border: 2px solid var(--glass-border-strong);
                margin-top: -6px;
                box-shadow: var(--glass-shadow-medium);
            }

            .slider.start { z-index: 2; }
            .slider.end { z-index: 1; }
            .slider.end::-webkit-slider-thumb { background: var(--warning); }

            .date-label {
                font-size: 8px;
                color: var(--text-tertiary);
                text-align: center;
                line-height: 1.2;
            }

            .reset-btn {
                width: 24px;
                height: 24px;
                border: 1px solid var(--glass-border-subtle);
                border-radius: 6px;
                background: var(--glass-solid-subtle);
                color: var(--text-tertiary);
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                pointer-events: auto;
                transition: background 0.14s;
            }

            .reset-btn:hover {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
            }

            @media (max-width: 1199px) {
                .sliders { height: 160px; }
                .slider { width: 160px; }
            }

            ${compactGraphPanel(css`
                :host {
                    width: auto;
                    display: grid;
                    grid-template-columns: 1fr 1fr auto;
                    gap: 0 var(--space-2);
                    padding-inline: var(--space-3);
                }
                .title { grid-column: 1 / 3; font-size: var(--text-xs); }
                .sliders { grid-column: 1 / 3; grid-row: 2; width: 100%; height: var(--platform-bottom-nav-tap-target); }
                .slider { width: 100%; height: 100%; transform: none; }
                .track, .track-active { width: auto; height: 3px; }
                .track { inset-inline: 0; }
                .track-active { top: auto; bottom: auto; left: var(--range-start); right: var(--range-end); }
                .slider::-webkit-slider-thumb { width: 28px; height: 28px; margin-top: -12px; }
                .date-label { grid-row: 3; font-size: var(--text-xs); text-align: start; }
                .title + .date-label { grid-column: 2; text-align: end; }
                .reset-btn {
                    grid-column: 3;
                    grid-row: 1 / 4;
                    width: var(--platform-bottom-nav-tap-target);
                    height: var(--platform-bottom-nav-tap-target);
                }
            `)}
        `,
    ];

    constructor() {
        super();
        this.minTimestamp = 0;
        this.maxTimestamp = 0;
        this.startPercent = 0;
        this.endPercent = 100;
    }

    _formatDate(ts: number) {
        if (!ts) return '';
        return formatPlatformDate(ts, this.platformLocale);
    }

    _timelineSpanOk() {
        return (
            typeof this.minTimestamp === 'number'
            && typeof this.maxTimestamp === 'number'
            && Number.isFinite(this.minTimestamp)
            && Number.isFinite(this.maxTimestamp)
            && this.maxTimestamp > this.minTimestamp
        );
    }

    _onStartInput(e: Event) {
        let start = Math.min(inputNumber(e), this.endPercent);
        let end = this.endPercent;
        if (this._timelineSpanOk()) {
            const c = clampTimelinePercents(start, end, this.minTimestamp, this.maxTimestamp);
            start = c.startPercent;
            end = c.endPercent;
        }
        this.startPercent = Math.max(0, start);
        this.endPercent = Math.min(100, end);
        this.emit('timeline-change', {
            startPercent: this.startPercent,
            endPercent: this.endPercent,
        });
    }

    _onEndInput(e: Event) {
        let start = this.startPercent;
        let end = Math.max(inputNumber(e), this.startPercent);
        if (this._timelineSpanOk()) {
            const c = clampTimelinePercents(start, end, this.minTimestamp, this.maxTimestamp);
            start = c.startPercent;
            end = c.endPercent;
        }
        this.startPercent = Math.max(0, start);
        this.endPercent = Math.min(100, end);
        this.emit('timeline-change', {
            startPercent: this.startPercent,
            endPercent: this.endPercent,
        });
    }

    _reset() {
        this.startPercent = 0;
        this.endPercent = 100;
        this.emit('timeline-change', { startPercent: 0, endPercent: 100 });
    }

    override render(): TemplateResult {
        return html`
            <span class="title">${this.t('graph.timeline_title')}</span>
            <span class="date-label">${this._formatDate(this.maxTimestamp)}</span>
            <div class="sliders">
                <div class="track"></div>
                <div
                    class="track-active"
                    style="--range-end:${100 - this.endPercent}%;--range-start:${this.startPercent}%"
                ></div>
                <input
                    class="slider start"
                    aria-label=${this.t('graph.timeline_start')}
                    type="range"
                    min="0"
                    max="100"
                    step="1"
                    .value=${String(this.startPercent)}
                    @input=${this._onStartInput}
                />
                <input
                    class="slider end"
                    aria-label=${this.t('graph.timeline_end')}
                    type="range"
                    min="0"
                    max="100"
                    step="1"
                    .value=${String(this.endPercent)}
                    @input=${this._onEndInput}
                />
            </div>
            <span class="date-label">${this._formatDate(this.minTimestamp)}</span>
            <button class="reset-btn" type="button" title=${this.t('graph.timeline_reset')} @click=${this._reset}>
                <platform-icon name="refresh" size="16"></platform-icon>
            </button>
        `;
    }
}

customElements.define('networkle-graph-timeline', NetworkleGraphTimeline);
