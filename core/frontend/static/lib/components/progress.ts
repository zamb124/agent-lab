import { css, html, nothing } from 'lit';
import type { TemplateResult } from 'lit';
import { styleMap } from 'lit/directives/style-map.js';

export const progressStyles = css`
    .progress-track {
        display: block;
        block-size: 6px;
        border-radius: var(--radius-full);
        background: color-mix(in srgb, var(--text-primary) 12%, transparent);
        overflow: hidden;
    }
    .progress-track > span {
        display: block;
        height: 100%;
        background: var(--accent);
        transform-origin: left;
        transition: transform var(--motion-duration-micro) var(--motion-ease-standard);
    }
    .progress-track:dir(rtl) > span { transform-origin: right; }
    .progress-track[data-tone="success"] > span { background: var(--success); }
    .progress-track[data-tone="error"] > span { background: var(--error); }
    .progress-track:not([aria-valuenow]) > span {
        width: 36%;
        margin-inline: auto;
        border-radius: inherit;
        transition: none;
    }
    @media (prefers-reduced-motion: no-preference) {
        .progress-track:not([aria-valuenow]) > span {
            animation: progress-sweep 1.2s ease-in-out infinite alternate;
        }
    }
    @keyframes progress-sweep {
        from { transform: translateX(-88%); }
        to { transform: translateX(88%); }
    }
    @media (prefers-reduced-motion: reduce) {
        .progress-track > span { transition: none; }
    }
`;

type Tone = 'success' | 'error';

/** A quota is a measurement, independent of any operation in progress. */
export function renderMeter(label: string, percent: number, tone?: Tone): TemplateResult {
    return renderTrack('meter', label, percent, tone);
}

/** null means that the operation has no known total. */
export function renderProgress(
    label: string, percent: number | null, tone?: Tone,
): TemplateResult {
    return renderTrack('progressbar', label, percent, tone);
}

function renderTrack(
    role: 'meter' | 'progressbar', label: string, percent: number | null, tone?: Tone,
): TemplateResult {
    if (percent !== null && !Number.isFinite(percent)) {
        throw new Error('renderProgress: expected a finite percentage or null');
    }
    const value = percent === null ? null : Math.max(0, Math.min(100, percent));
    return html`
        <span class="progress-track" role=${role} aria-label=${label} aria-valuemin="0" aria-valuemax="100"
            aria-valuenow=${value ?? nothing} data-tone=${tone ?? nothing}>
            <span style=${styleMap({ transform: value === null ? null : `scaleX(${value / 100})` })}></span>
        </span>
    `;
}
