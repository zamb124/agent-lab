import { css, html, nothing, type PropertyDeclarations } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { CrawlProfileSummary, CrawlUrlListItem } from '@platform/lib/events/wire/search.gen.js';
import '@platform/lib/components/platform-metric-card.js';
import '@platform/lib/components/platform-animated-number.js';
import '@platform/lib/components/platform-icon.js';

export function urlCount(summary: CrawlProfileSummary, status: CrawlUrlListItem['crawl_status']): number {
    const row = summary.url_counts.find(item => item.status === status);
    return row ? row.count : 0;
}

export class CrawlReportMetricStrip extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        summary: { attribute: false },
    };
    declare summary: CrawlProfileSummary | null;

    static override styles = [
        PlatformElement.styles,
        css`
            :host {
                display: grid;
                grid-template-columns: repeat(4, minmax(0, 1fr));
                gap: var(--space-3);
                margin-bottom: var(--space-4);
            }
            platform-icon { color: var(--accent); }
            platform-icon[name="database"] { color: var(--success); }
            platform-icon[name="clock"] { color: var(--warning); }
            platform-icon[name="sparkle"] { color: var(--accent-secondary); }
            .detail {
                display: flex;
                align-items: baseline;
                flex-wrap: wrap;
                gap: var(--space-1);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-variant-numeric: tabular-nums;
            }
            platform-animated-number { font-weight: var(--font-semibold); }
            .failed { color: var(--error); }
            @container (max-width: 335px) {
                platform-icon { display: none; }
            }
            @container (max-width: 767px) {
                :host { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
            }
        `,
    ];

    private metric(icon: string, label: string, value: number | undefined, hint: string, count: number | undefined, failed = false) {
        return html`
            <platform-metric-card density="compact" .label=${label} .value=${value} .locale=${this.platformLocale}
                .displayValue=${value === undefined ? '—' : null}>
                <platform-icon slot="icon" size="16" name=${icon}></platform-icon>
                <span class=${failed && count ? 'detail failed' : 'detail'}>
                    ${count === undefined ? '—' : html`<platform-animated-number .value=${count}
                        .locale=${this.platformLocale}></platform-animated-number>`}
                    ${hint}
                </span>
            </platform-metric-card>
        `;
    }

    override render() {
        const summary = this.summary;
        if (!summary) return nothing;
        return html`
            ${this.metric('globe', this.t('crawl_report_page.domains_total'), summary.domains_total,
                this.t('crawl_report_page.domains_due'), summary.domains_due)}
            ${this.metric('database', this.t('crawl_report_page.urls_indexed'), urlCount(summary, 'indexed'),
                this.t('crawl_report_page.urls_failed'), urlCount(summary, 'failed'), true)}
            ${this.metric('sparkle', this.t('crawl_report_page.urls_enriched_total'), summary.urls_enriched_total,
                this.t('crawl_report_page.urls_enrichment_pending'), summary.urls_enrichment_pending)}
            ${this.metric('clock', this.t('crawl_report_page.urls_pending'), urlCount(summary, 'pending'),
                this.t('crawl_report_page.urls_fetching'), urlCount(summary, 'fetching'))}
        `;
    }
}

customElements.define('crawl-report-metric-strip', CrawlReportMetricStrip);
