import { fieldFeedback, type FieldFeedback } from '../platform-element/field-feedback.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import type { SelectController } from '../events/select-controller.js';
import { formatTimeZoneName } from '../utils/format-platform-date.js';
import { instantMilliseconds, parseDateInputLocal } from '../utils/instant.js';
import { PlatformElement } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import { PlatformPopover } from './platform-popover.js';
import './platform-icon.js';
import './fields/platform-field-shell.js';

function timeInputValue(event: Event): string {
    const target = event.composedPath()[0];
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('platform-date-picker: time input target must be an input');
    }
    return target.value;
}

const DATETIME_PATTERN = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;
const TIME_PATTERN = /^(\d{2}):(\d{2})$/;
const DAYS_IN_WEEK = 7;

function pad2(value: number | string): string {
    return String(value).padStart(2, '0');
}

function assertEnumValue(fieldName: string, value: unknown, allowedValues: readonly unknown[]): void {
    if (!allowedValues.includes(value)) {
        throw new Error(`${fieldName} must be one of: ${allowedValues.join(', ')}`);
    }
}

function cloneDate(date: Date): Date {
    return new Date(date.getTime());
}

function startOfDay(date: Date): Date {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function parseIsoDateTime(value: string): Date {
    const match = DATETIME_PATTERN.exec(value);
    if (match) {
        const year = Number(match[1]);
        const month = Number(match[2]) - 1;
        const day = Number(match[3]);
        const hours = Number(match[4]);
        const minutes = Number(match[5]);
        return new Date(year, month, day, hours, minutes, 0, 0);
    }
    const parsed = new Date(instantMilliseconds(value));
    return new Date(
        parsed.getFullYear(),
        parsed.getMonth(),
        parsed.getDate(),
        parsed.getHours(),
        parsed.getMinutes(),
        0,
        0,
    );
}

function parseIsoTime(value: string): number {
    const match = TIME_PATTERN.exec(value);
    if (!match) {
        throw new Error(`Invalid time format: ${value}`);
    }
    const hours = Number(match[1]);
    const minutes = Number(match[2]);
    if (hours < 0 || hours > 23) {
        throw new Error(`Hour is out of range: ${value}`);
    }
    if (minutes < 0 || minutes > 59) {
        throw new Error(`Minute is out of range: ${value}`);
    }
    return (hours * 60) + minutes;
}

function formatIsoDate(date: Date): string {
    return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function formatIsoDateTime(date: Date): string {
    return `${formatIsoDate(date)}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function formatIsoTime(totalMinutes: number): string {
    const hours = Math.floor(totalMinutes / 60);
    const minutes = totalMinutes % 60;
    return `${pad2(hours)}:${pad2(minutes)}`;
}

function minutesToDate(totalMinutes: number): Date {
    const hours = Math.floor(totalMinutes / 60);
    const minutes = totalMinutes % 60;
    return new Date(1970, 0, 1, hours, minutes, 0, 0);
}

function dateToMinutes(date: Date): number {
    return (date.getHours() * 60) + date.getMinutes();
}

function compareDateOnly(left: Date, right: Date): number {
    const leftValue = startOfDay(left).getTime();
    const rightValue = startOfDay(right).getTime();
    if (leftValue < rightValue) {
        return -1;
    }
    if (leftValue > rightValue) {
        return 1;
    }
    return 0;
}

function dateAtWeekStart(date: Date): Date {
    const result = startOfDay(date);
    const day = result.getDay();
    const shift = day === 0 ? 6 : day - 1;
    result.setDate(result.getDate() - shift);
    return result;
}

function normalizeDateForMode(mode: string, date: Date): Date {
    if (mode === 'date') {
        return startOfDay(date);
    }
    return cloneDate(date);
}

function applyMinutes(date: Date, minutes: number): Date {
    const target = cloneDate(date);
    target.setHours(Math.floor(minutes / 60), minutes % 60, 0, 0);
    return target;
}

function toRangeValue(startValue: unknown, endValue: unknown, valueFormat: string): { start: unknown; end: unknown } {
    if (valueFormat === 'date') {
        return {
            start: startValue,
            end: endValue,
        };
    }
    return {
        start: startValue,
        end: endValue,
    };
}

const datePickerPopupStyles = css`
        platform-popover::part(surface) {
            background: var(--platform-date-picker-popup-bg);
            border-color: var(--platform-date-picker-popup-border);
        }
        .dp-portal-popup {
            width: 320px;
            max-width: calc(100vw - 2 * var(--space-3));
            padding: var(--space-3);
            display: flex;
            flex-direction: column;
            gap: var(--space-2);
            pointer-events: auto;
            font-family: var(--font-sans);
            color: var(--text-primary);
            box-sizing: border-box;
        }
        .dp-portal-popup .calendar-header {
            display: flex; align-items: center; justify-content: space-between; gap: 8px;
        }
        .dp-portal-popup .month-label {
            font-size: var(--text-base); font-weight: 600; color: var(--text-primary);
            text-transform: capitalize;
        }
        .dp-portal-popup .nav-buttons { display: flex; align-items: center; gap: 4px; }
        .dp-portal-popup .icon-btn {
            width: var(--control-height-dense); height: var(--control-height-dense); border-radius: var(--radius-full);
            border: 1px solid var(--border-default); background: var(--glass-solid-medium);
            color: var(--text-secondary); display: inline-flex; align-items: center; justify-content: center;
            cursor: pointer; font-size: 16px; line-height: 1;
        }
        .dp-portal-popup .icon-btn:hover { border-color: var(--accent); color: var(--text-primary); }
        .dp-portal-popup .calendar-grid {
            display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 4px;
        }
        .dp-portal-popup .weekday {
            text-align: center; color: var(--text-tertiary); font-size: var(--text-xs);
            font-weight: 600; padding-bottom: 4px; text-transform: uppercase;
        }
        .dp-portal-popup .day-btn {
            height: var(--control-height-compact); border: 1px solid transparent; border-radius: var(--radius-md);
            background: transparent; color: var(--text-primary); font-size: var(--text-sm);
            cursor: pointer;
        }
        .dp-portal-popup .day-btn:hover {
            border-color: var(--platform-date-picker-day-hover-border);
            background: var(--platform-date-picker-day-hover-bg);
        }
        .dp-portal-popup .day-btn.muted { color: var(--text-disabled); }
        .dp-portal-popup .day-btn.today { border-color: var(--accent); }
        .dp-portal-popup .day-btn.selected { background: var(--accent); color: var(--text-on-accent); }
        .dp-portal-popup .day-btn.in-range {
            background: var(--platform-date-picker-range-bg);
            color: var(--platform-date-picker-range-text);
        }
        .dp-portal-popup .day-btn:focus-visible { outline: none; box-shadow: var(--focus-ring); }
        .dp-portal-popup .footer-row {
            display: flex; align-items: center; justify-content: space-between; gap: 8px;
        }
        .dp-portal-popup .footer-actions {
            display: inline-flex;
            gap: var(--space-1);
            margin-inline-start: auto;
        }
        .dp-portal-popup .text-btn {
            border: 1px solid var(--border-default); background: var(--glass-solid-medium);
            color: var(--text-secondary); border-radius: var(--control-radius-dense);
            min-height: var(--control-height-dense);
            padding: 0 var(--space-2); font-size: var(--text-xs); cursor: pointer;
        }
        .dp-portal-popup .text-btn:hover { color: var(--text-primary); border-color: var(--accent); }
        .dp-portal-popup .range-label {
            font-size: var(--text-xs);
            line-height: 1.25;
            color: var(--text-secondary);
        }
        .dp-portal-popup .range-label:empty { display: none; }
        @media (max-height: 720px), (max-width: 480px) {
            .dp-portal-popup { padding: var(--space-2); }
            .dp-portal-popup .calendar-grid { gap: 2px; }
            .dp-portal-popup .day-btn { height: var(--control-height-dense); }
            .dp-portal-popup .weekday { padding-bottom: 0; }
        }
        .dp-portal-popup .time-layout { display: grid; gap: 8px; }
        .dp-portal-popup .time-label {
            display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2);
            font-size: var(--text-xs); color: var(--text-secondary);
        }
        .dp-portal-popup .time-zone { font-weight: var(--font-medium); overflow-wrap: anywhere; }
        .dp-portal-popup .time-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
        .dp-portal-popup .time-field {
            display: flex; align-items: center; gap: 4px;
            border: 1px solid var(--border-default); border-radius: var(--control-radius-dense);
            background: var(--glass-solid-medium); padding: 4px 8px;
        }
        .dp-portal-popup .time-input {
            width: 100%; border: none; background: transparent;
            color: var(--text-primary); font-size: var(--text-sm); outline: none;
        }
        .dp-portal-popup .divider { color: var(--text-tertiary); font-size: var(--text-sm); }
    `;

type TimeTarget = 'single' | 'start' | 'end';

interface CalendarCell {
    date: Date;
    iso: string;
    inCurrentMonth: boolean;
}

export class PlatformDatePicker extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        mode: { type: String, reflect: true },
        selection: { type: String, reflect: true },
        valueFormat: { type: String, attribute: 'value-format', reflect: true },
        value: { attribute: false },
        min: { type: String },
        max: { type: String },
        step: { type: Number },
        locale: { type: String },
        disabled: { type: Boolean, reflect: true },
        readonly: { type: Boolean, reflect: true },
        required: { type: Boolean, reflect: true },
        placeholder: { type: String },
        displayZone: { attribute: false },
        label: { type: String },
        leadingIcon: { type: String, attribute: 'leading-icon' },
        embedded: { type: Boolean, reflect: true },
        hideTriggerIcon: { type: Boolean, attribute: 'hide-trigger-icon', reflect: true },
        compact: { type: Boolean, reflect: true },
        open: { type: Boolean, reflect: true },
        _viewYear: { state: true },
        _viewMonth: { state: true },
        _focusedDateIso: { state: true },
        _activeTimeTarget: { state: true },
        _singleDate: { state: true },
        _rangeStart: { state: true },
        _rangeEnd: { state: true },
        _singleTime: { state: true },
        _rangeStartTime: { state: true },
        _rangeEndTime: { state: true },
    };
    declare mode: string;
    declare selection: string;
    declare valueFormat: string;
    declare value: unknown;
    declare min: string;
    declare max: string;
    declare step: number;
    declare locale: string;
    private _localeSel: SelectController<string> | null;
    declare disabled: boolean;
    declare readonly: boolean;
    declare required: boolean;
    declare placeholder: string;
    declare displayZone?: string;
    declare label: string;
    declare leadingIcon: string;
    declare embedded: boolean;
    declare hideTriggerIcon: boolean;
    declare compact: boolean;
    declare open: boolean;
    declare _viewYear: number;
    declare _viewMonth: number;
    declare _focusedDateIso: string;
    declare _activeTimeTarget: TimeTarget;
    declare _singleDate: Date | null;
    declare _rangeStart: Date | null;
    declare _rangeEnd: Date | null;
    declare _singleTime: number | null;
    declare _rangeStartTime: number | null;
    declare _rangeEndTime: number | null;

    private _updatingFromExternal: boolean;
    private _anchor: HTMLElement | null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        datePickerPopupStyles,
        css`
            :host {
                display: inline-block;
                position: relative;
                min-width: 180px;
            }

            :host([embedded]) {
                display: block;
                width: 100%;
                min-width: 0;
            }

            :host([compact]:not([embedded])) { min-width: 120px; }

            /* Внешний вид поля задаёт platform-field-shell либо родительский platform-field. */
            :host button.trigger {
                width: 100%;
                min-width: 0;
                min-height: var(--field-pill-number-spin-height);
                border: none;
                border-radius: 0;
                background: transparent;
                padding: 0;
                color: var(--field-pill-input-color);
                font-size: var(--field-pill-input-size);
                font-weight: var(--field-pill-input-weight);
                line-height: var(--field-pill-input-line);
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                cursor: pointer;
            }

            :host([embedded][mode="datetime"]) .trigger {
                gap: 0;
            }

            :host([embedded][mode="datetime"]) .trigger > platform-icon {
                flex: 0 0 var(--control-height-dense);
                color: var(--text-secondary);
            }

            :host([compact]:not([embedded])) .trigger {
                min-height: calc(var(--control-height-compact) - 2px);
                font-size: var(--field-pill-compact-input-size);
                font-weight: var(--field-pill-compact-input-weight);
            }

            :host([disabled]) .trigger {
                opacity: 0.6;
                cursor: not-allowed;
            }

            .trigger-text {
                flex: 1;
                min-width: 0;
                text-align: left;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .trigger:focus-visible {
                outline: none; /* Общую рамку фокуса рисует fieldset:focus-within. */
            }

            .trigger-placeholder {
                color: var(--text-tertiary);
            }

            .leading-icon {
                color: var(--text-tertiary);
                flex-shrink: 0;
            }

        `,
    ];

    constructor() {
        super();
        this.mode = 'date';
        this.selection = 'single';
        this.valueFormat = 'iso';
        this.value = null;
        this.min = '';
        this.max = '';
        this.step = 1;
        this.locale = '';
        this._localeSel = null;
        this.disabled = false;
        this.readonly = false;
        this.required = false;
        this.placeholder = '';
        this.label = '';
        this.leadingIcon = 'calendar';
        this.embedded = false;
        this.hideTriggerIcon = false;
        this.compact = false;
        this.open = false;

        const now = new Date();
        this._viewYear = now.getFullYear();
        this._viewMonth = now.getMonth();
        this._focusedDateIso = formatIsoDate(now);
        this._activeTimeTarget = 'single';
        this._singleDate = null;
        this._rangeStart = null;
        this._rangeEnd = null;
        this._singleTime = null;
        this._rangeStartTime = null;
        this._rangeEndTime = null;

        this._updatingFromExternal = false;
        this._anchor = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._localeSel = this.select((state) => state.i18n.locale);
    }

    requestOpen(): void {
        if (this.disabled) {
            throw new Error('PlatformDatePicker.requestOpen: picker is disabled');
        }
        this.open = true;
    }


    _renderPopup(): unknown {
        if (!this.open) {
            return nothing;
        }
        return html`
            <div class="dp-portal-popup" role="dialog" aria-modal="false" aria-label="${this.t('date_picker.dialog_label')}">
                ${this._renderCalendarSection()}
                ${this._renderTimeSection()}
                <div class="footer-row">
                    <div class="range-label">${this._rangeStatusLabel()}</div>
                    <div class="footer-actions">
                        <button type="button" class="text-btn" @click=${() => this._selectToday()}>${this.t('date_picker.today')}</button>
                        ${this.required ? nothing : html`
                            <button type="button" class="text-btn" @click=${() => this._clearValue()}>${this.t('date_picker.clear')}</button>
                        `}
                        ${(this.mode === 'time' || this.mode === 'datetime') ? html`
                            <button type="button" class="text-btn" @click=${() => this._applyTimeChanges()}>${this.t('date_picker.apply')}</button>
                        ` : ''}
                    </div>
                </div>
            </div>
        `;
    }

    _focusFocusedDay(): void {
        const dayButton = this.renderRoot?.querySelector(
            `.day-btn[data-date="${this._focusedDateIso}"]`,
        );
        if (dayButton instanceof HTMLElement) {
            dayButton.focus({ preventScroll: true });
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        if (changed.has('mode')) {
            assertEnumValue('mode', this.mode, ['date', 'datetime', 'time']);
        }
        if (changed.has('selection')) {
            assertEnumValue('selection', this.selection, ['single', 'range']);
        }
        if (changed.has('valueFormat')) {
            assertEnumValue('value-format', this.valueFormat, ['iso', 'date']);
        }
        if (changed.has('value')) {
            this._syncInternalFromExternalValue();
        }
        if (this._anchor === null && this.hasUpdated) {
            const trigger = this.renderRoot?.querySelector('platform-field-shell')
                ?? this.renderRoot?.querySelector('.trigger');
            if (trigger instanceof HTMLElement) {
                this._anchor = trigger;
            }
        }
    }

    willUpdateOpenState(): void {
        const anchorDate = this._singleDate ?? this._rangeStart ?? this._rangeEnd ?? new Date();
        this._viewYear = anchorDate.getFullYear();
        this._viewMonth = anchorDate.getMonth();
        this._focusedDateIso = formatIsoDate(anchorDate);
    }

    override updated(changed: PropertyValues<this>): void {
        if (!this.open) {
            return;
        }
        // Календарь меняет высоту при переключении месяца и режима времени.
        const popover = this.renderRoot.querySelector('platform-popover');
        if (!(popover instanceof PlatformPopover)) {
            throw new Error('platform-date-picker: open calendar popover is missing');
        }
        popover.reposition();
        if (changed.has('open')) {
            this._focusFocusedDay();
        }
    }

    _syncInternalFromExternalValue(): void {
        this._updatingFromExternal = true;
        this._singleDate = null;
        this._rangeStart = null;
        this._rangeEnd = null;
        this._singleTime = null;
        this._rangeStartTime = null;
        this._rangeEndTime = null;

        if (this.value === null || this.value === undefined || this.value === '') {
            this._updatingFromExternal = false;
            return;
        }

        if (this.selection === 'single') {
            this._syncSingleValue(this.value);
            this._updatingFromExternal = false;
            return;
        }

        if (!isPlainRecord(this.value)) {
            throw new Error('Range value must be object {start, end}');
        }

        const start = this.value.start;
        const end = this.value.end;
        const startValue = start === undefined ? null : start;
        const endValue = end === undefined ? null : end;
        this._syncRangeValue(startValue, endValue);
        this._updatingFromExternal = false;
    }

    _syncSingleValue(value: unknown): void {
        if (this.mode === 'time') {
            this._singleTime = this._parseIncomingTime(value);
            return;
        }
        // Гражданские часы не проходят через DST зоны браузера.
        const civil = this.mode === 'datetime' && this.valueFormat === 'iso' && typeof value === 'string'
            && DATETIME_PATTERN.test(value);
        const parsedDate = civil ? parseDateInputLocal(value.slice(0, 10)) : this._parseIncomingDateLike(value);
        if (this.mode === 'datetime') this._singleTime = civil ? parseIsoTime(value.slice(11)) : dateToMinutes(parsedDate);
        this._singleDate = parsedDate;
        this._viewYear = parsedDate.getFullYear();
        this._viewMonth = parsedDate.getMonth();
        this._focusedDateIso = formatIsoDate(parsedDate);
    }

    _syncRangeValue(startValue: unknown, endValue: unknown): void {
        if (this.mode === 'time') {
            this._rangeStartTime = startValue === null ? null : this._parseIncomingTime(startValue);
            this._rangeEndTime = endValue === null ? null : this._parseIncomingTime(endValue);
            return;
        }

        this._rangeStart = startValue === null ? null : this._parseIncomingDateLike(startValue);
        this._rangeEnd = endValue === null ? null : this._parseIncomingDateLike(endValue);

        const anchor = this._rangeStart ?? this._rangeEnd;
        if (anchor) {
            this._viewYear = anchor.getFullYear();
            this._viewMonth = anchor.getMonth();
            this._focusedDateIso = formatIsoDate(anchor);
        }
    }

    _parseIncomingDateLike(value: unknown): Date {
        if (this.valueFormat === 'date') {
            if (!(value instanceof Date)) {
                throw new Error('Value must be Date when value-format=date');
            }
            return normalizeDateForMode(this.mode, value);
        }
        if (typeof value !== 'string') {
            throw new Error('Value must be string when value-format=iso');
        }
        if (this.mode === 'date') {
            return value.includes('T') ? startOfDay(new Date(instantMilliseconds(value))) : parseDateInputLocal(value);
        }
        if (this.mode === 'datetime') {
            return parseIsoDateTime(value);
        }
        throw new Error('Date-like parser is unavailable for mode=time');
    }

    _parseIncomingTime(value: unknown): number {
        if (this.valueFormat === 'date') {
            if (!(value instanceof Date)) {
                throw new Error('Time value must be Date when value-format=date');
            }
            return dateToMinutes(value);
        }
        if (typeof value !== 'string') {
            throw new Error('Time value must be string when value-format=iso');
        }
        return parseIsoTime(value);
    }

    _togglePopup(): void {
        if (this.disabled || this.readonly) {
            return;
        }
        this.open = !this.open;
        if (this.open) {
            this.willUpdateOpenState();
        }
    }

    _closePopup(): void {
        this.open = false;
    }

    _shiftMonth(delta: number): void {
        const base = new Date(this._viewYear, this._viewMonth, 1);
        base.setMonth(base.getMonth() + delta);
        this._viewYear = base.getFullYear();
        this._viewMonth = base.getMonth();
    }

    _effectiveLocale(): string {
        if (typeof this.locale === 'string' && this.locale.trim().length > 0) {
            return this.locale;
        }
        const stateLocale = this._localeSel ? this._localeSel.value : '';
        if (typeof stateLocale === 'string' && stateLocale.length > 0) {
            return stateLocale;
        }
        throw new Error('PlatformDatePicker: locale required (set attribute or i18n locale)');
    }

    _monthLabel(): string {
        const date = new Date(this._viewYear, this._viewMonth, 1);
        return date.toLocaleDateString(this._effectiveLocale(), {
            month: 'long',
            year: 'numeric',
        });
    }

    _weekdayLabels(): string[] {
        const labels: string[] = [];
        const monday = dateAtWeekStart(new Date(2025, 0, 6));
        for (let index = 0; index < DAYS_IN_WEEK; index += 1) {
            const value = new Date(monday);
            value.setDate(monday.getDate() + index);
            labels.push(value.toLocaleDateString(this._effectiveLocale(), { weekday: 'short' }));
        }
        return labels;
    }

    _calendarCells(): CalendarCell[] {
        const firstDay = new Date(this._viewYear, this._viewMonth, 1);
        const firstWeekDate = dateAtWeekStart(firstDay);
        const cells: CalendarCell[] = [];
        for (let index = 0; index < 42; index += 1) {
            const cellDate = new Date(firstWeekDate);
            cellDate.setDate(firstWeekDate.getDate() + index);
            cells.push({
                date: cellDate,
                iso: formatIsoDate(cellDate),
                inCurrentMonth: cellDate.getMonth() === this._viewMonth,
            });
        }
        return cells;
    }

    _isSelected(cellDate: Date): boolean {
        if (this.selection === 'single') {
            if (this.mode === 'time') {
                return false;
            }
            if (!this._singleDate) {
                return false;
            }
            return compareDateOnly(cellDate, this._singleDate) === 0;
        }

        if (!this._rangeStart && !this._rangeEnd) {
            return false;
        }
        if (this._rangeStart && compareDateOnly(cellDate, this._rangeStart) === 0) {
            return true;
        }
        if (this._rangeEnd && compareDateOnly(cellDate, this._rangeEnd) === 0) {
            return true;
        }
        return false;
    }

    _isInRange(cellDate: Date): boolean {
        if (this.selection !== 'range' || !this._rangeStart || !this._rangeEnd) {
            return false;
        }
        const compareStart = compareDateOnly(cellDate, this._rangeStart);
        const compareEnd = compareDateOnly(cellDate, this._rangeEnd);
        return compareStart > 0 && compareEnd < 0;
    }

    _isToday(cellDate: Date): boolean {
        const today = new Date();
        return compareDateOnly(cellDate, today) === 0;
    }

    _commitDateSelection(date: Date, finalize = true): void {
        if (this.selection === 'single') {
            this._singleDate = normalizeDateForMode(this.mode, date);
            if (this.mode === 'datetime') this._singleTime ??= dateToMinutes(date);
            this._setExposedValueFromInternal();
            this._emitValueEvent('input');
            if (finalize) {
                this._emitValueEvent('change');
                if (this.mode === 'date') {
                    this._closePopup();
                }
            }
            return;
        }

        if (!this._rangeStart || (this._rangeStart && this._rangeEnd)) {
            this._rangeStart = normalizeDateForMode(this.mode, date);
            this._rangeEnd = null;
            this._activeTimeTarget = 'start';
            this._setExposedValueFromInternal();
            this._emitValueEvent('input');
            return;
        }

        const normalizedDate = normalizeDateForMode(this.mode, date);
        if (compareDateOnly(normalizedDate, this._rangeStart) < 0) {
            this._rangeEnd = this._rangeStart;
            this._rangeStart = normalizedDate;
        } else {
            this._rangeEnd = normalizedDate;
        }
        this._activeTimeTarget = 'end';
        this._setExposedValueFromInternal();
        this._emitValueEvent('input');
        if (finalize) {
            this._emitValueEvent('change');
            if (this.mode === 'date') {
                this._closePopup();
            }
        }
    }

    _onDayClick(cell: CalendarCell): void {
        if (!cell.inCurrentMonth) {
            this._viewYear = cell.date.getFullYear();
            this._viewMonth = cell.date.getMonth();
        }
        this._focusedDateIso = cell.iso;
        this._commitDateSelection(cell.date, true);
    }

    _onGridKeyDown(event: KeyboardEvent): void {
        const focused = parseDateInputLocal(this._focusedDateIso);
        if (event.key === 'Escape') {
            event.preventDefault();
            this._closePopup();
            return;
        }
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            this._commitDateSelection(focused, true);
            return;
        }

        let changed = false;
        if (event.key === 'ArrowLeft') {
            focused.setDate(focused.getDate() - 1);
            changed = true;
        } else if (event.key === 'ArrowRight') {
            focused.setDate(focused.getDate() + 1);
            changed = true;
        } else if (event.key === 'ArrowUp') {
            focused.setDate(focused.getDate() - 7);
            changed = true;
        } else if (event.key === 'ArrowDown') {
            focused.setDate(focused.getDate() + 7);
            changed = true;
        } else if (event.key === 'Home') {
            const day = focused.getDay();
            const shift = day === 0 ? 6 : day - 1;
            focused.setDate(focused.getDate() - shift);
            changed = true;
        } else if (event.key === 'End') {
            const day = focused.getDay();
            const shift = day === 0 ? 0 : 7 - day;
            focused.setDate(focused.getDate() + shift);
            changed = true;
        } else if (event.key === 'PageUp') {
            if (event.shiftKey) {
                focused.setFullYear(focused.getFullYear() - 1);
            } else {
                focused.setMonth(focused.getMonth() - 1);
            }
            changed = true;
        } else if (event.key === 'PageDown') {
            if (event.shiftKey) {
                focused.setFullYear(focused.getFullYear() + 1);
            } else {
                focused.setMonth(focused.getMonth() + 1);
            }
            changed = true;
        }

        if (!changed) {
            return;
        }
        event.preventDefault();
        this._focusedDateIso = formatIsoDate(focused);
        this._viewYear = focused.getFullYear();
        this._viewMonth = focused.getMonth();
    }

    _setTimeValue(minutesValue: number | null, target: TimeTarget): void {
        if (this.mode === 'datetime') {
            if (minutesValue === null) {
                return;
            }
            if (!Number.isInteger(minutesValue) || minutesValue < 0 || minutesValue > 1439) {
                throw new Error('Time value must be integer from 0 to 1439');
            }
            if (this.selection === 'single') {
                if (!this._singleDate) {
                    return;
                }
                this._singleTime = minutesValue;
                if (this.valueFormat === 'date') this._singleDate = applyMinutes(this._singleDate, minutesValue);
                return;
            }
            if (target === 'start') {
                if (!this._rangeStart) {
                    return;
                }
                this._rangeStart = applyMinutes(this._rangeStart, minutesValue);
                return;
            }
            if (!this._rangeEnd) {
                return;
            }
            this._rangeEnd = applyMinutes(this._rangeEnd, minutesValue);
            return;
        }
        if (minutesValue === null) {
            if (target === 'single') {
                this._singleTime = null;
            } else if (target === 'start') {
                this._rangeStartTime = null;
            } else {
                this._rangeEndTime = null;
            }
            return;
        }
        if (!Number.isInteger(minutesValue) || minutesValue < 0 || minutesValue > 1439) {
            throw new Error('Time value must be integer from 0 to 1439');
        }
        if (target === 'single') {
            this._singleTime = minutesValue;
        } else if (target === 'start') {
            this._rangeStartTime = minutesValue;
        } else {
            this._rangeEndTime = minutesValue;
        }
    }

    _targetTimeValue(target: TimeTarget): number | null {
        if (this.mode === 'datetime') {
            if (this.selection === 'single') {
                return this._singleTime;
            }
            if (target === 'start') {
                return this._rangeStart ? dateToMinutes(this._rangeStart) : null;
            }
            return this._rangeEnd ? dateToMinutes(this._rangeEnd) : null;
        }
        if (target === 'single') {
            return this._singleTime;
        }
        if (target === 'start') {
            return this._rangeStartTime;
        }
        return this._rangeEndTime;
    }

    _onTimePartInput(target: TimeTarget, part: 'hours' | 'minutes', event: Event): void {
        const raw = timeInputValue(event);
        if (raw === '') {
            return;
        }
        const asNumber = Number(raw);
        if (!Number.isInteger(asNumber)) {
            return;
        }

        const stored = this._targetTimeValue(target);
        const current = stored === null ? 0 : stored;
        const currentHours = Math.floor(current / 60);
        const currentMinutes = current % 60;
        const nextHours = part === 'hours' ? asNumber : currentHours;
        const nextMinutes = part === 'minutes' ? asNumber : currentMinutes;

        if (nextHours < 0 || nextHours > 23) {
            return;
        }
        if (nextMinutes < 0 || nextMinutes > 59) {
            return;
        }

        this._setTimeValue((nextHours * 60) + nextMinutes, target);
        this._setExposedValueFromInternal();
        this._emitValueEvent('input');
    }

    _applyTimeChanges(): void {
        this._setExposedValueFromInternal();
        this._emitValueEvent('change');
        if (this.mode === 'time' || this.mode === 'datetime') {
            this._closePopup();
        }
    }

    _selectToday(): void {
        if (this.mode === 'time') {
            const now = new Date();
            const value = (now.getHours() * 60) + now.getMinutes();
            if (this.selection === 'single') {
                this._singleTime = value;
            } else {
                this._rangeStartTime = value;
                this._rangeEndTime = value;
            }
            this._setExposedValueFromInternal();
            this._emitValueEvent('input');
            this._emitValueEvent('change');
            return;
        }
        const now = new Date();
        this._viewYear = now.getFullYear();
        this._viewMonth = now.getMonth();
        this._focusedDateIso = formatIsoDate(now);
        if (this.selection === 'range' && this.mode === 'date') {
            const normalized = normalizeDateForMode(this.mode, now);
            this._rangeStart = normalized;
            this._rangeEnd = normalized;
            this._setExposedValueFromInternal();
            this._emitValueEvent('input');
            this._emitValueEvent('change');
            this._closePopup();
            return;
        }
        if (this.mode === 'datetime' && this.selection === 'single') this._singleTime = dateToMinutes(now);
        this._commitDateSelection(now, true);
    }

    _clearValue(): void {
        this._singleDate = null;
        this._rangeStart = null;
        this._rangeEnd = null;
        this._singleTime = null;
        this._rangeStartTime = null;
        this._rangeEndTime = null;
        this.value = this.selection === 'single' ? null : { start: null, end: null };
        this._emitValueEvent('input');
        this._emitValueEvent('change');
    }

    _setExposedValueFromInternal(): void {
        const previousFlag = this._updatingFromExternal;
        this._updatingFromExternal = true;
        this.value = this._buildExternalValue();
        this._updatingFromExternal = previousFlag;
    }

    _buildExternalValue(): unknown {
        if (this.selection === 'single') {
            return this._buildExternalSingleValue();
        }
        return this._buildExternalRangeValue();
    }

    _buildExternalSingleValue(): unknown {
        if (this.mode === 'time') {
            if (this._singleTime === null) {
                return null;
            }
            if (this.valueFormat === 'date') {
                return minutesToDate(this._singleTime);
            }
            return formatIsoTime(this._singleTime);
        }

        if (!this._singleDate) {
            return null;
        }
        if (this.valueFormat === 'date') {
            return cloneDate(this._singleDate);
        }
        if (this.mode === 'date') {
            return formatIsoDate(this._singleDate);
        }
        if (this._singleTime === null) throw new Error('Missing time for datetime');
        return `${formatIsoDate(this._singleDate)}T${formatIsoTime(this._singleTime)}`;
    }

    _buildExternalRangeValue(): unknown {
        if (this.mode === 'time') {
            const startValue = this._rangeStartTime === null
                ? null
                : (this.valueFormat === 'date' ? minutesToDate(this._rangeStartTime) : formatIsoTime(this._rangeStartTime));
            const endValue = this._rangeEndTime === null
                ? null
                : (this.valueFormat === 'date' ? minutesToDate(this._rangeEndTime) : formatIsoTime(this._rangeEndTime));
            return toRangeValue(startValue, endValue, this.valueFormat);
        }

        const startValue = this._rangeStart === null
            ? null
            : (this.valueFormat === 'date'
                ? cloneDate(this._rangeStart)
                : (this.mode === 'date' ? formatIsoDate(this._rangeStart) : formatIsoDateTime(this._rangeStart)));

        const endValue = this._rangeEnd === null
            ? null
            : (this.valueFormat === 'date'
                ? cloneDate(this._rangeEnd)
                : (this.mode === 'date' ? formatIsoDate(this._rangeEnd) : formatIsoDateTime(this._rangeEnd)));

        return toRangeValue(startValue, endValue, this.valueFormat);
    }

    _emitValueEvent(eventName: 'input' | 'change'): void {
        if (this._updatingFromExternal) {
            return;
        }
        this.dispatchEvent(new CustomEvent(eventName, {
            detail: {
                value: this.value,
                mode: this.mode,
                selection: this.selection,
                valueFormat: this.valueFormat,
            },
            bubbles: true,
            composed: true,
        }));
    }

    _displayValue(): string {
        if (this.selection === 'single') {
            return this._displaySingleValue();
        }
        return this._displayRangeValue();
    }

    _displaySingleValue(): string {
        if (this.mode === 'time') {
            if (this._singleTime === null) {
                return '';
            }
            return formatIsoTime(this._singleTime);
        }
        if (!this._singleDate) {
            return '';
        }
        if (this.mode === 'date') {
            return this._singleDate.toLocaleDateString(this._effectiveLocale());
        }
        if (this._singleTime === null) throw new Error('Missing time for datetime');
        return `${this._singleDate.toLocaleDateString(this._effectiveLocale())} ${formatIsoTime(this._singleTime)}`;
    }

    _displayRangeValue(): string {
        if (this.mode === 'time') {
            const start = this._rangeStartTime === null ? '' : formatIsoTime(this._rangeStartTime);
            const end = this._rangeEndTime === null ? '' : formatIsoTime(this._rangeEndTime);
            if (!start && !end) {
                return '';
            }
            return `${start || '...'} - ${end || '...'}`;
        }

        const start = this._rangeStart ? this._rangeStart.toLocaleDateString(this._effectiveLocale()) : '';
        const end = this._rangeEnd ? this._rangeEnd.toLocaleDateString(this._effectiveLocale()) : '';
        if (!start && !end) {
            return '';
        }
        if (this._rangeStart && this._rangeEnd && compareDateOnly(this._rangeStart, this._rangeEnd) === 0) {
            return start;
        }
        return `${start || '...'} - ${end || '...'}`;
    }

    _placeholderValue(): string {
        if (this.placeholder) {
            return this.placeholder;
        }
        if (this.embedded || (typeof this.label === 'string' && this.label.trim().length > 0)) {
            return '';
        }
        if (this.selection === 'range') {
            if (this.mode === 'time') {
                return this.t('date_picker.select_time_range');
            }
            return this.t('date_picker.select_date_range');
        }
        if (this.mode === 'time') {
            return this.t('date_picker.select_time');
        }
        if (this.mode === 'datetime') {
            return this.t('date_picker.select_datetime');
        }
        return this.t('date_picker.select_date');
    }

    _rangeStatusLabel(): string {
        if (this.selection !== 'range') {
            return '';
        }
        if (!this._rangeStart) {
            return this.t('date_picker.select_start_first');
        }
        if (!this._rangeEnd) {
            return this.t('date_picker.select_end_date');
        }
        return this.t('date_picker.range_selected');
    }

    _renderCalendarSection(): TemplateResult | null {
        if (this.mode === 'time') {
            return null;
        }
        const weekLabels = this._weekdayLabels();
        const cells = this._calendarCells();
        return html`
            <div class="calendar-header">
                <div class="month-label" aria-live="polite">${this._monthLabel()}</div>
                <div class="nav-buttons">
                    <button type="button" class="icon-btn" @click=${() => this._shiftMonth(-1)} aria-label="${this.t('date_picker.prev_month')}">
                        <platform-icon name="chevron-left" size="16"></platform-icon>
                    </button>
                    <button type="button" class="icon-btn" @click=${() => this._shiftMonth(1)} aria-label="${this.t('date_picker.next_month')}">
                        <platform-icon name="chevron-right" size="16"></platform-icon>
                    </button>
                </div>
            </div>
            <div class="calendar-grid" role="grid" aria-label="${this.t('date_picker.calendar_label')}" @keydown=${(e: KeyboardEvent) => this._onGridKeyDown(e)}>
                ${weekLabels.map((label) => html`<div class="weekday">${label}</div>`)}
                ${cells.map((cell) => {
                    const classes = [
                        'day-btn',
                        !cell.inCurrentMonth ? 'muted' : '',
                        this._isToday(cell.date) ? 'today' : '',
                        this._isSelected(cell.date) ? 'selected' : '',
                        this._isInRange(cell.date) ? 'in-range' : '',
                    ].filter(Boolean).join(' ');
                    return html`
                        <button
                            type="button"
                            class=${classes}
                            data-date=${cell.iso}
                            @click=${() => this._onDayClick(cell)}
                            tabindex=${cell.iso === this._focusedDateIso ? '0' : '-1'}
                            aria-selected=${this._isSelected(cell.date) ? 'true' : 'false'}
                        >
                            ${cell.date.getDate()}
                        </button>
                    `;
                })}
            </div>
        `;
    }

    _renderTimeField(target: TimeTarget, label: string): TemplateResult {
        const value = this._targetTimeValue(target);
        const hours = value === null ? '' : String(Math.floor(value / 60));
        const minutes = value === null ? '' : String(value % 60);
        return html`
            <div class="time-layout">
                <div class="time-label">
                    ${label}
                    ${this.displayZone ? html`<span class="time-zone" title=${this.displayZone}>
                        ${formatTimeZoneName(this.displayZone, this._effectiveLocale())}
                    </span>` : nothing}
                </div>
                <div class="time-row">
                    <label class="time-field">
                        <span class="divider">${this.t('date_picker.hours_suffix')}</span>
                        <input
                            class="time-input"
                            type="number"
                            min="0"
                            max="23"
                            .value=${hours}
                            @input=${(event: Event) => this._onTimePartInput(target, 'hours', event)}
                        />
                    </label>
                    <label class="time-field">
                        <span class="divider">${this.t('date_picker.minutes_suffix')}</span>
                        <input
                            class="time-input"
                            type="number"
                            min="0"
                            max="59"
                            .value=${minutes}
                            @input=${(event: Event) => this._onTimePartInput(target, 'minutes', event)}
                        />
                    </label>
                </div>
            </div>
        `;
    }

    _renderTimeSection(): TemplateResult | null {
        if (this.mode !== 'time' && this.mode !== 'datetime') {
            return null;
        }
        if (this.selection === 'single') {
            return this._renderTimeField('single', this.t('date_picker.time_label'));
        }
        return html`
            ${this._renderTimeField('start', this.t('date_picker.start_label'))}
            ${this._renderTimeField('end', this.t('date_picker.end_label'))}
        `;
    }

    override render(): TemplateResult {
        const displayValue = this._displayValue();
        const hasLabel = typeof this.label === 'string' && this.label.trim().length > 0;
        const showTrailingIcon = !this.hideTriggerIcon && !hasLabel;
        const trigger = html`
            <button
                type="button"
                class="trigger"
                aria-label=${this.ariaLabel || (hasLabel ? this.label : this.t('date_picker.select_date'))}
                ${fieldFeedback(this.fieldFeedback)}
                @click=${this._togglePopup}
                aria-expanded=${this.open ? 'true' : 'false'}
                ?disabled=${this.disabled}
            >
                <span class="trigger-text ${displayValue ? '' : 'trigger-placeholder'}">
                    ${displayValue || this._placeholderValue()}
                </span>
                ${showTrailingIcon ? html`
                    <platform-icon name=${this.open ? 'chevron-up' : 'calendar'} size=${this.compact ? '13' : '16'}></platform-icon>
                ` : ''}
            </button>
        `;
        const popover = html`
            <platform-popover
                trigger="manual"
                role="dialog"
                placement="bottom-start"
                offset="8"
                .anchor=${this._anchor}
                ?open=${this.open}
                @popover-dismiss=${this._closePopup}
            >
                ${this._renderPopup()}
            </platform-popover>
        `;
        if (!this.embedded) {
            return html`
                <platform-field-shell
                    .label=${this.label}
                    ?editable=${!this.disabled}
                    ?disabled=${this.disabled}
                    density=${this.compact ? 'compact' : 'default'}
                >
                    ${hasLabel ? html`<platform-icon
                        slot="prefix"
                        class="leading-icon"
                        name=${this.leadingIcon || 'calendar'}
                        size=${this.compact ? '16' : '22'}
                    ></platform-icon>` : nothing}
                    ${trigger}
                </platform-field-shell>
                ${popover}
            `;
        }
        return html`
            ${trigger}
            ${popover}
        `;
    }
}

customElements.define('platform-date-picker', PlatformDatePicker);
