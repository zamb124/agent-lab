/**
 * Payload подтверждения входа из query страницы /desktop-auth.
 *
 * Ссылку строит клиент устройства; без любого из параметров подтверждать нечего —
 * `null` ведёт страницу в состояние ошибки ссылки, значения не подставляются.
 */

/** Payload команды `frontend/desktop_auth/approve_requested`. */
export interface DesktopAuthApproveRequest {
    code_challenge: string;
    handoff_state: string;
    callback_port: number;
    device_name: string;
}

const PORT_DIGITS = /^\d{1,5}$/;

function requiredParam(params: URLSearchParams, name: string): string | null {
    const value = params.get(name);
    return value === null || value === '' ? null : value;
}

export function desktopAuthApproveRequest(search: string): DesktopAuthApproveRequest | null {
    const params = new URLSearchParams(search);
    const challenge = requiredParam(params, 'challenge');
    const state = requiredParam(params, 'state');
    const port = requiredParam(params, 'callback_port');
    const deviceName = requiredParam(params, 'device_name');
    if (challenge === null || state === null || port === null || deviceName === null) {
        return null;
    }
    if (!PORT_DIGITS.test(port)) {
        return null;
    }
    const callbackPort = Number(port);
    if (callbackPort < 1 || callbackPort > 65535) {
        return null;
    }
    return {
        code_challenge: challenge,
        handoff_state: state,
        callback_port: callbackPort,
        device_name: deviceName,
    };
}
