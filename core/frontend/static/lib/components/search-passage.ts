import { css, html, nothing, type TemplateResult } from 'lit';
import { isPlainRecord } from '../events/payload.js';
import type { PlatformElement } from '../platform-element/index.js';
import { resolveFileIconKey } from '../utils/file-icons.js';
import { formatPlatformNumber } from '../utils/format-platform-number.js';
import './platform-icon.js';

export const searchPassageStyles = css`
    .result-card {
        container: passage / inline-size;
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--space-3);
        min-width: 0;
        padding: var(--space-4);
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-lg);
        background: var(--bg-primary);
        overflow-wrap: anywhere;
    }
    .result-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-2);
    }
    .result-title {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        min-width: 0;
        padding: 0;
        background: transparent;
        border: none;
        border-radius: var(--radius-sm);
        text-align: start;
        color: var(--text-primary);
        font: inherit;
        font-size: var(--text-base);
        font-weight: var(--font-semibold);
        overflow-wrap: anywhere;
    }
    .result-title platform-icon { flex: none; }
    button.result-title { cursor: pointer; transition: var(--motion-transition-colors); }
    button.result-title:hover { color: var(--accent); }
    button.result-title:focus-visible { outline: 2px solid var(--accent); outline-offset: var(--space-1); }
    .result-meta, .result-score {
        font-size: var(--text-sm);
        font-weight: var(--font-normal);
        color: var(--text-secondary);
    }
    .result-meta { display: block; margin-block-start: var(--space-1); }
    .result-score {
        flex: none;
        max-width: 45%;
        font-size: var(--text-xs);
        font-variant-numeric: tabular-nums;
    }
    .result-content {
        white-space: pre-wrap;
        font-size: var(--text-sm);
        line-height: 1.6;
        color: var(--text-primary);
    }
    .result-content mark {
        color: var(--text-primary);
        background: var(--accent-subtle);
        border-radius: var(--radius-sm);
        font-weight: var(--font-semibold);
    }
    @container passage (max-width: 28rem) {
        .result-header { flex-direction: column; align-items: flex-start; }
        .result-score { max-width: 100%; }
        .result-title { max-width: 100%; font-size: var(--text-sm); }
    }
    @media (pointer: coarse), (hover: none) {
        button.result-title { min-height: var(--control-min-tap-target); }
    }
`;

interface SearchPassage {
    title: string;
    context: string;
    content: string | TemplateResult;
    score?: unknown;
    onOpen: (() => void) | undefined;
}

export function renderSearchPassage(host: PlatformElement, passage: SearchPassage): TemplateResult {
    const { title, context, content, score, onOpen } = passage;
    const source = html`
        <platform-icon file-icon name=${resolveFileIconKey(title)} size="28" aria-hidden="true"></platform-icon>
        <span><bdi>${title}</bdi>${context ? html`<span class="result-meta">${context}</span>` : nothing}</span>
        ${onOpen ? html`<platform-icon name="chevron-right" size="16" aria-hidden="true"></platform-icon>` : nothing}
    `;
    return html`
        <article class="result-card">
            <div class="result-header">
                ${onOpen ? html`<button class="result-title" type="button" @click=${onOpen}
                    aria-label=${host.t('search_passage.open', { name: title }, 'platform')}>${source}</button>`
                    : html`<div class="result-title">${source}</div>`}
                ${typeof score === 'number' && Number.isFinite(score) ? html`
                    <span class="result-score">${host.t('search_passage.score', {
                        value: formatPlatformNumber(score, host.bus.getState().i18n.locale, {
                            minimumFractionDigits: 3, maximumFractionDigits: 3,
                        }),
                    }, 'platform')}</span>` : nothing}
            </div>
            <div class="result-content">${content}</div>
        </article>
    `;
}

/** A search provider's document_id may identify an external record. Only ref identifies a platform file. */
export function renderRagSearchHit(host: PlatformElement, hit: unknown): TemplateResult {
    if (!isPlainRecord(hit)) throw new Error('rag/search: search hit object required');
    if (typeof hit.document_name !== 'string' || !hit.document_name.trim()) {
        throw new Error('rag/search: hit.document_name required');
    }
    if (typeof hit.content !== 'string') throw new Error('rag/search: hit.content required');
    if (typeof hit.score !== 'number' || !Number.isFinite(hit.score)) {
        throw new Error('rag/search: hit.score number required');
    }
    const label = typeof hit.page_label === 'string' ? hit.page_label.trim() : '';
    const index = hit.page_index;
    const page = label.replace(/^page_(\d+)$/, '$1')
        || (typeof index === 'number' && Number.isInteger(index) && index >= 0 ? String(index + 1) : '');
    const headings = Array.isArray(hit.heading_trail)
        ? hit.heading_trail.filter(part => typeof part === 'string' && part.trim()).join(' › ') : '';
    const fileId = isPlainRecord(hit.ref) && typeof hit.ref.file_id === 'string' ? hit.ref.file_id.trim() : '';
    return renderSearchPassage(host, {
        title: hit.document_name,
        context: [page ? host.t('search_passage.page', { page }, 'platform') : '', headings].filter(Boolean).join(' · '),
        content: hit.content,
        score: hit.score,
        onOpen: fileId ? () => host.openLinkedObject({ kind: 'file', id: fileId, source: 'rag' }) : undefined,
    });
}
