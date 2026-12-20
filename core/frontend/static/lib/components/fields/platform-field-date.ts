import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import {
    formatPlatformDate,
    formatPlatformDateTime,
    normalizeIsoDateForField,
} from '../../utils/format-platform-date.js';
import { localMinute, resolveMinute } from '../../utils/instant.js';
import '../platform-date-picker.js';
import { isPlainRecord } from '../../events/payload.js';

function changeValue(event: Event): string | null {
    if (!(event instanceof CustomEvent) || !isPlainRecord(event.detail)) {
        throw new Error('platform-field-date: change detail must be an object');
    }
    const value = event.detail.value;
    if (value === null) return null;
    if (typeof value !== 'string') {
        throw new Error('platform-field-date: change value must be a string');
    }
    return value;
}

function inputValue(event: Event): string {
    const target = event.target;
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('platform-field-date: input target must be an input');
    }
    return target.value;
}

const ISO_DATE_VALUE = /^(\d{4})-(\d{2})-(\d{2})$/;

export class PlatformFieldDate extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: String },
        mode: { type: String },
        disabled: { type: Boolean },
        datetime: { type: Boolean },
        zone: { type: String },
        pending: { state: true },
        placeholder: { type: String },
    };

    declare value: string | null;
    declare mode: string;
    declare disabled: boolean;
    declare datetime: boolean;
    declare zone: string | undefined;
    private declare pending: string | undefined;

    private get timeZone(): string {
        return this.zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
    }
    declare placeholder: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                width: 100%;
                min-width: 0;
            }

            .field-pill-readonly-text {
                font-variant-numeric: tabular-nums;
            }

            small, [role=alert], .offsets {
                display: block;
                margin-top: .35rem;
                font-size: .8rem;
                line-height: 1.4;
            }
            .offsets label { display: inline-flex; align-items: center; padding: .45rem .5rem .45rem 0; }
            platform-date-picker {
                width: 100%;
            }
        `,
    ];

    constructor() {
        super();
        this.value = null;
        this.mode = 'view';
        this.disabled = false;
        this.datetime = false;
        this.placeholder = '';
    }

    _onChange(e: Event): void {
        e.stopPropagation();
        this.commit(changeValue(e));
    }

    private commit(local: string | null, offset?: string): void {
        let value = local;
        if (this.datetime) {
            value = local ? resolveMinute(local, this.timeZone, offset, this.value ?? undefined).value : null;
            this.pending = local && !value ? local : undefined;
            this.dispatchEvent(new CustomEvent('instant-validity', {
                detail: { valid: !this.pending }, bubbles: true, composed: true,
            }));
            if (this.pending) return;
        }
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value },
            bubbles: true,
            composed: true,
        }));
    }

    _onFreeformDateInput(e: InputEvent): void {
        const v = inputValue(e);
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: v },
            bubbles: true,
            composed: true,
        }));
    }

    _storedStringMatchesIsoFormat(val: unknown): boolean {
        if (val === null || val === undefined) return true;
        if (typeof val !== 'string') return false;
        if (val.length === 0) return true;
        return ISO_DATE_VALUE.test(val);
    }

    _normalizeFieldValue(val: unknown): string {
        if (val === null || val === undefined) {
            return '';
        }
        if (typeof val !== 'string') {
            throw new Error('platform-field-date: value must be string');
        }
        if (val.length === 0) {
            return '';
        }
        return this.datetime ? localMinute(val, this.timeZone) : normalizeIsoDateForField(val);
    }

    private readonly locale = this.select(state => state.i18n.locale);

    _formatDisplay(val: unknown): string | null {
        if (val === null || val === undefined || typeof val !== 'string' || val.length === 0) {
            return null;
        }
        const locale = this.locale.value;
        if (this.datetime) {
            return formatPlatformDateTime(val, locale ?? 'ru');
        }
        return formatPlatformDate(this._normalizeFieldValue(val), locale ?? 'ru');
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            const formatted = this._formatDisplay(this.value);
            return formatted
                ? html`<span class="field-pill-readonly-text">${formatted}</span>`
                : html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
        }

        const pickerMode = this.datetime ? 'datetime' : 'date';
        const raw = this.pending ?? this._normalizeFieldValue(this.value);
        const resolution = this.datetime && raw ? resolveMinute(raw, this.timeZone, undefined, this.value ?? undefined) : null;

        if (!this.datetime && !this._storedStringMatchesIsoFormat(raw)) {
            const display = typeof raw === 'string' ? raw : String(raw);
            return html`
                <input
                    type="text"
                    aria-label=${this.ariaLabel}
                    ${fieldFeedback(this.fieldFeedback)}
                    class="field-pill-input"
                    .value=${display}
                    placeholder=${this.placeholder}
                    ?disabled=${this.disabled}
                    @input=${this._onFreeformDateInput}
                />
            `;
        }

        return html`
            <platform-date-picker
                mode=${pickerMode}
                .ariaLabel=${this.ariaLabel}
                .fieldFeedback=${this.fieldFeedback}
                value-format="iso"
                .value=${raw.length === 0 ? null : raw}
                .placeholder=${this.placeholder}
                ?disabled=${this.disabled}
                ?embedded=${true}
                @change=${this._onChange}
            ></platform-date-picker>
            ${this.datetime ? html`<small>${this.timeZone}</small>` : null}
            ${resolution?.offsets.length === 0 ? html`<span role="alert">${this.t('date_picker.time_gap')}</span>` : null}
            ${resolution && resolution.offsets.length > 1 ? html`
                <div class="offsets" role="radiogroup" aria-label=${this.t('date_picker.time_fold')}>
                    <div>${this.t('date_picker.time_fold')}</div>
                    ${resolution.offsets.map(offset => html`<label>
                        <input type="radio" name="offset" .checked=${offset === resolution.selected}
                            ?disabled=${this.disabled}
                            @change=${(event: Event) => { event.stopPropagation(); this.commit(raw, offset); }}>
                        UTC${offset}
                    </label>`)}
                </div>` : null}
        `;
    }
}

customElements.define('platform-field-date', PlatformFieldDate);
