/**
 * platform-echarts-host — Apache ECharts в Lit (lazy script, ResizeObserver, dispose).
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { prefersReducedMotion } from '../utils/motion.js';
import { isPlainRecord } from '../events/payload.js';
import { vizColors, watchVizTheme } from '../utils/viz-theme.js';
import { PlatformElement } from '../platform-element/index.js';

type EchartsApi = typeof import('echarts');
type EchartsInstance = ReturnType<EchartsApi['init']>;

let _echartsPromise: Promise<EchartsApi> | null = null;

function loadEcharts(): Promise<EchartsApi> {
    if (!_echartsPromise) {
        _echartsPromise = import('echarts');
    }
    return _echartsPromise;
}

function platformEchartsTheme(host: HTMLElement) {
    const pick = vizColors(host);
    return {
        color: [
            pick('--accent', '#3b82f6'),
            pick('--success', '#22c55e'),
            pick('--warning', '#f59e0b'),
            pick('--danger', '#ef4444'),
            pick('--info', '#06b6d4'),
        ],
        backgroundColor: 'transparent',
        textStyle: {
            color: pick('--text-primary', '#e2e8f0'),
            fontFamily: pick('--font-sans', 'system-ui, sans-serif'),
        },
        title: {
            textStyle: { color: pick('--text-primary', '#e2e8f0') },
            subtextStyle: { color: pick('--text-secondary', '#94a3b8') },
        },
        legend: {
            textStyle: { color: pick('--text-secondary', '#94a3b8') },
        },
        categoryAxis: {
            axisLine: { lineStyle: { color: pick('--glass-border-subtle', '#334155') } },
            axisLabel: { color: pick('--text-secondary', '#94a3b8') },
            splitLine: { lineStyle: { color: pick('--glass-border-subtle', '#1e293b') } },
        },
        valueAxis: {
            axisLine: { lineStyle: { color: pick('--glass-border-subtle', '#334155') } },
            axisLabel: { color: pick('--text-secondary', '#94a3b8') },
            splitLine: { lineStyle: { color: pick('--glass-border-subtle', '#1e293b') } },
        },
    };
}

export class PlatformEchartsHost extends PlatformElement {
    static override properties: PropertyDeclarations = {
        option: { type: Object, attribute: false },
        suspended: { type: Boolean, reflect: true },
        compact: { type: Boolean, reflect: true },
    };
    declare option: Record<string, unknown> | null;
    declare suspended: boolean;
    declare compact: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
                width: 100%;
            }
            :host([compact]) {
                flex: none;
                height: 280px;
            }
            .chart {
                flex: 1;
                min-width: 0;
                min-height: 0;
                width: 100%;
                height: 100%;
            }
            .state {
                display: flex;
                flex: 1;
                align-items: center;
                justify-content: center;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                padding: var(--space-4);
            }
            .state-error {
                color: var(--error);
            }
        `,
    ];

    private _chart: EchartsInstance | null;
    private _resizeObserver: ResizeObserver | null;
    private _loadError: string;
    private _bootToken: number;

    constructor() {
        super();
        this.option = null;
        this.suspended = false;
        this.compact = false;
        this._chart = null;
        this._resizeObserver = null;
        this._loadError = '';
        this._bootToken = 0;
        watchVizTheme(this, () => {
            this._teardown();
            void this._syncChart();
        });
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (!this.isConnected) return;
        if (changed.has('option') || changed.has('suspended')) {
            void this._syncChart();
        }
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.hasUpdated) void this._syncChart();
    }

    override disconnectedCallback(): void {
        this._teardown();
        super.disconnectedCallback();
    }

    _teardown() {
        this._bootToken++;
        if (this._resizeObserver) {
            this._resizeObserver.disconnect();
            this._resizeObserver = null;
        }
        if (this._chart) {
            this._chart.dispose();
            this._chart = null;
        }
    }

    async _syncChart() {
        const token = ++this._bootToken;
        const option = this.option;
        if (this.suspended || !option) {
            this._teardown();
            return;
        }
        if (this._loadError) {
            this._loadError = '';
            this.requestUpdate();
        }
        await this.updateComplete;
        if (token !== this._bootToken) {
            return;
        }
        const root = this.renderRoot?.querySelector('.chart');
        if (!(root instanceof HTMLElement)) {
            throw new Error('platform-echarts-host: chart root must be an element');
        }
        try {
            const echarts = await loadEcharts();
            if (token !== this._bootToken) {
                return;
            }
            if (!this._chart) {
                this._chart = echarts.init(root, platformEchartsTheme(this), { renderer: 'canvas' });
                this._resizeObserver = new ResizeObserver(() => {
                    if (this._chart && !this.suspended) {
                        this._chart.resize();
                    }
                });
                this._resizeObserver.observe(root);
            }
            this._chart.setOption({
                ...option,
                aria: { enabled: true, ...(isPlainRecord(option.aria) ? option.aria : {}) },
                ...(prefersReducedMotion() ? { animation: false } : {}),
            }, { notMerge: true });
            this._chart.resize();
        } catch (error) {
            if (token !== this._bootToken) return;
            this._teardown();
            this._loadError = error instanceof Error ? error.message : String(error);
            this.requestUpdate();
            this.emit('editor-error', { code: 'echarts_init_failed', message: this._loadError });
        }
    }

    exportPngDataUrl() {
        if (!this._chart) {
            throw new Error('echarts instance not ready');
        }
        return this._chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: getComputedStyle(this).getPropertyValue('--bg-primary').trim() });
    }

    override render(): TemplateResult {
        if (this._loadError && this.option) {
            return html`<div role="alert" class="state state-error">${this._loadError}</div>`;
        }
        if (!this.option) {
            return html`<div class="state">No chart option</div>`;
        }
        return html`<div class="chart" part="chart"></div>`;
    }
}

customElements.define('platform-echarts-host', PlatformEchartsHost);
