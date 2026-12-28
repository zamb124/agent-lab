import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

describe('Service Worker при входе', () => {
    const location = new URL('https://platform.test/sw.js');
    let worker: EventTarget;

    beforeEach(async () => {
        worker = Object.assign(new EventTarget(), { location });
        vi.stubGlobal('self', worker);
        vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
        await import('@platform/lib/pwa/sw.js');
    });

    afterEach(() => {
        vi.unstubAllGlobals();
        vi.resetModules();
    });

    function dispatchFetch(path: string) {
        const request = new Request(new URL(path, location), { headers: { Accept: 'text/html' } });
        const respondWith = vi.fn();
        worker.dispatchEvent(Object.assign(new Event('fetch'), { request, respondWith }));
        return respondWith;
    }

    it.each([
        '/auth/callback/yandex?code=once&state=login',
        '/auth/callback/google?code=once&state=login',
        '/desktop-auth?client=desktop&challenge=test&state=login',
    ])('оставляет переход браузеру и не повторяет запрос %s', path => {
        expect(dispatchFetch(path)).not.toHaveBeenCalled();
        expect(fetch).not.toHaveBeenCalled();
    });

    it('по-прежнему отправляет запрос сессии через сеть', () => {
        expect(dispatchFetch('/frontend/api/auth/me')).toHaveBeenCalledOnce();
        expect(fetch).toHaveBeenCalledOnce();
    });
});
