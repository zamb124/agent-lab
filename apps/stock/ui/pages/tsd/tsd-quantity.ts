import { css, html, type TemplateResult } from 'lit';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { stepNumber } from '@platform/lib/utils/step-number.js';

export const tsdQuantityStyles = css`
    .qty-step {
        display: grid;
        grid-template-columns: var(--tsd-touch-min) minmax(0, 1fr) var(--tsd-touch-min);
        align-items: center;
        gap: var(--space-2);
    }
    .qty-step .qty-btn {
        min-height: var(--tsd-touch-min);
        border-radius: var(--radius-full);
        padding: 0;
        font-size: var(--tsd-text-title);
    }
    .qty-display {
        text-align: center;
        font-size: var(--tsd-text-hero);
        font-weight: var(--font-bold);
        color: var(--text-primary);
        font-variant-numeric: tabular-nums;
        overflow-wrap: anywhere;
        line-height: var(--leading-tight);
    }
    .qty-display .empty { color: var(--text-tertiary); font-weight: var(--font-medium); }
`;

interface QuantityOptions {
    value: string;
    label: string;
    disabled: boolean;
    min: number;
    max?: number;
    maxLength?: number;
    onChange: (value: string) => void;
}

/** Шаг единицы сохраняет дробную часть. Минимум и максимум принадлежат операции. */
export function renderTsdQuantity(host: PlatformElement, opts: QuantityOptions): TemplateResult {
    const button = (direction: -1 | 1) => {
        const current = Number(opts.value);
        const value = Math.min(opts.max ?? Infinity, Math.max(opts.min, stepNumber(current, 1, direction)));
        const disabled = opts.disabled || !Number.isFinite(value) || value === current
            || String(value).length > (opts.maxLength ?? Infinity);
        const label = direction === 1 ? 'platform_field.number_increment' : 'platform_field.number_decrement';
        return html`
            <button type="button" class="qty-btn btn secondary" ?disabled=${disabled}
                aria-label=${host.t(label, null, 'platform')}
                @click=${() => opts.onChange(String(value))}>${direction === 1 ? '+' : '−'}</button>
        `;
    };
    return html`
        <div class="qty-step">
            ${button(-1)}
            <output class="qty-display" aria-label=${opts.label}>
                ${opts.value === '' ? html`<span class="empty">${host.t('run.qty_empty')}</span>` : opts.value}
            </output>
            ${button(1)}
        </div>
    `;
}
