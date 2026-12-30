import { css } from 'lit';

export const agreementStyles = css`
    .agreement { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3);
        text-align: start; font-size: var(--text-sm); line-height: 1.5; overflow-wrap: anywhere; }
    .agreement summary { font-weight: 600; cursor: pointer; }
    .agreement a:not(.btn), .agreement summary { color: var(--accent); }
    .agreement span { color: var(--text-secondary); }
    .agreement-text, .agreement code { display: block; padding: var(--space-3); margin-top: var(--space-2);
        white-space: pre-wrap; border-radius: var(--radius-md); background: var(--glass-solid-medium);
        user-select: text; max-height: min(32vh, 20rem); overflow: auto; }
`;
