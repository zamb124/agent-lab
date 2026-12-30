import type { CrawlJob } from '@platform/lib/events/wire/search.gen.js';
import { inlineHeading } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-animated-number.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class CrawlReportRunningBanner extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        runningJob: { type: Object },
    };
    declare runningJob: CrawlJob | null;


    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; }
            .running-banner {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                margin-bottom: var(--space-4);
                border-radius: var(--radius-lg);
                border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
                background: color-mix(in srgb, var(--accent) 8%, var(--glass-solid-subtle));
            }
            .running-banner-title { ${inlineHeading} }
            .running-banner-stats {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
                font-size: var(--text-sm);
                color: var(--text-secondary);
                font-family: var(--font-mono);
            }
            .stat-item {
                display: inline-flex;
                align-items: baseline;
                gap: var(--space-1);
            }
            @container crawl-report (max-width: 520px) {
                .running-banner { padding: var(--space-3); gap: var(--space-2); }
                .running-banner-stats {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    width: 100%;
                    font-size: var(--text-xs);
                    font-family: var(--font-sans);
                    font-variant-numeric: tabular-nums;
                    gap: var(--space-1);
                }
                .stat-item { flex-wrap: wrap; }
            }
            .pulse-dot {
                width: 8px;
                height: 8px;
                border-radius: var(--radius-full);
                background: var(--accent);
            }
            @media (prefers-reduced-motion: no-preference) {
                .pulse-dot { animation: crawl-pulse var(--motion-duration-loading) ease-in-out infinite; }
            }
            @keyframes crawl-pulse {
                0%, 100% { opacity: 0.35; transform: scale(0.9); }
                50% { opacity: 1; transform: scale(1); }
            }
        `,
    ];

    private stat(label: string, value: number | undefined) {
        return html`
            <span class="stat-item">
                <span>${label}</span>
                <platform-animated-number .value=${value === undefined ? 0 : value} .locale=${this.platformLocale}></platform-animated-number>
            </span>
        `;
    }

    override render(): TemplateResult | null {
        if (!this.runningJob) return null;
        return html`
            <div class="running-banner">
                <div class="running-banner-title">
                    <span class="pulse-dot"></span>
                    ${this.t('crawl_report_page.running_banner_title')}
                </div>
                <div class="running-banner-stats">
                    ${this.stat(this.t('crawl_report_page.running_stat_fetched'), this.runningJob.urls_fetched)}
                    ${this.stat(this.t('crawl_report_page.running_stat_indexed'), this.runningJob.urls_indexed)}
                    ${this.stat(this.t('crawl_report_page.running_stat_enriched'), this.runningJob.urls_enriched)}
                    ${this.stat(this.t('crawl_report_page.running_stat_errors'), this.runningJob.errors)}
                </div>
            </div>
        `;
    }
}

customElements.define('crawl-report-running-banner', CrawlReportRunningBanner);
