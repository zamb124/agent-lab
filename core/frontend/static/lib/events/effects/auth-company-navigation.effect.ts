/**
 * После смены активной компании (AUTH_COMPANY_SWITCHED) — редирект на company subdomain.
 *
 * Реакция перенесена из platform-user / service-switcher-sheet: лист bottom-sheet
 * снимается с DOM при закрытии и отписывается от bus до завершения HTTP switch-company,
 * из-за чего навигация не срабатывала.
 */

import { CoreEvents } from '../contract.js';
import type { PlatformEvent, EffectCtx } from '../contract.js';
import { payloadFields, stringField } from '../payload.js';
import { mobileChatEntry } from '../../utils/mobile-chat.js';
import { mobileShell } from '../../utils/mobile-shell.js';
import { buildCompanySubdomainUrl, companyReturnPath } from '../../utils/company-url.js';
import { platformStorageKey } from '../../utils/storage-keys.js';
import { storageSet } from '../../utils/platform-storage.js';

export const COMPANY_SWITCH_STORAGE_KEY = platformStorageKey('core', 'company_switch');

/** A session and its query string belong to the company that opened them. */
export function companySwitchRoute(page: URL, notification: string | null, mobile: boolean) {
    if (notification) return { path: notification, replace: true };
    const destination = companyReturnPath(page);
    if (destination) return { path: destination, replace: true };
    const { pathname, search, hash } = page;
    if (pathname === '/flows' || pathname.startsWith('/flows/')) {
        return { path: mobile ? mobileChatEntry : '/flows/', replace: true };
    }
    const picker = pathname === '/select-company' || pathname.startsWith('/select-company/');
    return { path: picker ? '/dashboard' : pathname + search + hash, replace: false };
}

export function createAuthCompanyNavigationEffect(): (event: PlatformEvent, ctx: EffectCtx) => Promise<void> {
    return async function authCompanyNavigationEffect(event: PlatformEvent, ctx: EffectCtx): Promise<void> {
        if (event.type !== CoreEvents.AUTH_COMPANY_SWITCHED) return;

        const companyId = stringField(payloadFields(event).company_id);
        if (companyId === null) return;

        const subdomain = stringField(payloadFields(event).subdomain)?.trim();
        if (typeof globalThis.window === 'undefined' || !globalThis.window.location) return;

        if (!subdomain) {
            ctx.dispatch(
                CoreEvents.UI_TOAST_SHOW,
                {
                    type: 'error',
                    i18n_key: 'platform:company.subdomain_missing',
                    i18n_vars: null,
                    duration: 4000,
                },
                { causation_id: event.id, source: 'local' },
            );
            return;
        }

        ctx.dispatch(
            CoreEvents.UI_TOAST_SHOW,
            {
                type: 'success',
                i18n_key: 'platform:company.switched',
                i18n_vars: null,
                duration: 2000,
            },
            { causation_id: event.id, source: 'local' },
        );

        const payload = `${Date.now()}|${companyId}|${subdomain}`;
        storageSet(COMPANY_SWITCH_STORAGE_KEY, payload);

        const notification = stringField(payloadFields(event).notification_path);
        const route = companySwitchRoute(new URL(window.location.href), notification, Boolean(mobileShell));
        const targetUrl = buildCompanySubdomainUrl(subdomain, route.path);
        if (route.replace) {
            window.location.replace(targetUrl);
        } else if (targetUrl !== window.location.href) {
            window.location.href = targetUrl;
        } else {
            window.location.reload();
        }
    };
}
