import days from '../../../fixtures/calendar_days.json';
import examples from '../../../fixtures/instant_wire.json';
import samples from '../../../fixtures/local_minutes.json';
import { describe, expect, it } from 'vitest';
import { before, isCalendarDay, calendarDay, calendarInterval, dayBoundary, dayLimitUTC, lastCalendarDay, localMinute, moveInterval, parseDateInputLocal, readInstantMilliseconds, requireUtcInstant, resolveMinute, utcInstant, utcNow } from '../../../../core/frontend/static/lib/utils/instant.js';

describe('calendar instants', () => {
    it('accepts only real calendar days and rejects implicit times', () => {
        expect(isCalendarDay('2028-02-29')).toBe(true);
        for (const value of ['2026-02-29', '0000-01-01', '2026-04-31', '20260201', '2026-02-01T00:00:00Z', null, 0]) {
            expect(isCalendarDay(value)).toBe(false);
        }
    });

    it('accepts only UTC wire strings and preserves the server precision', () => {
        const value = '2026-10-25T01:30:00.123450Z';
        expect(requireUtcInstant(value)).toBe(value);
        for (const invalid of [
            undefined, null, 0, '', '2026-02-29T00:00:00Z', value.slice(0, -1),
            ...['+00:00', '+03:00', '-00:00', '0Z'].map(suffix => value.slice(0, -1) + suffix),
        ]) expect(() => requireUtcInstant(invalid)).toThrow(RangeError);
    });

    it('bounds client-originated UTC events by the local clock', () => {
        const start = Date.now();
        const value = readInstantMilliseconds(requireUtcInstant(utcNow()));
        expect(value).toBeGreaterThanOrEqual(start);
        expect(value).toBeLessThanOrEqual(Date.now());
    });

    const zone = 'Europe/Berlin';
    const fold = '2026-10-25T02:30';
    it('sends the independent zone offsets of two occurrences of the same minute', () => {
        const start = '2026-10-25T00:30:00Z';
        const end = '2026-10-25T01:30:00Z';
        expect(calendarInterval(start, end, zone)).toEqual({
            start_at: start, end_at: end, timezone: zone, zone_offsets_seconds: [7200, 3600],
        });
    });
    it('requires an explicit occurrence and preserves both instants', () => {
        expect(resolveMinute(fold, zone)).toEqual({ value: null, offsets: ['+02:00', '+01:00'] });
        expect(resolveMinute(fold, zone, '+02:00').value).toBe('2026-10-25T00:30:00Z');
        expect(resolveMinute(fold, zone, '+01:00').value).toBe('2026-10-25T01:30:00Z');
        expect(resolveMinute(fold, zone, '+03:00').value).toBeNull();
    });
    it('retains hidden seconds and microseconds when only the title changes', () => {
        const original = '2026-10-25T02:30:59.123456+01:00';
        expect(localMinute(original, zone)).toBe(fold);
        expect(resolveMinute(fold, zone, undefined, original).value).toBe('2026-10-25T01:30:59.123456Z');
        expect(resolveMinute(fold, zone, '+02:00', original).value).toBe('2026-10-25T00:30:00Z');
        expect(before('2026-10-25T01:30:59.123455Z', original)).toBe(true);
    });
    it.each(samples)('resolves $minute in $zone independently of browser settings', ({ zone, minute, instants }) => {
        const { value, offsets } = resolveMinute(minute, zone);
        expect(value).toBe(instants.length === 1 ? instants[0] : null);
        expect(offsets.map(offset => resolveMinute(minute, zone, offset).value)).toEqual(instants);
        for (const wire of instants) expect(localMinute(wire, zone)).toBe(minute);
    });
    it.each([
        ['Europe/Berlin', '2026-03-29T02:30', '2026-03-29T03:30'],
        ['Australia/Lord_Howe', '2026-10-04T02:15', '2026-10-04T02:45'],
        ['Pacific/Apia', '2011-12-30T12:00', '2011-12-31T12:00'],
    ])('only suggests a valid replacement in %s, never commits it', (zone, input, suggestion) => {
        expect(resolveMinute(input, zone)).toEqual({ value: null, offsets: [], suggestion });
        expect(resolveMinute(suggestion, zone).value).toMatch(/Z$/);
    });

    it('rejects an invalid zone or calendar date', () => {
        expect(resolveMinute(fold, 'Mars/Base').value).toBeNull();
        expect(resolveMinute('2026-02-29T10:15', zone).value).toBeNull();
    });
    it.each(examples.valid)('normalizes %s for the API', (wire, expected) => {
        expect(utcInstant(wire)).toBe(expected);
    });
    it.each(examples.invalid)('rejects invalid wire value %s', (wire) => {
        expect(() => utcInstant(wire)).toThrow(RangeError);
        expect(() => localMinute(wire, zone)).toThrow(RangeError);
    });
});

describe('calendar date ranges', () => {
    const berlin = 'Europe/Berlin';
    it.each(days)('uses the first instant of $day in $zone', ({ day, zone, start, end, offsets }) => {
        expect(dayBoundary(day, zone, false).value).toBe(start);
        expect(dayBoundary(day, zone, true).value).toBe(end);
        if (start === null) return;
        if (!end) throw new Error('Missing exclusive end');
        expect(calendarInterval(start, end, zone).zone_offsets_seconds).toEqual(offsets);
        expect(lastCalendarDay(end, zone)).toBe(day);
        expect(dayLimitUTC(day, zone, 'first')).toBe(start);
        expect(moveInterval(start, end, zone, true, day)).toEqual({ start, end });
    });
    it('keeps a one-day event as one date even across a 23 or 25 hour day', () => {
        const spring = '2026-03-29';
        const start = dayBoundary(spring, berlin, false).value;
        const end = dayBoundary(spring, berlin, true).value;
        if (!start || !end) throw new Error('Expected both boundaries');
        expect(start).toBe('2026-03-28T23:00:00Z');
        expect(end).toBe('2026-03-29T22:00:00Z');
        expect(calendarDay(start, berlin)).toBe(spring);
        expect(lastCalendarDay(end, berlin)).toBe(spring);
        expect(moveInterval(start, end, berlin, true, '2026-10-25')).toEqual({
            start: '2026-10-24T22:00:00Z', end: '2026-10-25T23:00:00Z',
        });
    });
    it('does not roll a drag into the next hour or discard fractional seconds', () => {
        const a = '2026-03-28T01:30:01.123456Z';
        const b = '2026-03-28T01:35:01.123457Z';
        expect(moveInterval(a, b, berlin, false, '2026-03-29')).toBeNull();
        expect(moveInterval(a, b, berlin, false, '2026-10-25', 150)).toBeNull();
        expect(moveInterval(a, b, berlin, false, '2026-03-30')).toEqual({
            start: '2026-03-30T00:30:01.123456Z', end: '2026-03-30T00:35:01.123457Z',
        });
        expect(moveInterval(a, b, berlin, false, '2026-03-30', 181)).toEqual({
            start: '2026-03-30T01:01:01.123456Z', end: '2026-03-30T01:06:01.123457Z',
        });
        for (const minute of [-1, 1440, 0.5, NaN]) {
            expect(moveInterval(a, b, berlin, false, '2026-03-30', minute)).toBeNull();
        }
        expect(moveInterval(b, a, berlin, false, '2026-03-30')).toBeNull();
        expect(moveInterval(a, a, berlin, true, '2026-03-30')).toBeNull();
        expect(moveInterval(a, b, '+01:00', false, '2026-03-30')).toBeNull();
        expect(moveInterval(a, b, berlin, false, '2026-02-29')).toBeNull();
    });
    it('retains the selected occurrence on a drop in the same cell', () => {
        const start = '2026-10-25T01:30:01Z';
        const end = '2026-10-25T02:01:02Z';
        expect(moveInterval(start, end, berlin, false, '2026-10-25', 150)).toEqual({ start, end });
    });
});

describe('instant boundaries', () => {
    it('rejects implicit browser parsing and keeps pre-epoch milliseconds', () => {
        for (const input of [undefined, null, false, 0, '0', '2026-10-25', '2026-10-25T02:30:00',
            '2026-10-25T02:30:00-00:00', '2026-02-29T00:00:00Z', '2026-10-25T02:30:00.1234567Z']) {
            expect(readInstantMilliseconds(input)).toBeNull();
        }
        expect(readInstantMilliseconds('1969-12-31T23:59:59.999999Z')).toBe(-1);
        expect(readInstantMilliseconds('1970-01-01T05:45:00+05:45')).toBe(0);
    });

    it('orders delivery and updates within a single millisecond', () => {
        const first = '2026-10-25T02:30:00.123455+02:00';
        const next = '2026-10-25T00:30:00.123456Z';
        expect(before(first, next)).toBe(true);
        expect(before(next, first)).toBe(false);
        expect(before(first, '2026-10-25T00:30:00.123455Z')).toBe(false);
    });
});

describe('inclusive UTC day filter', () => {
    it.each([
        ['2026-03-29', 'Europe/Berlin', '2026-03-28T23:00:00Z', '2026-03-29T21:59:59.999999Z'],
        ['2026-10-25', 'Europe/Berlin', '2026-10-24T22:00:00Z', '2026-10-25T22:59:59.999999Z'],
        ['2026-12-20', 'Asia/Kathmandu', '2026-12-19T18:15:00Z', '2026-12-20T18:14:59.999999Z'],
        ['2018-11-04', 'America/Sao_Paulo', '2018-11-04T03:00:00Z', '2018-11-05T01:59:59.999999Z'],
    ])('includes the final microsecond of %s in %s', (day, zone, start, end) => {
        expect(dayLimitUTC(day, zone, 'first')).toBe(start);
        expect(dayLimitUTC(day, zone, 'last')).toBe(end);
    });
    it('never shifts a missing day', () => {
        expect(() => dayLimitUTC('2011-12-30', 'Pacific/Apia', 'first')).toThrow(RangeError);
        expect(() => dayLimitUTC('2026-02-29', 'UTC', 'last')).toThrow(RangeError);
    });
});

describe('calendar grid', () => {
    it('keeps local coordinates even for years below 100 and rejects normalized dates', () => {
        for (const year of [1, 99, 2026]) {
            const date = parseDateInputLocal(String(year).padStart(4, '0') + '-01-01');
            expect([date.getFullYear(), date.getMonth(), date.getDate()]).toEqual([year, 0, 1]);
        }
        for (const bad of ['0000-01-01', '2026-02-29', '2026-01-01T00:00:00Z', '2026-01-01T00:00']) {
            expect(() => parseDateInputLocal(bad)).toThrow(RangeError);
        }
    });
});
