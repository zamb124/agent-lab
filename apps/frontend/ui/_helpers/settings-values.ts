export function displayText(value: unknown): string {
    if (value === undefined || value === null || value === false || value === 0 || value === '') return '';
    if (typeof value === 'number' && !Number.isFinite(value)) return '';
    return String(value);
}

export function missingAsNull(value: unknown): unknown {
    if (value === undefined || value === null || value === false || value === 0 || value === '') return null;
    if (typeof value === 'number' && !Number.isFinite(value)) return null;
    return value;
}

export function arrayField(value: unknown, label: string): unknown[] {
    if (value === undefined || value === null) return [];
    if (!Array.isArray(value)) throw new Error(`${label} must be an array`);
    return value;
}
