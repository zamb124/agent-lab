import { formatPlatformDate } from '../utils/format-platform-date.js';
import { css, html, nothing } from 'lit';
import type { PlatformElement } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import { formatPlatformNumber } from '../utils/format-platform-number.js';
import { progressStyles, renderProgress } from './progress.js';

export const sandboxTimeStyles = css`
    ${progressStyles}
    .sandbox-time {
        display: grid;
        gap: var(--space-2);
        padding-block: var(--space-2);
        font-size: var(--text-sm);
        font-variant-numeric: tabular-nums;
        color: var(--text-primary);
    }
    .sandbox-time-header {
        display: flex;
        flex-wrap: wrap;
        justify-content: space-between;
        gap: var(--space-1) var(--space-3);
    }
    .sandbox-time small { font-size: var(--text-xs); color: var(--text-secondary); }
`;

export function renderSandboxTime(host: Pick<PlatformElement, 'bus' | 't'>, value: unknown) {
    if (!isPlainRecord(value)) return nothing;
    const { included_ms, remaining_ms, price_per_second, renews_at } = value;
    if (typeof included_ms !== 'number' || included_ms <= 0
        || typeof remaining_ms !== 'number' || remaining_ms < 0 || remaining_ms > included_ms
        || typeof price_per_second !== 'number' || typeof renews_at !== 'string') return nothing;
    const locale = host.bus.getState().i18n.locale;
    const title = host.t('sandbox_time.title', { minutes: included_ms / 60000 }, 'platform');
    const remaining = remaining_ms === 0
        ? host.t('sandbox_time.empty', null, 'platform')
        : host.t('sandbox_time.remaining', {
            minutes: Math.floor(remaining_ms / 60000),
            seconds: formatPlatformNumber((remaining_ms % 60000) / 1000, locale, { maximumFractionDigits: 3 }),
        }, 'platform');
    return html`
        <section class="sandbox-time" aria-label=${title}>
            <div class="sandbox-time-header"><strong>${title}</strong><span>${remaining}</span></div>
            ${renderProgress(remaining, 100 * remaining_ms / included_ms)}
            <small>${host.t('sandbox_time.terms', {
                price: formatPlatformNumber(price_per_second, locale),
                date: formatPlatformDate(renews_at, locale, { day: 'numeric', month: 'long', timeZone: 'UTC' }),
            }, 'platform')}</small>
        </section>
    `;
}
