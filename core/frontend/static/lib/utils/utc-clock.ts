/** Часы клиента и целые миллисекунды протокола. Работают также в k6 без Intl. */
function checkedMilliseconds(ms: number): number {
    // Включительно от 0001-01-01 до последней миллисекунды 9999 года.
    if (!Number.isSafeInteger(ms) || ms < -62_135_596_800_000 || ms >= 253_402_300_800_000) {
        throw new RangeError('Expected integer epoch milliseconds in UTC year range 1..9999');
    }
    return ms;
}

export function utcFromMilliseconds(ms: number): string {
    return new Date(checkedMilliseconds(ms)).toISOString();
}

/** Внешний протокол передаёт целые секунды Unix строкой. */
export function unixSecondsToMilliseconds(value: unknown): number {
    if (typeof value !== 'string' || !/^(?:0|[1-9][0-9]{0,11})$/.test(value)) {
        throw new RangeError('Expected unsigned decimal Unix seconds');
    }
    return checkedMilliseconds(Number(value) * 1000);
}

export function utcNow(): string {
    return utcFromMilliseconds(Date.now());
}
