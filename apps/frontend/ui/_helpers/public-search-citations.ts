import { escapeHtml } from '@platform/lib/utils/escape-html.js';

const _CITATION_SKIP_OPEN = /^<(a|code|pre)\b/i;
const _CITATION_SKIP_CLOSE = /^<\/(a|code|pre)\s*>/i;
const _CITATION_TOKEN = /\[(\d{1,2})\]([.,!?;:…]*)/g;

interface CitationRef {
    url: string;
    label: string;
}

/** Цитаты [N] в результате markdownToHtml. Разметку, ссылки и блоки кода сохраняем. */
export function applyInlineCitations(html: string, resolve: (index: number) => CitationRef | null): string {
    if (typeof html !== 'string' || html === '') {
        return '';
    }
    if (typeof resolve !== 'function') {
        throw new Error('applyInlineCitations: resolve must be a function');
    }
    let skipDepth = 0;
    return html.split(/(<[^>]+>)/g).map((segment) => {
        if (segment.startsWith('<')) {
            if (_CITATION_SKIP_CLOSE.test(segment)) skipDepth = Math.max(0, skipDepth - 1);
            else if (_CITATION_SKIP_OPEN.test(segment) && !segment.endsWith('/>')) skipDepth += 1;
            return segment;
        }
        if (skipDepth || !segment.includes('[')) return segment;
        return segment.replace(_CITATION_TOKEN, (match, digits, punctuation) => {
            const index = Number(digits);
            const ref = resolve(index);
            if (ref === null) {
                return match;
            }
            const url = escapeHtml(ref.url);
            const label = escapeHtml(ref.label);
            const link = `<a class="answer-citation" href="${url}" target="_blank" rel="noopener noreferrer" data-citation="${index}" aria-label="${index}. ${label}">${index}</a>`;
            return punctuation ? `<span class="citation-ending">${link}${punctuation}</span>` : link;
        });
    }).join('');
}
