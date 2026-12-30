/**
 * Worktracker task detail — content, activity, composer (class-scoped only).
 */
import { css } from 'lit';

export const worktrackerDetailContentStyles = css`
    .wt-detail-main {
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
    }
    .wt-detail-main.layout-page {
        gap: var(--space-2);
    }
    .wt-detail-main.layout-panel { gap: var(--space-4); }
    .layout-panel .wt-title-block { padding-bottom: 0; }
    .wt-title-block {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: var(--space-2);
        min-width: 0;
        width: 100%;
        padding-bottom: var(--space-1);
    }
    .wt-id-chip {
        font-size: var(--text-xs);
        font-family: var(--font-mono);
        color: var(--text-tertiary);
        padding: var(--space-1) var(--space-2);
        border-radius: var(--radius-md);
        background: var(--glass-tint-subtle);
        border: var(--worktracker-divider);
        cursor: pointer;
        line-height: 1.2;
    }
    .wt-id-chip:hover {
        color: var(--text-secondary);
        background: var(--glass-tint-medium);
    }
    .wt-resolution {
        padding: var(--space-3);
        border-radius: var(--radius-md);
        background: var(--glass-tint-subtle);
        border: var(--worktracker-divider);
    }
    .wt-resolution-label,
    .section-label {
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
        color: var(--text-secondary);
        margin-bottom: var(--space-2);
    }
    .wt-resolution-text {
        font-size: var(--text-sm);
        color: var(--text-primary);
        white-space: pre-wrap;
        line-height: 1.5;
    }
    .wt-activity {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
        padding-top: var(--space-4);
        border-top: var(--worktracker-divider);
    }
    .wt-activity-title {
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
        color: var(--text-secondary);
        margin: 0;
    }
    .wt-activity-subtitle {
        margin: 0;
        font-size: var(--text-xs);
        color: var(--text-tertiary);
        line-height: 1.4;
    }
    .wt-activity-empty {
        font-size: var(--text-sm);
        color: var(--text-tertiary);
    }
    .wt-comment-list {
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
    }
    .wt-comment-row {
        display: flex;
        gap: var(--space-2);
        align-items: flex-start;
        min-width: 0;
    }
    .wt-comment-body {
        flex: 1;
        min-width: 0;
    }
    .wt-comment-meta {
        font-size: var(--text-xs);
        color: var(--text-tertiary);
        margin-bottom: var(--space-1);
    }
    .wt-comment-text {
        font-size: var(--text-sm);
        color: var(--text-primary);
        white-space: pre-wrap;
        line-height: 1.5;
    }
    .wt-composer::selection {
        background: var(--selection-bg);
        color: var(--selection-text);
    }
    .wt-composer-send {
        align-self: flex-end;
    }
    .wt-composer-hint {
        font-size: var(--text-xs);
        color: var(--text-tertiary);
    }

`;
