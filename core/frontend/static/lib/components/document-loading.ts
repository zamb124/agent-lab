import { css, html } from 'lit';

/** Одна заглушка на время загрузки конфигурации документа и запуска редактора. */
export const documentLoading = html`
    <div class="loading-shell" role="status" aria-live="polite">
        <div class="skeleton-line"></div>
        <div class="skeleton-line"></div>
        <div class="skeleton-line"></div>
        <div class="skeleton-page"></div>
    </div>
`;

export const documentLoadingStyles = css`
    .loading-shell {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
        padding: var(--space-10) var(--space-8);
        border-radius: var(--documents-stage-host-radius);
        background: var(--documents-stage-host-bg);
        box-shadow: var(--documents-stage-host-shadow);
    }
    .skeleton-line, .skeleton-page {
        background: var(--shimmer-gradient) var(--glass-tint-medium);
        background-size: 200% 100%;
    }
    .skeleton-line {
        height: var(--space-3);
        border-radius: var(--radius-full);
        width: 60%;
    }
    .skeleton-line:nth-child(2) { width: 80%; }
    .skeleton-line:nth-child(3) { width: 40%; }
    .skeleton-page {
        flex: 1;
        margin-top: var(--space-4);
        border-radius: var(--radius-sm);
        background-color: var(--island-bg);
        box-shadow: var(--glass-shadow-medium);
    }
    @media (prefers-reduced-motion: no-preference) {
        .skeleton-line, .skeleton-page { animation: document-shimmer 1.2s ease-in-out infinite; }
    }
    @keyframes document-shimmer {
        from { background-position: 100% 0; }
        to { background-position: -100% 0; }
    }
`;
