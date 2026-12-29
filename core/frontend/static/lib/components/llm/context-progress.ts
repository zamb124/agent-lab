import { css, html, nothing } from 'lit';
import { progressStyles, renderProgress } from '../progress.js';
import { contextMark } from './context-mark.js';

/** One stable live region. Only the progressbar exposes changing values to assistive technology. */
export function renderContextProgress(label: string, percent?: number) {
    return html`<div class="context-progress" data-kind="context" data-status="running">
        ${contextMark}
        <div class="summary-copy">
            <div class="summary-label"><span role="status">${label}</span>
                ${percent ? html`<span aria-hidden="true">${percent}%</span>` : nothing}
            </div>
            ${renderProgress(label, percent ?? null)}
        </div>
    </div>`;
}

export const contextProgressStyles = css`
    ${progressStyles}
    .context-progress {
        --context-paper: var(--bg-primary);
        display: flex; align-items: center; gap: var(--space-3);
        width: 22rem; max-width: 100%; box-sizing: border-box;
        padding: var(--space-2) var(--space-4) var(--space-2) var(--space-3);
        color: var(--accent); border-radius: var(--radius-xl);
        border: 1px solid color-mix(in srgb, currentColor 22%, transparent);
        background: linear-gradient(110deg, color-mix(in srgb, currentColor 12%, transparent),
            color-mix(in srgb, currentColor 4%, transparent));
    }
    .context-progress .context-mark { width: 54px; flex: none; }
    .summary-copy { flex: 1; min-width: 0; }
    .summary-label {
        display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2);
        font-weight: var(--font-semibold); margin-bottom: var(--space-2);
    }
    .summary-label [role=status] { color: var(--text-primary); }
    .summary-label [aria-hidden] { font-variant-numeric: tabular-nums; font-size: var(--text-xs); }
    .context-progress .progress-track { block-size: 3px; background: color-mix(in srgb, currentColor 15%, transparent); }
    .context-progress .progress-track > span { border-radius: inherit; background: currentColor; }
    @media (prefers-reduced-motion: no-preference) {
        .context-progress { --cycle: calc(var(--motion-duration-loading) * 2); }
        .context-progress .snippet, .context-progress .note, .context-progress .glint {
            transform-box: fill-box; transform-origin: center;
            animation: collect-line var(--cycle) ease-in-out infinite;
        }
        .context-progress .snippet:nth-child(1) { --shift: 8px; }
        .context-progress .snippet:nth-child(2) { animation-delay: calc(var(--cycle) * .07); }
        .context-progress .snippet:nth-child(3) { --shift: -8px; animation-delay: calc(var(--cycle) * .14); }
        .context-progress .note { animation-name: collect-note; }
        .context-progress .glint { animation-name: collect-glint; }
    }
    @keyframes collect-line {
        0%, 15%, 100% { opacity: .8; transform: none; }
        43%, 65% { opacity: 0; transform: translate(22px, var(--shift, 0px)) scaleX(.24); }
        66% { opacity: 0; transform: translateX(-3px) scaleX(.4); }
    }
    @keyframes collect-note {
        0%, 34%, 76%, 100% { transform: none; }
        47% { transform: scale(.93); }
        58% { transform: translateY(-1px) scale(1.035); }
    }
    @keyframes collect-glint {
        0%, 32%, 100% { opacity: .66; transform: scale(.75); }
        45% { opacity: .25; transform: scale(.4) rotate(-35deg); }
        61% { opacity: 1; transform: scale(1.09) rotate(5deg); }
    }
`;
