/** Decorative identity beside a visible catalog title. The badge may extend past the cover. */
import { css, html, nothing, type TemplateResult } from 'lit';
import { initialsFromName } from '../utils/hash-string.js';
import { platformFileImageVariantUrl } from '../utils/platform-files-url.js';

export const catalogCoverStyles = css`
    .catalog-cover {
        display: grid;
        place-items: center;
        position: relative;
        flex: none;
        width: 2.75rem;
        aspect-ratio: 1;
        border-radius: var(--radius-lg);
        color: var(--text-inverse);
        font-size: var(--text-sm);
        font-weight: var(--font-bold);
        line-height: 1;
    }
    .catalog-cover[data-density="compact"] { width: 2.5rem; }
    .catalog-cover[data-density="dense"] { width: 2.25rem; font-size: var(--text-xs); }
    .catalog-cover > img {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        border-radius: inherit;
        object-fit: cover;
    }
`;

export function renderCatalogCover(options: {
    name: string;
    background: string;
    imageUrl: string | null | undefined;
    density?: 'default' | 'compact' | 'dense';
    badge?: TemplateResult | undefined;
}): TemplateResult {
    const { name, background, imageUrl, density = 'default', badge = nothing } = options;
    return html`
        <span class="catalog-cover" data-density=${density} style=${`background:${background}`}>
            ${imageUrl
                ? html`<img src=${platformFileImageVariantUrl(imageUrl, 'md!sq')} alt="" loading="lazy" />`
                : html`<span aria-hidden="true">${initialsFromName(name.replace(/[_-]+/g, ' '))}</span>`}
            ${badge}
        </span>
    `;
}
