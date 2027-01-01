import { css, html, nothing } from 'lit';
import type { TemplateResult } from 'lit';
import { styleMap } from 'lit/directives/style-map.js';

export const compactProgressTrack = css`
    block-size: 3px;
    background: color-mix(in srgb, currentColor 15%, transparent);
`;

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
        border-radius: inherit;
        background: var(--progress-fill, var(--accent));
        transform: translateX(var(--progress-offset, 0%));
        transition: transform var(--motion-duration-micro) var(--motion-ease-standard);
    }
    .progress-track:dir(rtl) > span { transform: translateX(calc(-1 * var(--progress-offset, 0%))); }
    .progress-track[data-tone="success"] > span { background: var(--success); }
    .progress-track[data-tone="error"] > span { background: var(--error); }
    .progress-track:not([aria-valuenow]) > span {
        width: 36%;
        margin-inline: auto;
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

/** A number is a percentage. A range keeps the original units for assistive technology. */
type Measurement = number | { value: number; max: number };

/** A null label is reserved for decorative meters beside an equivalent text value. */
export function renderMeter(label: string | null, measurement: Measurement, tone?: Tone): TemplateResult {
    return renderTrack('meter', label, measurement, tone);
}

/** null means that the operation has no known total. */
export function renderProgress(
    label: string, measurement: Measurement | null, tone?: Tone,
): TemplateResult {
    return renderTrack('progressbar', label, measurement, tone);
}

function renderTrack(
    role: 'meter' | 'progressbar', label: string | null, measurement: Measurement | null, tone?: Tone,
): TemplateResult {
    const { value: raw, max } = measurement !== null && typeof measurement === 'object'
        ? measurement : { value: measurement, max: 100 };
    if (!Number.isFinite(max) || max <= 0 || (raw !== null && !Number.isFinite(raw))) {
        throw new Error('renderProgress: expected a finite value and a positive maximum');
    }
    const value = raw === null ? null : Math.max(0, Math.min(max, raw));
    return html`
        <span class="progress-track" role=${role} aria-label=${label ?? nothing}
            aria-hidden=${label === null ? 'true' : nothing} aria-valuemin="0" aria-valuemax=${max}
            aria-valuenow=${value ?? nothing} data-tone=${tone ?? nothing}>
            <span style=${styleMap({ '--progress-offset': value === null ? null : `${100 * (value / max - 1)}%` })}></span>
        </span>
    `;
}
