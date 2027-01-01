import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { crawlContentTypeLabel, textOrDash } from './crawl-report-labels.js';
import '@platform/lib/components/fields/platform-field.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { CrawlPageFilterMetadata, CrawlStructuralSignals, CrawlUrlEnrichmentSnapshot } from '@platform/lib/events/wire/search.gen.js';

const AUDIENCE_LABELS = {
    general: 'crawl_report_page.audience_general',
    professional: 'crawl_report_page.audience_professional',
    developer: 'crawl_report_page.audience_developer',
    consumer: 'crawl_report_page.audience_consumer',
    internal: 'crawl_report_page.audience_internal',
};

const FRESHNESS_LABELS = {
    evergreen: 'crawl_report_page.freshness_evergreen',
    time_sensitive: 'crawl_report_page.freshness_time_sensitive',
    archival: 'crawl_report_page.freshness_archival',
};

export const crawlMetadataStyles = css`
    .meta-grid {
        display: grid;
        ${responsiveColumns('auto-fit', 14, 'rem')}
        gap: var(--space-3);
    }
    .meta-item {
        padding: var(--space-3);
        border: 1px solid var(--glass-border-subtle);
        border-radius: var(--radius-md);
        background: var(--glass-solid-subtle);
    }
    .meta-label {
        font-size: var(--text-xs);
        color: var(--text-tertiary);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
    }
    .meta-value {
        margin-top: var(--space-1);
        font-size: var(--text-sm);
        color: var(--text-primary);
        overflow-wrap: anywhere;
    }
`;

export class CrawlReportStructuralPanel extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        signals: { type: Object },
        locale: { type: String },
    };
    declare signals: CrawlStructuralSignals | null;
    declare locale: string;

    static override styles: CSSResultGroup = [PlatformElement.styles, crawlMetadataStyles];

    constructor() {
        super();
        this.signals = null;
        this.locale = 'en';
    }

    _item(labelKey: string, value: unknown) {
        return html`
            <div class="meta-item">
                <div class="meta-label">${this.t(labelKey)}</div>
                <div class="meta-value">${value}</div>
            </div>
        `;
    }

    _chips(labelKey: string, values: unknown) {
        if (!Array.isArray(values) || values.length === 0) {
            return this._item(labelKey, '—');
        }
        return html`
            <div class="meta-item">
                <div class="meta-label">${this.t(labelKey)}</div>
                <platform-field type="array" mode="view" pill-embed .value=${values}></platform-field>
            </div>
        `;
    }

    override render(): TemplateResult {
        const signals = this.signals;
        if (!signals) {
            return html`<div class="meta-value">${this.t('crawl_report_page.structural_empty')}</div>`;
        }
        const contentType = signals.content_type_hint
            ? crawlContentTypeLabel(this, signals.content_type_hint)
            : '—';
        return html`
            <div class="meta-grid">
                ${this._item('crawl_report_page.structural_title', textOrDash(signals.title))}
                ${this._item('crawl_report_page.structural_content_type_hint', contentType)}
                ${this._item('crawl_report_page.structural_date_published', formatPlatformDate(signals.date_published, this.locale))}
                ${this._item('crawl_report_page.structural_date_modified', formatPlatformDate(signals.date_modified, this.locale))}
                ${this._item('crawl_report_page.structural_author', textOrDash(signals.author))}
                ${this._item('crawl_report_page.structural_publisher', textOrDash(signals.publisher))}
                ${this._item('crawl_report_page.structural_language', textOrDash(signals.language))}
                ${this._chips('crawl_report_page.structural_category_hints', signals.category_hints)}
                ${this._chips('crawl_report_page.structural_topic_hints', signals.topic_hints)}
            </div>
        `;
    }
}

customElements.define('crawl-report-structural-panel', CrawlReportStructuralPanel);

export class CrawlReportFilterMetadataPanel extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        filterMetadata: { type: Object },
        enrichmentSnapshot: { type: Object },
        locale: { type: String },
    };
    declare filterMetadata: CrawlPageFilterMetadata | null;
    declare enrichmentSnapshot: CrawlUrlEnrichmentSnapshot | null;
    declare locale: string;

    static override styles: CSSResultGroup = [PlatformElement.styles, crawlMetadataStyles];

    constructor() {
        super();
        this.filterMetadata = null;
        this.enrichmentSnapshot = null;
        this.locale = 'en';
    }

    override render(): TemplateResult {
        const meta = this.filterMetadata;
        const snapshot = this.enrichmentSnapshot;
        if (!meta) {
            return html`<div class="meta-value">${this.t('crawl_report_page.enrichment_empty')}</div>`;
        }
        const topicTags = Array.isArray(meta.topic_tags) ? meta.topic_tags : [];
        const categoryPath = Array.isArray(meta.category_path) ? meta.category_path : [];
        return html`
            <div class="meta-grid">
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_page_title')}</div>
                    <div class="meta-value">${textOrDash(snapshot?.page_title)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_content_type')}</div>
                    <div class="meta-value">${crawlContentTypeLabel(this, meta.content_type)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_primary_topic')}</div>
                    <div class="meta-value">${meta.primary_topic}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_category_path')}</div>
                    <div class="meta-value">${categoryPath.length > 0
                        ? categoryPath.join(' / ')
                        : '—'}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_language')}</div>
                    <div class="meta-value">${meta.language}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_audience')}</div>
                    <div class="meta-value">${this.t(AUDIENCE_LABELS[meta.audience])}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_freshness')}</div>
                    <div class="meta-value">${meta.freshness_relevance
                        ? this.t(FRESHNESS_LABELS[meta.freshness_relevance])
                        : '—'}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_date_published')}</div>
                    <div class="meta-value">${formatPlatformDate(meta.date_published, this.locale)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_date_modified')}</div>
                    <div class="meta-value">${formatPlatformDate(meta.date_modified, this.locale)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_topic_tags')}</div>
                    <platform-field type="array" mode="view" pill-embed
                        .value=${topicTags}></platform-field>
                </div>
                ${snapshot?.page_summary ? html`
                    <div class="meta-item" style="grid-column: 1 / -1;">
                        <div class="meta-label">${this.t('crawl_report_page.url_detail_page_summary')}</div>
                        <div class="meta-value">${snapshot.page_summary}</div>
                    </div>
                ` : nothing}
            </div>
        `;
    }
}

customElements.define('crawl-report-filter-metadata-panel', CrawlReportFilterMetadataPanel);
