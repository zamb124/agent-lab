/** Общий для автономного Flow UI и приложения выбор местного времени. */
import { responsiveColumns } from '../styles/shared/grid.styles.js';
import { css, html, nothing } from 'lit';
import en from '../../../../i18n/translations/en/time_input.json' with { type: 'json' };
import ru from '../../../../i18n/translations/ru/time_input.json' with { type: 'json' };
import { browserTimeZone, formatPlatformDate, formatPlatformDateTime, formatTimeZoneName } from './format-platform-date.js';
import type { MinuteResolution } from './instant.js';

interface TimeChoice {
    zone: string;
    locale: string;
    name: string;
    resolution: MinuteResolution | null;
    label?: string;
    zoneInControl?: boolean;
    allDay?: boolean;
    disabled?: boolean;
    onOffset(offset: string): void;
    onSuggestion(minute: string): void;
}

export function renderTimeChoice(choice: TimeChoice) {
    const { zone, name, resolution, disabled } = choice;
    const locale = choice.locale.toLowerCase().startsWith('ru') ? 'ru' : 'en';
    const text = locale === 'ru' ? ru : en;
    const viewer = browserTimeZone();
    const label = choice.label ? choice.label + ' · ' : '';
    const local = resolution?.value && zone !== viewer && !choice.allDay
        ? html`<span class="clock-zone">${label}${text.local} · ${formatPlatformDateTime(resolution.value, locale, viewer)}</span>`
        : nothing;
    const suggestion = choice.allDay ? undefined : resolution?.suggestion;
    const context = choice.zoneInControl ? nothing
        : html`<span class="clock-zone" title=${zone}>${formatTimeZoneName(zone, locale)}</span>`;
    if (!resolution || resolution.offsets.length === 1) {
        return html`${context}${local}`;
    }
    if (resolution.offsets.length === 0) {
        return html`${context}<div class="clock-notice">
            <span role="alert">${label}${suggestion ? text.gap : text.invalid}</span>
            ${suggestion ? html`
                <button type="button" ?disabled=${disabled} @click=${() => choice.onSuggestion(suggestion)}>
                    ${text.choose} ${formatPlatformDate(suggestion.slice(0, 10), locale, { day: 'numeric', month: 'short', year: 'numeric' })} · ${suggestion.slice(11)}
                </button>` : nothing}
        </div>`;
    }
    return html`${context}<fieldset class="clock-choice" ?disabled=${disabled}>
        <legend>${label}${text.fold}</legend>
        <div>${resolution.offsets.map((offset, index) => html`
            <label>
                <input type="radio" name=${name} .value=${offset} .checked=${resolution.selected === offset}
                    @change=${(event: Event) => { event.stopPropagation(); choice.onOffset(offset); }}>
                <span>${index === 0 ? text.first : text.second}<strong>UTC${offset}</strong></span>
            </label>`)}</div>
    </fieldset>${local}`;
}

export const timeChoiceStyles = css`
    .clock-zone, .clock-choice, .clock-notice {
        display: block;
        min-inline-size: 0;
        margin: 6px 0 0;
        padding: 0;
        border: 0;
        color: var(--time-secondary, var(--text-secondary));
        font-size: .8125rem;
        line-height: 1.45;
        overflow-wrap: anywhere;
    }
    .clock-choice legend { padding: 0; }
    .clock-choice > div {
        display: grid;
        ${responsiveColumns('auto-fit', 7.5, 'rem')}
        gap: 6px;
        margin-top: 6px;
    }
    .clock-choice label, .clock-notice button {
        display: flex;
        align-items: center;
        box-sizing: border-box;
        min-height: 44px;
        gap: 8px;
        border: 1px solid color-mix(in srgb, currentColor 28%, transparent);
        border-radius: var(--radius-md);
        padding: 7px 10px;
        cursor: pointer;
        font: inherit;
        color: inherit;
        background: transparent;
    }
    .clock-choice label:has(:checked), .clock-notice button {
        border-color: var(--time-accent, var(--accent));
        background: color-mix(in srgb, var(--time-accent, var(--accent)) 10%, transparent);
    }
    .clock-choice label:has(:focus-visible), .clock-notice button:focus-visible {
        outline: 2px solid var(--time-accent, var(--accent));
        outline-offset: 2px;
    }
    .clock-choice label input[type='radio'] {
        flex-shrink: 0;
        margin: 0;
        accent-color: var(--time-accent, var(--accent));
    }
    .clock-choice strong { display: block; font-variant-numeric: tabular-nums; }
    .clock-notice button { margin-top: 6px; max-width: 100%; font-weight: 600; }
    .clock-choice:disabled label, .clock-notice button:disabled { cursor: default; opacity: .6; }
`;
