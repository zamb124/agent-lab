import type { FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import {
    browserTimeZone,
    formatPlatformDate,
    formatPlatformDateTime,
    normalizeIsoDateForField,
} from '../../utils/format-platform-date.js';
import { renderTimeChoice, timeChoiceStyles } from '../../utils/time-choice.js';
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

export class PlatformFieldDate extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: String },
        mode: { type: String },
        disabled: { type: Boolean },
        required: { type: Boolean },
        datetime: { type: Boolean },
        zone: { type: String },
        pending: { state: true },
        placeholder: { type: String },
    };

    declare value: string | null;
    declare mode: string;
    declare disabled: boolean;
    declare required: boolean;
    declare datetime: boolean;
    declare zone: string | undefined;
    private declare pending: string | undefined;

    clearPending(): void {
        this.pending = undefined;
    }

    private get timeZone(): string {
        return this.zone ?? browserTimeZone();
    }
    declare placeholder: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        timeChoiceStyles,
        css`
            :host {
                display: block;
                width: 100%;
                min-width: 0;
            }

            .field-pill-readonly-text {
                font-variant-numeric: tabular-nums;
            }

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
        this.required = false;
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
        return this.datetime ? localMinute(val, this.timeZone) : normalizeIsoDateForField(val, this.timeZone);
    }

    private readonly locale = this.select(state => state.i18n.locale);

    _formatDisplay(val: unknown): string | null {
        if (val === null || val === undefined || typeof val !== 'string' || val.length === 0) {
            return null;
        }
        const locale = this.locale.value;
        if (this.datetime) {
            return formatPlatformDateTime(val, locale, this.timeZone);
        }
        return formatPlatformDate(this._normalizeFieldValue(val), locale);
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

        return html`
            <platform-date-picker
                mode=${pickerMode}
                .displayZone=${this.datetime ? this.timeZone : undefined}
                .ariaLabel=${this.ariaLabel}
                .fieldFeedback=${this.fieldFeedback}
                value-format="iso"
                .value=${raw.length === 0 ? null : raw}
                .placeholder=${this.placeholder}
                ?disabled=${this.disabled}
                ?required=${this.required}
                ?embedded=${true}
                @change=${this._onChange}
            ></platform-date-picker>
            ${this.datetime ? renderTimeChoice({
                zone: this.timeZone, locale: this.locale.value, name: 'offset', resolution,
                zoneInControl: this.timeZone === browserTimeZone(),
                disabled: this.disabled, onOffset: offset => this.commit(raw, offset),
                onSuggestion: minute => this.commit(minute),
            }) : null}
        `;
    }
}

customElements.define('platform-field-date', PlatformFieldDate);

/** Не отправлять старое значение формы, пока пользователь уточняет время. */
export class InstantFields {
    private readonly pending = new Set<PlatformFieldDate>();

    constructor(private readonly host: { requestUpdate(): void }) {}

    readonly onValidity = (event: CustomEvent<{ valid: boolean }>): void => {
        const field = event.composedPath()[0];
        if (!(field instanceof PlatformFieldDate)) throw new TypeError('Expected platform-field-date');
        if (event.detail.valid) this.pending.delete(field);
        else this.pending.add(field);
        this.host.requestUpdate();
    };

    get invalid(): boolean {
        return Array.from(this.pending).some(field => field.isConnected);
    }

    reset(): void {
        for (const field of this.pending) field.clearPending();
        this.pending.clear();
        this.host.requestUpdate();
    }
}
