import { html, css, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { markdownToHtml } from '@platform/lib/utils/markdown.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-segmented-control.js';
import { crawlMetadataStyles } from '../components/crawl-report/crawl-report-metadata-panels.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';
import { crawlStatusLabel, crawlTransportLabel, textOrDash } from '../components/crawl-report/crawl-report-labels.js';

import type { CrawlUrlDetail } from '@platform/lib/events/wire/search.gen.js';

const DETAIL_TABS = {
    metadata: 'crawl_report_page.url_detail_tab_metadata',
    structural: 'crawl_report_page.url_detail_tab_structural',
    enrichment: 'crawl_report_page.url_detail_tab_enrichment',
    fetched: 'crawl_report_page.url_detail_tab_fetched',
    indexed: 'crawl_report_page.url_detail_tab_indexed',
};

export class FrontendCrawlUrlDetailModal extends PlatformModal {
    static modalKind = 'frontend.crawl_url_detail';
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        crawl_url_id: { type: String },
        crawl_profile_id: { type: String },
        _activeTab: { state: true },
    };
    declare crawl_url_id: string;
    declare crawl_profile_id: string;
    declare _activeTab: string;
    private readonly _detailOp = this.useOp('search/crawl_url_detail');

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        crawlMetadataStyles,
        css`
            platform-segmented-control { margin-bottom: var(--space-4); }
            .meta-item.url { grid-column: 1 / -1; }
            crawl-report-filter-metadata-panel { display: block; margin-bottom: var(--space-4); }
            .markdown-preview {
                padding: var(--space-4);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                background: var(--glass-solid-subtle);
                max-height: 420px;
                overflow: auto;
                font-size: var(--text-sm);
                line-height: 1.55;
            }
            .markdown-preview :is(p, ul, ol, pre, blockquote) {
                margin: 0 0 var(--space-3);
            }
            .state {
                padding: var(--space-6);
                text-align: center;
                color: var(--text-tertiary);
            }
            .mono {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
            }
        `,
    ];

    constructor() {
        super();
        this.crawl_url_id = '';
        this.crawl_profile_id = '';
        this._activeTab = 'metadata';
        this.size = 'lg';
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('crawl_report_page.url_detail_title');
        if ((changed.has('crawl_url_id') || changed.has('crawl_profile_id')) && this.crawl_url_id && this.crawl_profile_id) {
            this._detailOp.run({
                crawl_url_id: this.crawl_url_id,
                crawl_profile_id: this.crawl_profile_id,
            });
        }
    }

    _formatDt(value: unknown) {
        if (!value) return '—';
        return formatPlatformDateTime(value, this.platformLocale);
    }

    _renderMetadata(detail: CrawlUrlDetail) {
        const url = detail.url;
        return html`
            <div class="meta-grid">
                <div class="meta-item url">
                    <div class="meta-label">${this.t('crawl_report_page.col_url')}</div>
                    <div class="meta-value mono">${url.url}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_domain')}</div>
                    <div class="meta-value">${url.domain}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_status')}</div>
                    <div class="meta-value">${crawlStatusLabel(this, url.crawl_status)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_transport')}</div>
                    <div class="meta-value">${crawlTransportLabel(this, url.fetch_transport)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.url_detail_document_id')}</div>
                    <div class="meta-value mono">${textOrDash(url.document_id)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_last_crawled')}</div>
                    <div class="meta-value">${this._formatDt(url.last_crawled_at)}</div>
                </div>
                <div class="meta-item">
                    <div class="meta-label">${this.t('crawl_report_page.col_error')}</div>
                    <div class="meta-value mono">${textOrDash(url.last_error)}</div>
                </div>
            </div>
        `;
    }

    _renderMarkdownTab(markdown: string | null | undefined, emptyKey: string) {
        if (!markdown || !markdown.trim()) {
            return html`<div class="state">${this.t(emptyKey)}</div>`;
        }
        const htmlContent = markdownToHtml(markdown);
        return html`<div class="markdown-preview">${unsafeHTML(htmlContent)}</div>`;
    }

    private renderEnrichment(detail: CrawlUrlDetail, fromIndex: boolean) {
        const indexed = detail.indexed_content;
        const snapshot = detail.url.enrichment_snapshot;
        const metadata = fromIndex ? indexed?.filter_metadata : indexed?.filter_metadata ?? snapshot?.filter_metadata;
        if (fromIndex && !metadata) return nothing;
        const indexSnapshot = indexed && metadata ? {
            page_title: snapshot?.page_title ?? indexed.document_name,
            page_summary: indexed.page_summary,
            filter_metadata: metadata,
        } : null;
        return html`
            <crawl-report-filter-metadata-panel
                .filterMetadata=${metadata}
                .enrichmentSnapshot=${fromIndex ? indexSnapshot : snapshot ?? indexSnapshot}
                .locale=${this.platformLocale}
            ></crawl-report-filter-metadata-panel>
        `;
    }

    _renderIndexedTab(detail: CrawlUrlDetail) {
        const indexed = detail.indexed_content;
        if (!detail.url.document_id) {
            return html`<div class="state">${this.t('crawl_report_page.url_detail_indexed_not_ready')}</div>`;
        }
        if (!indexed) {
            return html`<div class="state">${this.t('crawl_report_page.url_detail_indexed_unavailable')}</div>`;
        }
        return html`
            ${this.renderEnrichment(detail, true)}
            ${this._renderMarkdownTab(indexed.markdown, 'crawl_report_page.url_detail_indexed_unavailable')}
        `;
    }

    _detailForCurrentUrl(): CrawlUrlDetail | null {
        const detail = this._detailOp.state.lastResult;
        if (detail === null || detail.url.crawl_url_id !== this.crawl_url_id) return null;
        return detail;
    }

    override renderBody() {
        const { busy, error } = this._detailOp.state;
        const detail = this._detailForCurrentUrl();
        if (busy && !detail) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        if (error && error.includes('404')) {
            return html`<platform-empty-state icon="error" title=${this.t('crawl_report_page.url_detail_not_found')}></platform-empty-state>`;
        }
        if (!detail) {
            return html`<platform-empty-state icon="error" title=${this.t('crawl_report_page.url_detail_unavailable')}></platform-empty-state>`;
        }
        const items = Object.entries(DETAIL_TABS).map(([value, key]) => ({ value, label: this.t(key) }));
        return html`
            <platform-segmented-control .items=${items} .value=${this._activeTab} aria-label=${this.title}
                @change=${(event: CustomEvent<{ value: string }>) => { this._activeTab = event.detail.value; }}>
            </platform-segmented-control>
            ${this._activeTab === 'metadata' ? this._renderMetadata(detail) : nothing}
            ${this._activeTab === 'structural' ? html`
                <crawl-report-structural-panel
                    .signals=${detail.url.structural_signals}
                    .locale=${this.platformLocale}
                ></crawl-report-structural-panel>
            ` : nothing}
            ${this._activeTab === 'enrichment' ? this.renderEnrichment(detail, false) : nothing}
            ${this._activeTab === 'fetched' ? html`
                ${detail.extract_title ? html`
                    <div class="meta-item" style="margin-bottom: var(--space-3);">
                        <div class="meta-label">${this.t('crawl_report_page.url_detail_extract_title')}</div>
                        <div class="meta-value">${detail.extract_title}</div>
                    </div>
                ` : nothing}
                ${this._renderMarkdownTab(detail.extract_markdown, 'crawl_report_page.url_detail_fetched_empty')}
            ` : nothing}
            ${this._activeTab === 'indexed' ? this._renderIndexedTab(detail) : nothing}
        `;
    }

}

customElements.define('frontend-crawl-url-detail-modal', FrontendCrawlUrlDetailModal);
registerModalKind(FrontendCrawlUrlDetailModal.modalKind, 'frontend-crawl-url-detail-modal');
