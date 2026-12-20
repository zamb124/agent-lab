import { css } from 'lit';

/** Mail and calendar supply their own toolbars. Keep the same frame through exit. */
export const workspaceModalStyles = css`
    :host .modal-overlay { padding: 0; }

    :host .modal.full,
    :host .modal.fullscreen {
        --modal-content-inset: 0;
        --modal-content-radius: 0;
        --panel-shift-y: -50%;
        top: 50%;
        width: 100%;
        max-width: 100%;
        height: 100dvh;
        max-height: 100dvh;
        border-radius: 0;
        padding-bottom: 0;
        transform-origin: center;
    }

    :host .modal .modal-content {
        padding: 0;
        margin: 0;
        border-radius: 0;
        overflow: hidden;
        display: flex;
        flex-direction: column;
        min-height: 0;
        height: 100%;
    }

    :host .modal .modal-header,
    :host .modal .modal-actions {
        display: none;
    }
`;
