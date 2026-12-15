/**
 * Shared explorer layout styles for Documents file manager.
 */
import { css } from 'lit';

export const documentsExplorerStyles = css`
    :host {
        display: flex;
        flex-direction: column;
        min-height: 0;
        flex: 1;
        width: 100%;
        height: 100%;
        position: relative;
    }
    .page-body {
        display: flex;
        flex: 1;
        min-height: 0;
        overflow: hidden;
    }
    .main-pane {
        flex: 1;
        min-width: 0;
        min-height: 0;
        display: flex;
        flex-direction: column;
        overflow: hidden;
    }
    .main-toolbar {
        flex-shrink: 0;
        padding: var(--island-page-inset) var(--island-page-inset) var(--space-3);
        background: var(--documents-explorer-toolbar-bg);
        border-bottom: 1px solid var(--documents-explorer-divider);
    }
    .main-content {
        container: explorer / inline-size;
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
        padding: var(--island-page-inset);
        overflow: hidden;
    }
    .content-row {
        display: flex;
        flex: 1;
        min-height: 0;
        gap: 0;
        overflow: hidden;
    }
    .files-area {
        flex: 1;
        min-width: 0;
        min-height: 0;
        overflow: auto;
    }
    .files-area:not(.dropzone-empty) {
        display: flex;
        flex-direction: column;
    }
    .files-area platform-file-table {
        flex: 1;
        min-height: 0;
        min-width: 0;
    }
    @container explorer (max-width: 44rem) {
        .content-row {
            flex-direction: column;
            overflow-y: auto;
            gap: var(--space-3);
        }
        .files-area {
            min-height: 16rem;
        }
        office-file-details-panel {
            width: 100%;
            min-width: 0;
            height: auto;
            flex: 0 0 clamp(12rem, 38%, 20rem);
            border-left: none;
            border-top: 1px solid var(--glass-border-subtle);
        }
    }
    .files-area.dropzone-empty {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        justify-content: stretch;
    }
    .dropzone-panel {
        flex: 1;
        min-height: 12rem;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: var(--space-3);
        padding: var(--space-8);
        text-align: center;
        border: 2px dashed var(--documents-empty-border);
        border-radius: var(--radius-xl);
        background: var(--documents-empty-bg);
        color: var(--text-secondary);
    }
    .dropzone-panel.drag-over {
        border-color: var(--accent);
        background: var(--documents-selected-bg);
    }
    .dropzone-icon {
        color: var(--text-tertiary);
        opacity: 0.5;
    }
    .dropzone-title {
        font-size: var(--text-lg);
        font-weight: 600;
        color: var(--text-primary);
    }
    .dropzone-hint {
        font-size: var(--text-sm);
        color: var(--text-tertiary);
        max-width: 28rem;
    }
    .dropzone-actions {
        display: flex;
        flex-wrap: wrap;
        gap: var(--space-2);
        justify-content: center;
        margin-top: var(--space-2);
    }
    .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(var(--documents-explorer-grid-min), 1fr));
        gap: var(--space-3);
    }
    .loading {
        padding: var(--space-6);
        color: var(--text-tertiary);
        text-align: center;
    }
    .drop-overlay {
        position: absolute;
        inset: 0;
        z-index: 20;
        display: flex;
        align-items: center;
        justify-content: center;
        background: var(--platform-bottom-sheet-scrim);
        border: 2px dashed var(--accent);
        pointer-events: none;
    }
    :host-context([data-theme="light"]) .drop-overlay {
        background: var(--glass-tint-strong);
    }
    .drop-overlay-inner {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: var(--space-2);
        color: var(--text-primary);
        font-weight: 600;
    }
    .upload-jobs {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
        margin-bottom: var(--space-3);
        flex-shrink: 0;
    }
    .upload-job {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        padding: var(--space-2) var(--space-3);
        border-radius: var(--radius-md);
        background: var(--glass-solid-medium);
        font-size: var(--text-sm);
    }
    .upload-job.failed { color: var(--error); }
    .upload-job.done { color: var(--success); }
    .bulk-bar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-3);
        padding: var(--space-2) var(--space-3);
        margin-bottom: var(--space-3);
        border-radius: var(--radius-lg);
        background: var(--documents-selected-bg);
        border: 1px solid var(--documents-selected-stroke);
        font-size: var(--text-sm);
        flex-shrink: 0;
    }
    .bulk-actions {
        display: flex;
        flex-wrap: wrap;
        gap: var(--space-2);
        margin-left: auto;
    }
    .mobile-catalog-btn {
        display: none;
    }
    @media (max-width: 767px) {
        .mobile-catalog-btn {
            display: inline-flex;
            min-height: var(--control-height);
            padding-inline: var(--space-3);
        }
    }
`;
