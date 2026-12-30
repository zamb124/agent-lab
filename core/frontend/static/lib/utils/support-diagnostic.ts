/** Код для ручной передачи. Текст исключения, параметры и адреса никогда не копируются. */
export function supportDiagnostic(value: unknown): string | null {
    if (typeof value !== 'string' || /^(?:0|-)+$/.test(value)) return null;
    return /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(value) ? value : null;
}

export function errorFeedback(key: string | null | undefined, error: {
    message: string; trace_id?: string | null; request_id?: string | null;
}) {
    const diagnostic = supportDiagnostic(error.trace_id) ?? supportDiagnostic(error.request_id);
    return {
        type: 'error', i18n_key: key, i18n_vars: {detail: error.message},
        ...(diagnostic ? {diagnostic, duration: 15000} : {}),
    };
}
