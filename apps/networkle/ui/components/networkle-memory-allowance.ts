import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { MemoryAllowance } from '@platform/lib/events/wire/networkle.gen.js';

/** One company pool, rendered from the same catalog response in NetWorkle and Flows. */
export class NetworkleMemoryAllowance extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties = { allowance: { attribute: false } };
    declare allowance?: MemoryAllowance | null;
    private readonly locale = this.select(state => state.i18n.locale);

    static override styles = [PlatformElement.styles, css`
        :host { display: grid; gap: var(--space-2); min-width: 0; color: var(--text-primary); }
        strong { font-size: var(--text-sm); }
        label, p { font-size: var(--text-xs); line-height: 1.5; }
        label { display: grid; grid-template-columns: 1fr auto; gap: var(--space-1); }
        span { font-variant-numeric: tabular-nums; }
        p { margin: 0; color: var(--text-secondary); }
        progress { width: 100%; height: var(--space-2); grid-column: 1 / -1; accent-color: var(--accent); }
        @container (min-width: 38rem) {
            :host { grid-template-columns: repeat(3, minmax(0, 1fr)); column-gap: var(--space-5); }
            strong, p { grid-column: 1 / -1; }
        }
        .full { color: var(--error); }
        .full progress { accent-color: var(--error); }
    `];

    override render() {
        const value = this.allowance;
        if (!value) return nothing;
        const mib = 1024 * 1024;
        const rows = [
            ['searches', value.searches_used, value.search_limit],
            ['writes', value.writes_used, value.write_limit],
            ['storage', value.storage_used_bytes / mib, value.storage_limit_bytes / mib],
        ] as const;
        const format = new Intl.NumberFormat(this.locale.value, { maximumFractionDigits: 2 });
        return html`
            <strong>${this.t('memory_allowance.title')}</strong>
            ${rows.map(([key, used, limit]) => html`
                <label class=${used >= limit ? 'full' : ''}>
                    ${this.t('memory_allowance.' + key)}
                    <span>${format.format(used)} / ${format.format(limit)}</span>
                    <progress value=${Math.min(used, limit)} max=${limit}></progress>
                </label>`)}
            <p>${this.t('memory_allowance.terms')}</p>
        `;
    }
}

customElements.define('networkle-memory-allowance', NetworkleMemoryAllowance);
