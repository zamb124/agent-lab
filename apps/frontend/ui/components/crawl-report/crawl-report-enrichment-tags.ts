import { html, css, nothing, type PropertyDeclarations } from 'lit';
import '@platform/lib/components/fields/platform-field.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { CrawlStructuralSignals, CrawlUrlEnrichmentSnapshot } from '@platform/lib/events/wire/search.gen.js';
import { crawlContentTypeLabel } from './crawl-report-labels.js';

export class CrawlReportEnrichmentTags extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        enrichmentSnapshot: { attribute: false },
        structuralSignals: { attribute: false },
        compact: { type: Boolean, reflect: true },
    };
    declare enrichmentSnapshot?: CrawlUrlEnrichmentSnapshot | null;
    declare structuralSignals?: CrawlStructuralSignals | null;
    declare compact: boolean;

    static override styles = [
        PlatformElement.styles,
        css`
            :host { display: block; min-width: 0; }
            .row {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
                align-items: center;
            }
            .tag {
                max-width: 100%;
                box-sizing: border-box;
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-full);
                font-size: var(--text-xs);
                background: var(--selection-bg);
                color: var(--selection-text);
                overflow-wrap: anywhere;
            }
            .tag.muted { background: var(--glass-tint-subtle); color: var(--text-secondary); }
            :host([compact]) .tag { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
            .title { color: var(--text-secondary); font-size: var(--text-xs); margin-top: var(--space-1); }
        `,
    ];

    override render() {
        const snapshot = this.enrichmentSnapshot;
        const meta = snapshot?.filter_metadata;
        const type = meta?.content_type ?? this.structuralSignals?.content_type_hint;
        const topic = meta?.primary_topic;
        if (this.compact && !type && !topic) return html`—`;
        const path = meta?.category_path;
        const title = snapshot?.page_title ?? this.structuralSignals?.title;
        return html`
            <div class="row">
                ${type ? html`<span class=${meta ? 'tag' : 'tag muted'} title=${crawlContentTypeLabel(this, type)}>
                    ${crawlContentTypeLabel(this, type)}
                </span>` : nothing}
                ${topic ? html`<span class="tag muted" title=${topic}>${topic}</span>` : nothing}
                ${!this.compact && path?.length ? html`<span class="tag muted">${path.join(' / ')}</span>` : nothing}
                ${!this.compact && meta?.topic_tags?.length ? html`
                    <platform-field type="array" mode="view" pill-embed .value=${meta.topic_tags.slice(0, 3)}></platform-field>
                ` : nothing}
            </div>
            ${!this.compact && title ? html`<div class="title">${title}</div>` : nothing}
        `;
    }
}

customElements.define('crawl-report-enrichment-tags', CrawlReportEnrichmentTags);
