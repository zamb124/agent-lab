import { labelBadge } from '@platform/lib/styles/shared/badge.styles.js';
import { denseControl } from '@platform/lib/styles/shared/control.styles.js';
import { css, html, type TemplateResult } from 'lit';
import '@platform/lib/components/platform-icon.js';
import { accessRow, grantIcon } from '../styles/networkle-shared.styles.js';

export const accessGrantStyles = css`
    .grants-list {
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--space-2);
        container-type: inline-size;
    }
    .grant-item {
        ${accessRow}
        min-width: 0;
    }
    .grant-icon { ${grantIcon} flex: none; }
    .grant-target {
        flex: 1;
        min-width: 0;
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        color: var(--text-primary);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .grant-role {
        ${labelBadge}
        background: var(--selection-bg);
        color: var(--selection-text);
        font-weight: var(--font-semibold);
    }
    .revoke-btn {
        ${denseControl}
        background: transparent;
        border: 1px solid transparent;
        color: var(--text-secondary);
        padding: var(--space-1) var(--space-2);
        font-size: var(--text-xs);
        cursor: pointer;
    }
    .revoke-btn:hover:not(:disabled) {
        background: var(--error-bg);
        border-color: var(--error-border);
        color: var(--error);
    }
    .revoke-btn:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }
    @container (width < 420px) {
        .grant-item { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: var(--space-2); }
        .grant-target { grid-column: 2 / -1; }
        .grant-role { grid-column: 1 / 3; justify-self: start; }
    }
`;

export function renderAccessGrantRow(row: {
    icon: string;
    target: string;
    role: string;
    revokeLabel: string;
    busy: boolean;
    onRevoke: () => void;
}): TemplateResult {
    return html`
        <div class="grant-item">
            <div class="grant-icon"><platform-icon name=${row.icon} size="16"></platform-icon></div>
            <div class="grant-target" title=${row.target}>${row.target}</div>
            <span class="grant-role">${row.role}</span>
            <button type="button" class="revoke-btn" ?disabled=${row.busy}
                aria-label=${row.revokeLabel + ' · ' + row.target} @click=${row.onRevoke}
            >${row.revokeLabel}</button>
        </div>
    `;
}
