import { css } from 'lit';

export const processIcon = css`
    display: flex;
    align-items: center;
    justify-content: center;
    width: 52px;
    height: 52px;
    border-radius: var(--radius-xl);
    background: var(--accent);
    color: var(--text-on-accent);
    flex-shrink: 0;
`;

const scannerAction = css`
    display: flex;
    align-items: center;
    justify-content: center;
    width: var(--tsd-touch-min);
    min-height: var(--tsd-touch-min);
    border: none;
    border-radius: var(--radius-xl);
    background: var(--accent);
    color: var(--text-on-accent);
    cursor: pointer;
`;

export const scannerHeading = css`
    font-size: var(--text-sm);
    font-weight: var(--font-semibold);
    color: var(--text-secondary);
    text-transform: uppercase;
    letter-spacing: var(--tracking-wide);
`;

const scannerInput = css`
    flex: 1;
    min-width: 0;
    min-height: var(--tsd-touch-min);
    padding: 0 var(--space-4);
    font-size: var(--tsd-text-body);
    border: 1px solid var(--control-border);
    border-radius: var(--control-radius);
    background: var(--bg-surface);
    color: var(--text-primary);
`;

export const manualScanStyles = css`
    .manual { display: flex; gap: var(--space-3); }
    .manual-input { ${scannerInput} }
    .manual-btn { ${scannerAction} }
    .manual-btn:disabled { opacity: var(--opacity-disabled); }
    .manual-input:focus-visible, .manual-btn:focus-visible {
        outline: 2px solid var(--accent);
        outline-offset: 2px;
    }
`;
