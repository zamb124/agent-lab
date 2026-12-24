/**
 * Стили тулбара заметки, портированного в slot actions у page-header (тенит networkle-note-page).
 * DOM рендерится через lit render() из NetworkleNoteCardView, поэтому стили карточки на этот узел не действуют.
 */
import { noteActionStyles } from './note-actions.styles.js';
import { css } from 'lit';

export const networkleNotePageMobileToolbarHostStyles = css`
    ${noteActionStyles}
    .networkle-note-page-card-toolbar-host {
        display: inline-flex;
        align-items: center;
        flex-shrink: 0;
        min-width: 0;
    }

    .networkle-note-page-card-toolbar-host .header-actions {
        display: inline-flex;
        gap: var(--space-1);
        flex-shrink: 0;
        align-items: center;
    }

    .networkle-note-page-card-toolbar-host .pill-btn {
        width: 48px;
        justify-content: center;
        padding: 0;
    }
    .networkle-note-page-card-toolbar-host .pill-btn span {
        display: none;
    }
`;
