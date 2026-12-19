/**
 * Подтверждение устройства идёт по HTTP в рамках сессии входа.
 * Оно не зависит от подключения к персональному каналу компании.
 *
 * Успех уводит браузер на loopback redirect клиента из ответа сервера
 * (`http://127.0.0.1:{callback_port}/auth/callback`): state сверяет и код
 * на ключ устройства меняет сам клиент.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import { httpRequest, HttpError } from '@platform/lib/events/http.js';
import { formatPlatformError } from '@platform/lib/utils/platform-error-message.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function redirectUrlOf(result: unknown): string {
    if (!isPlainRecord(result)) {
        throw new Error('frontend/desktop_auth_approve: result.redirect_url required');
    }
    const redirectUrl = result.redirect_url;
    if (typeof redirectUrl !== 'string' || redirectUrl.length === 0) {
        throw new Error('frontend/desktop_auth_approve: result.redirect_url required');
    }
    return redirectUrl;
}

export const desktopAuthApproveOp = createAsyncOp({
    name: 'frontend/desktop_auth_approve',
    silent: true,
    transport: 'http',
    restMirror: { method: 'POST', path: '/frontend/api/desktop-auth/approve' },
    request: async ({ payload }) => {
        try {
            return await httpRequest({
                method: 'POST',
                url: '/frontend/api/desktop-auth/approve',
                body: payload,
                signal: AbortSignal.timeout(30_000),
            });
        } catch (error) {
            if (error instanceof TypeError || (error instanceof DOMException && error.name === 'TimeoutError')) {
                throw new HttpError(formatPlatformError('unavailable'), 0, null);
            }
            throw error;
        }
    },
    onSuccess: (_ctx, result) => {
        window.location.assign(redirectUrlOf(result));
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/desktop_auth_approve': typeof desktopAuthApproveOp;
    }
}
