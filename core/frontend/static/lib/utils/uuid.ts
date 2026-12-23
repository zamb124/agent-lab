/**
 * UUID v4 через getRandomValues: ``crypto.randomUUID`` есть только в secure context,
 * а локальный стенд и E2E ходят по HTTP company-host.
 */
function uuidByte(bytes: Uint8Array, index: number): number {
    const value = bytes[index];
    if (value === undefined) {
        throw new Error('uuid byte missing');
    }
    return value;
}

export function randomUuid(): string {
    if (!globalThis.crypto || typeof globalThis.crypto.getRandomValues !== 'function') {
        throw new Error('crypto.getRandomValues is required');
    }
    const bytes = new Uint8Array(16);
    globalThis.crypto.getRandomValues(bytes);
    bytes[6] = (uuidByte(bytes, 6) & 0x0f) | 0x40;
    bytes[8] = (uuidByte(bytes, 8) & 0x3f) | 0x80;
    const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
