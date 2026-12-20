import { Temporal } from '@js-temporal/polyfill';

const RFC3339 = /^(?!0000)\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;
const DATE_ONLY = /^(?!0000)\d{4}-\d{2}-\d{2}$/;
const LOCAL_MINUTE = /^(?!0000)\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;

// PostgreSQL поддерживает более широкий диапазон лет, чем datetime в API.
const FIRST_INSTANT = Temporal.Instant.from('0001-01-01T00:00:00Z');
const LAST_INSTANT = Temporal.Instant.from('9999-12-31T23:59:59.999999Z');

function inRange(value: Temporal.Instant): boolean {
    return Temporal.Instant.compare(value, FIRST_INSTANT) >= 0 && Temporal.Instant.compare(value, LAST_INSTANT) <= 0;
}

function instant(value: string): Temporal.Instant {
    if (!RFC3339.test(value) || value.endsWith('-00:00')) throw new RangeError('Expected RFC 3339 with an offset');
    const parsed = Temporal.Instant.from(value);
    if (!inRange(parsed)) throw new RangeError('Timestamp outside UTC range');
    return parsed;
}

function namedZone(zone: string): string {
    if (!zone || /^[+-]/.test(zone)) throw new RangeError('Expected IANA time zone');
    return zone;
}

/** Приводит уже определённый момент к UTC без округления до миллисекунд. */
export function utcInstant(value: string): string {
    return instant(value).toString();
}

/** Граница Intl. Точность исходной строки в запросах не меняется. */
export function instantMilliseconds(value: string): number {
    return instant(value).epochMilliseconds;
}

/** Отсутствие часов — свойство типа DATE. Недопустимые дни не исправляются. */
export function plainDay(value: string): Temporal.PlainDate | null {
    return DATE_ONLY.test(value) ? Temporal.PlainDate.from(value) : null;
}

export function localMinute(value: string, zone: string): string {
    return instant(value).toZonedDateTimeISO(namedZone(zone)).toPlainDateTime().toString({ smallestUnit: 'minute' });
}

export function before(start: string, end: string): boolean {
    return Temporal.Instant.compare(instant(start), instant(end)) < 0;
}

export interface MinuteResolution {
    value: string | null;
    offsets: string[];
    selected?: string;
    suggestion?: string;
}

/** Ноль моментов при пропуске часа, два при повторе. Сохраняем точность при правке других полей. */
export function resolveMinute(local: string, zone: string, offset?: string, original?: string): MinuteResolution {
    const invalid = { value: null, offsets: [] };
    if (!LOCAL_MINUTE.test(local)) return invalid;
    try {
        namedZone(zone);
        const prior = original ? instant(original) : null;
        const plain = Temporal.PlainDateTime.from(local);
        const candidates = new Map<string, string>();
        let suggestion: string | undefined;
        for (const disambiguation of ['earlier', 'later'] as const) {
            const zoned = plain.toZonedDateTime(zone, { disambiguation });
            if (zoned.toPlainDateTime().equals(plain)) {
                const value = zoned.toInstant();
                if (inRange(value)) candidates.set(zoned.offset, value.toString());
            } else if (disambiguation === 'later' && inRange(zoned.toInstant())) {
                // Предложение видно только при пропуске. Сохранение требует явного выбора.
                suggestion = zoned.toPlainDateTime().toString({ smallestUnit: 'minute' });
            }
        }
        const offsets = [...candidates.keys()];
        if (offsets.length === 0) return suggestion ? { ...invalid, suggestion } : invalid;
        const unchanged = prior?.toZonedDateTimeISO(zone);
        if (unchanged && (!offset || unchanged.offset === offset)
            && unchanged.toPlainDateTime().toString({ smallestUnit: 'minute' }) === local) {
            return { value: unchanged.toInstant().toString(), offsets, selected: unchanged.offset };
        }
        const selected = offsets.length === 1 ? offsets[0] : offset;
        if (!selected || !candidates.has(selected)) return { value: null, offsets };
        return { value: candidates.get(selected) ?? null, offsets, selected };
    } catch (error) {
        if (error instanceof RangeError) return invalid;
        throw error;
    }
}

/** DATE в календаре не меняет день при просмотре из другой зоны. Конец интервала исключён. */
export function calendarDay(value: string, zone: string): string {
    return instant(value).toZonedDateTimeISO(namedZone(zone)).toPlainDate().toString();
}

export function dayBoundary(day: string, exclusiveEnd: boolean): string {
    if (!day) return '';
    return Temporal.PlainDate.from(day).add({ days: exclusiveEnd ? 1 : 0 }).toString() + 'T00:00';
}

export function lastCalendarDay(value: string, zone: string): string {
    return instant(value).subtract({ microseconds: 1 }).toZonedDateTimeISO(namedZone(zone)).toPlainDate().toString();
}

/** Перенос в сетке. У встречи сохраняется длительность, у события на весь день — число дат. */
export function moveInterval(
    start: string, end: string, zone: string, allDay: boolean, day: string, minutes?: number,
): { start: string; end: string } | null {
    try {
        const from = instant(start);
        const to = instant(end);
        if (Temporal.Instant.compare(from, to) >= 0) return null;
        const source = from.toZonedDateTimeISO(namedZone(zone));
        const target = plainDay(day);
        if (!target) return null;
        if (allDay) {
            const last = Temporal.PlainDate.from(lastCalendarDay(end, zone));
            const shifted = target.add(source.toPlainDate().until(last));
            const a = resolveMinute(dayBoundary(day, false), zone).value;
            const b = resolveMinute(dayBoundary(shifted.toString(), true), zone).value;
            return a && b ? { start: a, end: b } : null;
        }
        const original = source.toPlainTime();
        if (minutes !== undefined && (!Number.isInteger(minutes) || minutes < 0 || minutes >= 1440)) return null;
        const time = minutes === undefined ? original : original.with({
            hour: Math.floor(minutes / 60), minute: minutes % 60,
        });
        const local = target.toPlainDateTime(time);
        if (local.equals(source.toPlainDateTime())) return { start: from.toString(), end: to.toString() };
        const next = local.toZonedDateTime(zone, { disambiguation: 'reject' }).toInstant();
        const finish = next.add(from.until(to));
        return inRange(next) && inRange(finish) ? { start: next.toString(), end: finish.toString() } : null;
    } catch (error) {
        if (error instanceof RangeError) return null;
        throw error;
    }
}
