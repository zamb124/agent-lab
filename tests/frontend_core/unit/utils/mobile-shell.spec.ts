import { afterEach, describe, expect, it, vi } from 'vitest';
import { mobileLoginTicket } from '@platform/lib/utils/mobile-shell.js';

describe('mobile login callback', () => {
    const ticket = 'b_-'.repeat(14) + 'w';
    const ids = ['io.linnex.app', 'io.linnex.agents.app'];
    for (const app of ids) {
        it('binds a single ticket to ' + app, () => {
            const callback = app + '://login?ticket=' + ticket;
            expect(mobileLoginTicket(app, callback)).toBe(ticket);
            for (const id of ids.filter(id => id !== app)) {
                expect(() => mobileLoginTicket(id, callback)).toThrow();
            }
            for (const bad of [callback + '#', callback + '&ticket=' + ticket, callback.slice(0, -1),
                callback.replace('://login?', '://login.example?'), callback.replace('://login?', '://login/?')]) {
                expect(() => mobileLoginTicket(app, bad)).toThrow();
            }
        });
    }
});

describe('Aurora WebView without Capacitor', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.resetModules();
    });

    async function launch(key: string, url = 'https://team.linnex.io/login') {
        vi.resetModules();
        const target = new EventTarget();
        const assign = vi.fn();
        const location = Object.assign(new URL(url), { assign });
        const navigator = { userAgent: 'Mozilla/5.0 Linnex/1 LinnexProduct/' + key + ' LinnexAurora/1' };
        vi.stubGlobal('location', location);
        vi.stubGlobal('window', Object.assign(target, { navigator, location }));
        return { target, assign, ...await import('@platform/lib/utils/mobile-shell.js') };
    }

    it.each(['linnex', 'agents'])('uses the catalog identity and checks the callback for %s', async key => {
        const app = await launch(key);
        const login = await app.prepareMobileLogin();
        expect(login.appId).toBe(key === 'linnex' ? 'io.linnex.app' : 'io.linnex.agents.app');
        const url = 'https://provider.test/login?return=%2F';
        const attempt = app.openMobileLogin(url, login);
        expect(app.assign).toHaveBeenCalledWith('linnex-auth:' + encodeURIComponent(url));
        const ticket = 'a'.repeat(43);
        app.target.dispatchEvent(new CustomEvent('linnex-login', { detail: login.appId + '://login?ticket=' + ticket }));
        await expect(attempt).resolves.toEqual({ ticket, verifier: login.verifier });
        expect(app.mobileShell?.timerRegistration).toBeUndefined();
        await expect(app.openMobileLogin('http://provider.test/login', login)).rejects.toThrow();
        const interrupted = app.openMobileLogin(url, login);
        app.target.dispatchEvent(new Event('pagehide'));
        await expect(interrupted).resolves.toBeNull();
    });

    it('rejects unknown products, credentials, non-HTTPS and lookalike domains', async () => {
        expect((await launch('unknown')).mobileShell).toBeNull();
        for (const url of ['https://linnex.io.example.org', 'https://user@linnex.io', 'http://linnex.io']) {
            expect((await launch('linnex', url)).mobileShell).toBeNull();
        }
    });
});
