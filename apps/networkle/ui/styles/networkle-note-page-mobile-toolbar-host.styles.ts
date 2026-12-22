/**
 * Стили тулбара заметки, портированного в slot actions у page-header (тенит networkle-note-page).
 * DOM рендерится через lit render() из NetworkleNoteCardView, поэтому стили карточки на этот узел не действуют.
 */
import { attachmentAction, attachmentCount, attachmentMenu, attachmentMeta, attachmentName } from './attachments.styles.js';
import { css } from 'lit';

export const networkleNotePageMobileToolbarHostStyles = css`
    .networkle-note-page-header-actions-row {
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
        flex-shrink: 0;
        max-width: 100%;
        min-width: 0;
    }

    .networkle-note-page-card-toolbar-host {
        display: inline-flex;
        align-items: center;
        flex-shrink: 0;
        min-width: 0;
    }

    .networkle-note-page-card-toolbar-host .header-actions {
        display: inline-flex;
        gap: var(--space-2);
        flex-shrink: 0;
        align-items: center;
    }

    .networkle-note-page-card-toolbar-host .attachments-menu {
        position: relative;
    }

    .networkle-note-page-card-toolbar-host .attachments-badge { ${attachmentCount} }

    .networkle-note-page-card-toolbar-host .attachments-popover { ${attachmentMenu} }

    .networkle-note-page-card-toolbar-host .attachments-popover-row {
        display: grid;
        grid-template-columns: auto minmax(0, 1fr) auto;
        align-items: center;
        gap: var(--space-2);
        padding: 8px;
        border-radius: var(--radius-md);
        background: transparent;
    }

    .networkle-note-page-card-toolbar-host .attachments-popover-row:hover {
        background: var(--networkle-note-action-bg);
    }

    .networkle-note-page-card-toolbar-host .attachments-popover-info {
        min-width: 0;
    }

    .networkle-note-page-card-toolbar-host .attachments-popover-name { ${attachmentName} }

    .networkle-note-page-card-toolbar-host .attachments-popover-meta { ${attachmentMeta} }

    .networkle-note-page-card-toolbar-host .attachments-popover-actions {
        display: inline-flex;
        align-items: center;
        gap: 4px;
    }

    .networkle-note-page-card-toolbar-host .attachment-action-btn { ${attachmentAction} }

    .networkle-note-page-card-toolbar-host .attachment-action-btn:hover {
        background: var(--networkle-note-action-bg-hover);
        color: var(--text-primary);
    }

    .networkle-note-page-card-toolbar-host .attachments-popover-empty {
        padding: 10px 12px;
        color: var(--networkle-note-text-muted);
        font-size: 13px;
        line-height: 16px;
    }

    .networkle-note-page-card-toolbar-host .round-btn {
        width: 40px;
        height: 40px;
        flex: 0 0 40px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        background: var(--networkle-note-action-bg);
        border: none;
        border-radius: var(--radius-full);
        color: var(--text-primary);
        cursor: pointer;
        transition: background var(--motion-duration-micro);
    }

    .networkle-note-page-card-toolbar-host .round-btn:hover:not(:disabled) {
        background: var(--networkle-note-action-bg-hover);
    }

    .networkle-note-page-card-toolbar-host .round-btn.danger {
        background: var(--networkle-note-action-orange-bg);
        color: var(--networkle-note-action-orange-color);
    }

    .networkle-note-page-card-toolbar-host .round-btn.danger:hover:not(:disabled) {
        background: var(--networkle-note-action-orange-bg);
        filter: brightness(1.1);
    }

    .networkle-note-page-card-toolbar-host .round-btn:disabled {
        opacity: 0.4;
        cursor: not-allowed;
    }

    .networkle-note-page-card-toolbar-host .pill-btn {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 8px 14px;
        min-height: 40px;
        height: auto;
        box-sizing: border-box;
        background: var(--accent);
        color: var(--text-on-accent);
        border: none;
        border-radius: var(--radius-full);
        font-size: var(--text-sm);
        line-height: 1.2;
        font-weight: 500;
        cursor: pointer;
        transition: filter var(--motion-duration-micro), background var(--motion-duration-micro);
        white-space: nowrap;
        max-width: 46vw;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    .networkle-note-page-card-toolbar-host .pill-btn:hover:not(:disabled) {
        filter: brightness(1.05);
    }

    .networkle-note-page-card-toolbar-host .pill-btn:disabled {
        opacity: 0.5;
        cursor: not-allowed;
    }

    @media (max-width: 767px) {
        .networkle-note-page-card-toolbar-host .attachments-popover {
            position: fixed;
            left: var(--space-3);
            right: var(--space-3);
            top: auto;
            width: auto;
            max-height: min(360px, calc(100vh - 160px));
        }
    }
`;
