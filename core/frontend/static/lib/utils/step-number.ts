/** Preserve precision when the user types more digits than the step. */
function decimalPlaces(value: number): number {
    const raw = String(value);
    const exp = raw.indexOf('e');
    const point = raw.indexOf('.');
    const digits = exp === -1 ? raw.length : exp;
    const fraction = point === -1 ? 0 : digits - point - 1;
    return exp === -1 ? fraction : Math.max(0, fraction - Number(raw.slice(exp + 1)));
}

export function stepNumber(current: number, step: number, direction: -1 | 1): number {
    const precision = Math.min(100, Math.max(decimalPlaces(step), decimalPlaces(current)));
    return Number((current + direction * step).toFixed(precision));
}
