import { css, html, nothing } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { thumbnailFrame, thumbnailImage } from '../styles/shared/thumbnail.styles.js';
import { renderFileInput } from './file-input.js';
import './platform-icon.js';
import './platform-spinner.js';

export const photoPickerStyles = css`
    .photo-picker {
        ${thumbnailFrame}
        position: relative;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: var(--space-1);
        width: 100%;
        height: 120px;
        padding: var(--space-2);
        border: 1px dashed var(--glass-border-subtle);
        background: color-mix(in srgb, var(--text-primary) 4%, transparent);
        color: var(--text-tertiary);
        font: inherit;
        font-size: var(--text-xs);
        cursor: pointer;
    }
    .photo-picker[data-layout="banner"] { height: 100px; }
    .photo-picker[data-layout="compact"] {
        width: var(--dense-action-size);
        height: var(--dense-action-size);
        padding: 0;
    }
    .photo-picker:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
    .photo-picker:disabled { cursor: not-allowed; opacity: var(--opacity-disabled); }
    .photo-picker[aria-busy="true"] { cursor: wait; color: var(--accent); border-style: solid; }
    .photo-picker img { ${thumbnailImage} position: absolute; inset: 0; }
    @media (max-width: 560px) {
        .photo-picker[data-layout="product"] { height: 160px; }
        .photo-picker[data-layout="banner"] { height: 120px; }
    }
`;

interface PhotoPickerOptions {
    layout: 'product' | 'banner' | 'compact';
    id: string;
    label: string;
    preview: string;
    busy: boolean;
    disabled?: boolean;
    onChange: (event: Event) => void;
}

export function renderPhotoPicker({ layout, id, label, preview, busy, disabled = false, onChange }: PhotoPickerOptions) {
    const inputRef = createRef<HTMLInputElement>();
    const compact = layout === 'compact';
    return html`
        <button type="button" class="photo-picker" data-layout=${layout} aria-label=${label} title=${label}
                ?disabled=${busy || disabled} aria-busy=${String(busy)} @click=${() => inputRef.value?.click()}>
            ${busy ? html`<platform-spinner size="18"></platform-spinner>` : preview
                ? html`<img src=${preview} alt="">`
                : html`<platform-icon name="image" size=${compact ? 16 : 24}></platform-icon>
                       ${compact ? nothing : html`<span>${label}</span>`}`}
        </button>
        ${renderFileInput({ id, inputRef, accept: 'image/*', disabled: busy || disabled, onChange })}
    `;
}
