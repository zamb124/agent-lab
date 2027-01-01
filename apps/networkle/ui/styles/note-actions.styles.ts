/** Rendered in both the note card and its mobile page toolbar. */
import { css } from 'lit';

export const noteActionStyles = css`
    /* Действия заметки */
    .round-btn {
        width: var(--control-min-tap-target);
        height: var(--control-min-tap-target);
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
        height: var(--control-min-tap-target);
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
`;
