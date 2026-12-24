/** Rendered in both the note card and its mobile page toolbar. */
import { css } from 'lit';
import { attachmentAction, attachmentCount, attachmentMenu, attachmentMeta, attachmentName, attachmentRow } from './attachments.styles.js';

export const noteActionStyles = css`
    .attachments-menu {
        position: relative;
    }
    .attachments-badge { ${attachmentCount} }
    .attachments-popover { ${attachmentMenu} }
    .attachments-popover-row { ${attachmentRow} }
    .attachments-popover-row:hover {
        background: var(--networkle-note-action-bg);
    }
    .attachments-popover-row:focus-visible {
        outline: var(--focus-outline);
    }
    .attachments-popover-info {
        min-width: 0;
    }
    .attachments-popover-name { ${attachmentName} }
    .attachments-popover-meta { ${attachmentMeta} }
    .attachments-popover-actions {
        display: inline-flex;
        align-items: center;
        gap: 4px;
    }
    .attachment-action-btn { ${attachmentAction} }
    .attachment-action-btn:hover {
        background: var(--networkle-note-action-bg-hover);
        color: var(--text-primary);
    }
    .attachments-popover-empty {
        padding: 10px 12px;
        color: var(--networkle-note-text-muted);
        font-size: 13px;
        line-height: 16px;
    }
    /* Действия заметки */
    .round-btn {
        width: 48px;
        height: 48px;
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
    .round-btn:hover:not(:disabled) {
        background: var(--networkle-note-action-bg-hover);
    }
    .round-btn.danger {
        background: var(--networkle-note-action-orange-bg);
        color: var(--networkle-note-action-orange-color);
    }
    .round-btn.danger:hover:not(:disabled) {
        background: var(--networkle-note-action-orange-bg);
        filter: brightness(1.1);
    }
    .round-btn:disabled {
        opacity: var(--opacity-disabled);
        cursor: not-allowed;
    }

    /* Основная pill-кнопка (Редактировать / Сохранить) */
    .pill-btn {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: var(--space-2) var(--space-6);
        white-space: nowrap;
        height: 48px;
        background: var(--accent);
        color: var(--text-on-accent);
        border: none;
        border-radius: var(--radius-full);
        font-size: 16px;
        line-height: 20px;
        font-weight: 400;
        cursor: pointer;
        transition: filter var(--motion-duration-micro), background var(--motion-duration-micro);
    }
    .pill-btn:hover:not(:disabled) { filter: brightness(1.05); }
    .pill-btn:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }

    @media (max-width: 767px) {
        .attachments-popover {
            position: fixed;
            left: var(--space-3);
            right: var(--space-3);
            top: auto;
            width: auto;
            max-height: min(360px, calc(100vh - 160px));
        }
    }
`;
