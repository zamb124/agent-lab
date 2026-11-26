/**
 * Утилиты записи голоса через MediaRecorder.
 * Sync message-composer (голосовые сообщения).
 */

/** Захват микрофона доступен: `navigator.mediaDevices.getUserMedia` (secure context). */
export function hasGetUserMediaApi(): boolean {
    return typeof navigator !== 'undefined' && typeof navigator.mediaDevices?.getUserMedia === 'function';
}

/**
 * Safari / iOS не декодирует WebM; приоритет MP4/AAC.
 * @returns {string}
 */
export function pickVoiceMimeType(): string {
    if (typeof MediaRecorder === 'undefined') {
        return '';
    }
    const variants = [
        'audio/mp4;codecs=mp4a.40.2',
        'audio/mp4',
        'audio/webm;codecs=opus',
        'audio/webm',
        'audio/ogg;codecs=opus',
    ];
    for (const variant of variants) {
        if (MediaRecorder.isTypeSupported(variant)) {
            return variant;
        }
    }
    return '';
}
