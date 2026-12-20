import { css, html, nothing } from 'lit';
import './platform-icon.js';

export type CodeValidationState = 'idle' | 'pending' | 'valid' | 'invalid';

export const codeValidationStyles = css`
    .code-validation-status {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        min-width: 28px;
        max-width: 220px;
        height: 28px;
        padding: 0 9px;
        box-sizing: border-box;
        border-radius: var(--radius-full);
        border: 1px solid var(--border-subtle);
        background: var(--bg-elevated);
        color: var(--text-tertiary);
        font-size: var(--text-xs);
        line-height: 1;
        white-space: nowrap;
    }
    .code-validation-status[data-state='pending'] {
        color: var(--text-secondary);
    }
    .code-validation-status[data-state='valid'] {
        color: var(--success);
        background: var(--success-bg);
        border-color: var(--success-border);
    }
    .code-validation-status[data-state='invalid'] {
        color: var(--error);
        background: var(--error-bg);
        border-color: var(--error-border);
        white-space: normal;
        height: auto;
        min-height: 28px;
        padding-block: var(--space-1);
        overflow-wrap: anywhere;
    }
    .code-validation-status:not([data-state='invalid']) .code-validation-text {
        overflow: hidden;
        text-overflow: ellipsis;
    }
`;

export function renderCodeValidation(status: CodeValidationState, label: string) {
    if (status === 'idle') return nothing;
    const icon = status === 'invalid' ? 'alert-triangle' : status === 'valid' ? 'check' : 'history';
    return html`
        <span class="code-validation-status" role="status" data-state=${status} title=${label}>
            <platform-icon name=${icon} size="14"></platform-icon>
            <span class="code-validation-text">${label}</span>
        </span>
    `;
}
