import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { crawlStatusLabel, crawlCategoryLabel, crawlContentTypeLabel } from './crawl-report-labels.js';
import { html, css } from 'lit';
import { sortByInstant } from '@platform/lib/utils/instant.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-mini-bar-chart.js';
import '@platform/lib/components/platform-sparkline.js';
import '@platform/lib/components/platform-metric-card.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { CrawlDomain, CrawlJob, CrawlProfileSummary } from '@platform/lib/events/wire/search.gen.js';
import {
    CATEGORY_CHART_COLORS,
    DOMAIN_STATUS_CHART_COLORS,
    URL_STATUS_CHART_COLORS,
} from './crawl-report-chart-colors.js';

function hasOwnKey<T extends object>(catalog: T, key: string): key is Extract<keyof T, string> {
    return Object.prototype.hasOwnProperty.call(catalog, key);
}

function chartColor<T extends object>(catalog: T, status: unknown): string {
    if (typeof status !== 'string' || !hasOwnKey(catalog, status)) {
        return 'var(--text-tertiary)';
    }
    const color = catalog[status];
    return typeof color === 'string' ? color : 'var(--text-tertiary)';
}

export class CrawlReportChartsPanel extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        summary: { type: Object },
        jobs: { type: Array },
        domains: { type: Array },
    };
    declare summary: CrawlProfileSummary;
    declare jobs: readonly CrawlJob[];
    declare domains: readonly CrawlDomain[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; margin-bottom: var(--space-4); }
            .panel-body {
                display: grid;
                ${responsiveColumns('auto-fit', 16, 'rem')}
                gap: var(--space-4);
            }
            .chart-card {
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--glass-solid-medium) 35%, transparent);
            }
            .chart-title {
                font-size: var(--text-xs);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
                color: var(--text-tertiary);
                margin-bottom: var(--space-3);
            }
            .funnel-grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-2);
            }
        `,
    ];

    _urlSegments() {
        if (!this.summary || !Array.isArray(this.summary.url_counts)) return [];
        return this.summary.url_counts.map((row) => ({
            key: row.status,
            label: crawlStatusLabel(this, row.status),
            value: row.count,
            color: chartColor(URL_STATUS_CHART_COLORS, row.status),
        }));
    }

    _domainSegments() {
        if (!this.summary || !Array.isArray(this.summary.domain_counts)) return [];
        return this.summary.domain_counts.map((row) => ({
            key: row.status,
            label: crawlStatusLabel(this, row.status),
            value: row.count,
            color: chartColor(DOMAIN_STATUS_CHART_COLORS, row.status),
        }));
    }

    _categorySegments() {
        const counts = new Map<string, number>();
        for (const domain of this.domains) {
            const category = domain.category;
            const stored = counts.get(category);
            counts.set(category, (stored === undefined ? 0 : stored) + 1);
        }
        const entries = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
        return entries.map(([category, value], index) => ({
            key: category,
            label: crawlCategoryLabel(this, category),
            value,
            color: CATEGORY_CHART_COLORS[index % CATEGORY_CHART_COLORS.length],
        }));
    }

    _contentTypeSegments() {
        if (!this.summary || !Array.isArray(this.summary.content_type_counts)) return [];
        return this.summary.content_type_counts.slice(0, 10).map((row, index) => ({
            key: row.status,
            label: crawlContentTypeLabel(this, row.status),
            value: row.count,
            color: CATEGORY_CHART_COLORS[index % CATEGORY_CHART_COLORS.length],
        }));
    }

    _primaryTopicSegments() {
        if (!this.summary || !Array.isArray(this.summary.primary_topic_counts)) return [];
        return this.summary.primary_topic_counts.slice(0, 10).map((row, index) => ({
            key: row.status,
            label: row.status,
            value: row.count,
            color: CATEGORY_CHART_COLORS[(index + 3) % CATEGORY_CHART_COLORS.length],
        }));
    }

    _jobSparklinePoints() {
        const sorted = sortByInstant([...this.jobs], job => job.started_at, 'asc').slice(-24);
        return sorted.map((job) => ({
            label: job.started_at,
            value: job.urls_indexed === undefined ? null : job.urls_indexed,
        }));
    }

    private funnelMetrics() {
        const running = this.summary.running_job;
        const jobs = running ? [running] : this.jobs.slice(0, 12);
        const total = (key: 'urls_fetched' | 'urls_indexed' | 'urls_enriched' | 'errors') =>
            jobs.reduce((sum, job) => sum + (job[key] === undefined ? 0 : job[key]), 0);
        return [
            { label: this.t('crawl_report_page.running_stat_fetched'), value: total('urls_fetched') },
            { label: this.t('crawl_report_page.running_stat_indexed'), value: total('urls_indexed') },
            { label: this.t('crawl_report_page.running_stat_enriched'), value: total('urls_enriched') },
            { label: this.t('crawl_report_page.running_stat_errors'), value: total('errors') },
        ];
    }

    override render(): TemplateResult {
        return html`
            <div class="panel-body">
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_urls_by_status')}</div>
                    <platform-mini-bar-chart
                        .segments=${this._urlSegments()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-mini-bar-chart>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_domains_by_status')}</div>
                    <platform-mini-bar-chart
                        .segments=${this._domainSegments()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-mini-bar-chart>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_job_throughput')}</div>
                    <platform-sparkline
                        .points=${this._jobSparklinePoints()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-sparkline>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_enrichment_funnel')}</div>
                    <div class="funnel-grid">
                        ${this.funnelMetrics().map(metric => html`
                            <platform-metric-card .label=${metric.label} .value=${metric.value}
                                .locale=${this.platformLocale}></platform-metric-card>
                        `)}
                    </div>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_domains_by_category')}</div>
                    <platform-mini-bar-chart
                        .segments=${this._categorySegments()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-mini-bar-chart>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_urls_by_content_type')}</div>
                    <platform-mini-bar-chart
                        .segments=${this._contentTypeSegments()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-mini-bar-chart>
                </div>
                <div class="chart-card">
                    <div class="chart-title">${this.t('crawl_report_page.chart_urls_by_primary_topic')}</div>
                    <platform-mini-bar-chart
                        .segments=${this._primaryTopicSegments()}
                        .locale=${this.platformLocale}
                        emptyLabel=${this.t('crawl_report_page.chart_empty')}
                    ></platform-mini-bar-chart>
                </div>
            </div>
        `;
    }
}

customElements.define('crawl-report-charts-panel', CrawlReportChartsPanel);
