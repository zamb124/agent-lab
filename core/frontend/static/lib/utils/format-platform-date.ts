/**
 * Форматирование дат и времени с учётом активной локали.
 *
 * Локаль передаётся аргументом (компонент берёт её через
 * `this.select((s) => s.i18n.locale).value`); жёсткий хардкод `'ru-RU'` запрещён.
 */

import { calendarDay, dateAt, instantMilliseconds, plainDay } from './instant.js';

const _SUPPORTED_LOCALES = Object.freeze(new Set(['ru', 'en']));

function _resolveLocale(locale: string): string {
    if (typeof locale !== 'string' || locale.length === 0) {
        throw new Error('format-platform-date: locale must be non-empty string');
    }
    const lc = locale.toLowerCase();
    if (!_SUPPORTED_LOCALES.has(lc)) {
        throw new Error(`format-platform-date: locale "${locale}" not supported (expected ru|en)`);
    }
    return lc === 'ru' ? 'ru-RU' : 'en-US';
}


const SHORT_DATE: Intl.DateTimeFormatOptions = { day: '2-digit', month: '2-digit', year: 'numeric' };
const SHORT_TIME: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit' };

export function browserTimeZone(): string {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** Localized zone name without assuming a UTC offset before the user chooses a day. */
export function formatTimeZoneName(zone: string, locale: string): string {
    const language = _resolveLocale(locale);
    if (zone === 'UTC') return zone;
    // Chromium's abbreviated Russian names may use the English city (e.g. Moscow).
    const russian = language === 'ru-RU';
    const parts = new Intl.DateTimeFormat(language, {
        timeZone: zone, timeZoneName: russian ? 'longGeneric' : 'shortGeneric',
    }).formatToParts();
    const name = parts.find(part => part.type === 'timeZoneName');
    if (!name) throw new RangeError('Missing time zone name');
    return russian ? name.value.replace(/, стандартное время$/u, '') : name.value;
}

/** Один снимок местной даты для всей операции, включая дни перехода часов. */
export function calendarToday(zone = browserTimeZone(), now = Date.now()) {
    return dateAt(now, zone);
}

function display(
    input: unknown, locale: string, options: Intl.DateTimeFormatOptions, dateAllowed: boolean,
): string {
    const language = _resolveLocale(locale);
    let millis: number;
    if (typeof input === 'string') {
        try {
            const day = dateAllowed ? plainDay(input) : null;
            if (day) {
                // DATE не участвует в проекции момента в зону просмотра.
                const { timeZone: _zone, ...calendarOptions } = options;
                return day.toLocaleString(language, calendarOptions);
            }
            millis = instantMilliseconds(input);
        } catch (error) {
            if (error instanceof RangeError) return '—';
            throw error;
        }
    } else if (input instanceof Date) {
        millis = input.getTime();
    } else if (typeof input === 'number') {
        millis = input;
    } else {
        return '—';
    }
    if (!Number.isSafeInteger(millis) || Math.abs(millis) > 8.64e15) return '—';
    return new Intl.DateTimeFormat(language, {
        ...options, timeZone: options.timeZone ?? browserTimeZone(),
    }).format(millis);
}

export function formatPlatformDate(
    input: unknown, locale: string, options: Intl.DateTimeFormatOptions = SHORT_DATE,
): string {
    return display(input, locale, options, true);
}

export function formatPlatformDateTime(input: unknown, locale: string, timeZone = browserTimeZone()): string {
    return display(input, locale, { ...SHORT_DATE, ...SHORT_TIME, timeZone }, false);
}

export function formatPlatformTime(input: unknown, locale: string, timeZone = browserTimeZone()): string {
    return display(input, locale, { ...SHORT_TIME, timeZone }, false);
}

export function normalizeIsoDateForField(value: string | null | undefined, zone = browserTimeZone()): string {
    if (value === null || value === undefined || value === '') return '';
    return plainDay(value)?.toString() ?? calendarDay(value, zone);
}
