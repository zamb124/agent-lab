/**
 * Подтверждение входа устройства через браузер — команда
 * `frontend/desktop_auth/approve_requested` (REST-зеркало `apps/frontend/api/desktop_auth.py`).
 *
 * Успех уводит браузер на loopback redirect клиента из ответа сервера
 * (`http://127.0.0.1:{callback_port}/auth/callback`): state сверяет и код
 * на ключ устройства меняет сам клиент.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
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
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/desktop_auth/approve_requested',
    restMirror: { method: 'POST', path: '/frontend/api/desktop-auth/approve' },
    onSuccess: (_ctx, result) => {
        window.location.assign(redirectUrlOf(result));
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/desktop_auth_approve': typeof desktopAuthApproveOp;
    }
}
