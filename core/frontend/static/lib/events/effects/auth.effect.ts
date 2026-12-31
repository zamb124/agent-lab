import { demoLoginTarget } from '../../utils/auth-redirect.js';
import { isInternalProductNavigationUrl } from '../../utils/native-app-shell.js';
import { fetchCurrentUser, loadSession } from './auth-session.js';
import { forgetMobileChat } from '../../utils/mobile-chat.js';
import { clearMobileDrafts } from '../../utils/mobile-drafts.js';
import { clearDeliveries } from '../../a2a/a2a-delivery.js';
import { mobileShell, openMobileLogin, prepareMobileLogin } from '../../utils/mobile-shell.js';
/**
 * Эффект auth.
 *
 * Слушает (полный набор):
 *   auth/user/load_requested              → GET  /api/auth/me                     → AUTH_USER_LOADED|_FAILED
 *   auth/user/silent_probe_requested      → GET  /api/auth/probe (+ /me при сессии)  → AUTH_USER_LOADED | AUTH_ASSUMED_ANONYMOUS
 *   auth/session/logout_requested         → POST /api/auth/logout                 → AUTH_LOGGED_OUT → редирект на корень платформы (apex)
 *   auth/company/switch_requested         → POST /api/auth/switch-company         → AUTH_COMPANY_SWITCHED
 *   auth/oauth/start_requested            → GET  /api/auth/login/<provider>       → AUTH_OAUTH_REDIRECTED
 *   auth/providers/load_requested         → GET  /api/auth/providers              → AUTH_PROVIDERS_LOADED|_FAILED
 *   auth/demo/status_requested            → GET  /api/auth/demo/status            → AUTH_DEMO_STATUS_LOADED|_FAILED
 *   auth/demo/login_requested             → POST /api/auth/login/demo             → AUTH_DEMO_LOGIN_SUCCEEDED|_FAILED
 *   auth/profile/update_requested         → PUT  /api/auth/me                     → AUTH_PROFILE_UPDATED
 *   auth/service_attrs/load_requested     → GET  /api/auth/me/attrs/<service>     → AUTH_SERVICE_ATTRS_LOADED
 *   auth/service_attrs/update_requested   → PUT  /api/auth/me/attrs/<service>     → AUTH_SERVICE_ATTRS_UPDATED
 */

import { clearDeliveredPush, forgetPushSubscription, pushSubscriptionId } from '../../pwa/push-registration.js';
import { CoreEvents } from '../contract.js';
import { httpRequest, HttpError } from '../http.js';
import { notificationPath } from '../../pwa/notification-url.js';
import { PWA_EVENTS } from './pwa.effect.js';
import { getPlatformApexOriginUrl } from '../../utils/company-url.js';
import type { PlatformEvent, EffectCtx } from '../contract.js';
import { isPlainRecord, payloadFields, stringField } from '../payload.js';

export const CoreAuthEvents = Object.freeze({
    USER_LOAD_REQUESTED:           'auth/user/load_requested',
    USER_SILENT_PROBE_REQUESTED:   'auth/user/silent_probe_requested',
    USER_SILENT_PROBE_FAILED:      'auth/user/silent_probe_failed',
    OAUTH_CANCELLED:               'auth/oauth/cancelled',
    OAUTH_START_REQUESTED:         'auth/oauth/start_requested',
    OAUTH_REDIRECTED:              'auth/oauth/redirected',
    OAUTH_FAILED:                  'auth/oauth/failed',
    PROVIDERS_LOAD_REQUESTED:      'auth/providers/load_requested',
    PROVIDERS_LOADED:              'auth/providers/loaded',
    PROVIDERS_LOAD_FAILED:         'auth/providers/load_failed',
    DEMO_STATUS_REQUESTED:         'auth/demo/status_requested',
    DEMO_STATUS_FAILED:            'auth/demo/status_failed',
    DEMO_STATUS_LOADED:            'auth/demo/status_loaded',
    DEMO_LOGIN_REQUESTED:          'auth/demo/login_requested',
    DEMO_LOGIN_SUCCEEDED:          'auth/demo/login_succeeded',
    DEMO_LOGIN_FAILED:             'auth/demo/login_failed',
    PROFILE_UPDATE_REQUESTED:      'auth/profile/update_requested',
    PROFILE_UPDATED:               'auth/profile/updated',
    PROFILE_UPDATE_FAILED:         'auth/profile/update_failed',
    SERVICE_ATTRS_LOAD_REQUESTED:  'auth/service_attrs/load_requested',
    SERVICE_ATTRS_LOADED:          'auth/service_attrs/loaded',
    SERVICE_ATTRS_LOAD_FAILED:     'auth/service_attrs/load_failed',
    SERVICE_ATTRS_UPDATE_REQUESTED:'auth/service_attrs/update_requested',
    SERVICE_ATTRS_UPDATED:         'auth/service_attrs/updated',
});

function errorMessage(err: unknown): string {
    if (err instanceof Error && err.message.length > 0) {
        return err.message;
    }
    if (isPlainRecord(err) && typeof err.message === 'string' && err.message.length > 0) {
        return err.message;
    }
    return String(err);
}

function requireAuthUrl(value: unknown, field: 'auth_url' | 'redirect_url'): string {
    const url = isPlainRecord(value) ? value[field] : undefined;
    if (typeof url !== 'string' || url.length === 0) {
        throw new Error(`no ${field}`);
    }
    return url;
}

function providerItems(value: unknown): { name: string; display_name: string; auth_url: string }[] {
    if (!isPlainRecord(value) || !Array.isArray(value.providers) || value.providers.length === 0) {
        throw new Error('empty providers list');
    }
    return value.providers.map((raw) => {
        if (!isPlainRecord(raw) || typeof raw.name !== 'string' || raw.name.length === 0) {
            throw new Error('provider item.name must be a non-empty string');
        }
        return {
            name: raw.name,
            display_name: typeof raw.display_name === 'string' ? raw.display_name : raw.name,
            auth_url: typeof raw.auth_url === 'string' ? raw.auth_url : '',
        };
    });
}

export function createAuthEffect({ baseUrl }: { baseUrl?: string }): (event: PlatformEvent, ctx: EffectCtx) => Promise<void> {
    const base = baseUrl === undefined ? '' : baseUrl;
    // Только шлюз frontend получает клиентский сертификат Сбер ID.
    const loginGateway = '/frontend';

    async function switchCompany(companyId: string, target: string | null, ctx: EffectCtx, event: PlatformEvent) {
        const meta = { causation_id: event.id, source: 'http' as const };
        const response = await httpRequest({
            method: 'POST', url: `${base}/api/auth/switch-company`, body: { company_id: companyId },
        });
        if (!isPlainRecord(response) || response.success !== true || response.company_id !== companyId
            || typeof response.subdomain !== 'string' || !response.subdomain.trim()) {
            throw new Error('auth/switch-company: invalid destination');
        }
        ctx.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, {
            company_id: companyId, subdomain: response.subdomain,
            ...(target ? { notification_path: target } : {}),
        }, meta);
    }

    async function probeHasSession(): Promise<boolean> {
        const data = await httpRequest({ method: 'GET', url: `${base}/api/auth/probe` });
        if (!isPlainRecord(data) || typeof data.authenticated !== 'boolean') {
            throw new Error('auth/probe: authenticated must be a boolean');
        }
        return data.authenticated;
    }

    return async function authEffect(event: PlatformEvent, ctx: EffectCtx): Promise<void> {
        switch (event.type) {
            case CoreAuthEvents.USER_LOAD_REQUESTED: {
                try {
                    const session = await loadSession(base, error => {
                        ctx.dispatch(PWA_EVENTS.PUSH_SUBSCRIBE_FAILED, { message: errorMessage(error) },
                            { causation_id: event.id, source: 'system' });
                    });
                    if ('redirect' in session) {
                        if (session.switchTo) {
                            try {
                                await switchCompany(session.switchTo.company, session.switchTo.path, ctx, event);
                                return;
                            } catch (error) {
                                // Membership may have been revoked while the notification was in transit.
                                if (!(error instanceof HttpError && (error.status === 403 || error.status === 404))) throw error;
                            }
                        }
                        location.replace(session.redirect);
                        return;
                    }
                    const { user } = session;
                    ctx.dispatch(CoreEvents.AUTH_USER_LOADED, { user }, { causation_id: event.id, source: 'http' });
                } catch (err) {
                    if (err instanceof HttpError && err.status === 401) {
                        ctx.dispatch(CoreEvents.AUTH_UNAUTHORIZED, { reason: 'me_returned_401' }, { causation_id: event.id, source: 'http' });
                        return;
                    }
                    ctx.dispatch(CoreEvents.AUTH_USER_FAILED, { message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.USER_SILENT_PROBE_REQUESTED: {
                // Публичная страница уже рендерится анонимом (AUTH_ASSUMED_ANONYMOUS).
                // Фоновая проба апгрейдит auth до authenticated, когда сессия валидна,
                // чтобы залогиненный пользователь видел «Dashboard» в шапке лендинга.
                try {
                    if (!(await probeHasSession())) {
                        ctx.dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null, { causation_id: event.id, source: 'http' });
                        return;
                    }
                    const user = await fetchCurrentUser(base);
                    ctx.dispatch(CoreEvents.AUTH_USER_LOADED, { user }, { causation_id: event.id, source: 'http' });
                } catch (err) {
                    if (err instanceof HttpError && err.status === 401) {
                        ctx.dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null, { causation_id: event.id, source: 'http' });
                        return;
                    }
                    ctx.dispatch(CoreAuthEvents.USER_SILENT_PROBE_FAILED, null, { causation_id: event.id, source: 'http' });
                    throw err;
                }
                return;
            }

            case CoreEvents.AUTH_LOGOUT_REQUESTED: {
                const id = pushSubscriptionId();
                await httpRequest({
                    method: 'POST', url: `${base}/api/auth/logout`,
                    headers: id ? { 'X-Push-Subscription-Id': id } : undefined,
                });
                if (mobileShell) {
                    forgetMobileChat();
                    clearMobileDrafts();
                }
                clearDeliveries();
                forgetPushSubscription();
                ctx.dispatch(CoreEvents.AUTH_LOGGED_OUT, null, { causation_id: event.id, source: 'http' });
                // Invalidate the listener's session before awaiting the native bridge.
                // A provider failure must never strand a signed-out user on a private page.
                try {
                    if (mobileShell && id) await clearDeliveredPush();
                } finally {
                    if (typeof globalThis.window !== 'undefined' && globalThis.window.location) {
                        globalThis.window.location.href = getPlatformApexOriginUrl();
                    }
                }
                return;
            }

            case CoreEvents.AUTH_COMPANY_SWITCH_REQUESTED: {
                const companyId = stringField(payloadFields(event).company_id);
                if (companyId === null) throw new Error('auth.effect: company_id required');
                const path = payloadFields(event).notification_path;
                const target = path === undefined ? null : notificationPath(path, location.origin);
                if (path !== undefined && !target) return;
                await switchCompany(companyId, target, ctx, event);
                return;
            }

            case CoreAuthEvents.OAUTH_START_REQUESTED: {
                const fields = payloadFields(event);
                const provider = stringField(fields.provider);
                const returnPath = stringField(fields.return_path);
                if (provider === null) throw new Error('auth.effect: provider required');
                const loginBase = provider === 'sber' ? loginGateway : base;
                const route = `${loginBase}/api/auth/login/${encodeURIComponent(provider)}`;
                const path = returnPath === null ? route : `${route}?return_path=${encodeURIComponent(returnPath)}`;
                try {
                    const login = mobileShell ? await prepareMobileLogin() : null;
                    const url = login ? path + (returnPath === null ? '?' : '&')
                        + new URLSearchParams({ mobile_app: login.appId, challenge: login.challenge }).toString() : path;
                    const authUrl = requireAuthUrl(await httpRequest({ method: 'GET', url }), 'auth_url');
                    if (login) {
                        const proof = await openMobileLogin(authUrl, login);
                        if (!proof) {
                            ctx.dispatch(CoreAuthEvents.OAUTH_CANCELLED, null, { causation_id: event.id, source: 'system' });
                            return;
                        }
                        const endpoint = new URL(loginBase + '/api/auth/login/mobile/complete', location.origin);
                        if (endpoint.origin !== location.origin) throw new Error('Invalid login origin');
                        const result = await httpRequest({ method: 'POST', url: endpoint.href, body: proof });
                        const target = new URL(requireAuthUrl(result, 'redirect_url'));
                        if (target.protocol !== location.protocol || !isInternalProductNavigationUrl(target)) {
                            throw new Error('Invalid login destination');
                        }
                        window.location.replace(target.href);
                        return;
                    }
                    ctx.dispatch(CoreAuthEvents.OAUTH_REDIRECTED, { provider, auth_url: authUrl }, { causation_id: event.id, source: 'http' });
                    window.location.href = authUrl;
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.OAUTH_FAILED, { provider, message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.PROVIDERS_LOAD_REQUESTED: {
                try {
                    const items = providerItems(await httpRequest({ method: 'GET', url: `${loginGateway}/api/auth/providers` }));
                    ctx.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items }, { causation_id: event.id, source: 'http' });
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.PROVIDERS_LOAD_FAILED, { message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.DEMO_STATUS_REQUESTED: {
                try {
                    const status = await httpRequest({ method: 'GET', url: `${base}/api/auth/demo/status` });
                    ctx.dispatch(CoreAuthEvents.DEMO_STATUS_LOADED, status, { causation_id: event.id, source: 'http' });
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.DEMO_STATUS_FAILED, { message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.DEMO_LOGIN_REQUESTED: {
                const fields = payloadFields(event);
                const email = stringField(fields.email);
                const password = stringField(fields.password);
                if (email === null || password === null) throw new Error('auth.effect: email and password required');
                try {
                    const dashboard = requireAuthUrl(
                        await httpRequest({ method: 'POST', url: `${base}/api/auth/login/demo`, body: { email, password } }),
                        'redirect_url',
                    );
                    const redirectUrl = mobileShell ? demoLoginTarget(new URL(window.location.href), dashboard) : dashboard;
                    ctx.dispatch(CoreAuthEvents.DEMO_LOGIN_SUCCEEDED, { redirect_url: redirectUrl }, { causation_id: event.id, source: 'http' });
                    window.location.href = redirectUrl;
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.DEMO_LOGIN_FAILED, { message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.PROFILE_UPDATE_REQUESTED: {
                const updates = payloadFields(event).updates;
                if (!isPlainRecord(updates)) throw new Error('auth.effect: updates required');
                try {
                    const r = await httpRequest({ method: 'PUT', url: `${base}/api/auth/me`, body: updates });
                    ctx.dispatch(CoreAuthEvents.PROFILE_UPDATED, { user: r }, { causation_id: event.id, source: 'http' });
                    ctx.dispatch(CoreAuthEvents.USER_LOAD_REQUESTED, null, { causation_id: event.id });
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.PROFILE_UPDATE_FAILED, { message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.SERVICE_ATTRS_LOAD_REQUESTED: {
                const service = stringField(payloadFields(event).service);
                if (service === null) throw new Error('auth.effect: service required');
                try {
                    const attrs = await httpRequest({ method: 'GET', url: `${base}/api/auth/me/attrs/${encodeURIComponent(service)}` });
                    ctx.dispatch(CoreAuthEvents.SERVICE_ATTRS_LOADED, { service, attrs }, { causation_id: event.id, source: 'http' });
                } catch (err) {
                    ctx.dispatch(CoreAuthEvents.SERVICE_ATTRS_LOAD_FAILED, { service, message: errorMessage(err) }, { causation_id: event.id, source: 'http' });
                }
                return;
            }

            case CoreAuthEvents.SERVICE_ATTRS_UPDATE_REQUESTED: {
                const fields = payloadFields(event);
                const service = stringField(fields.service);
                const attrs = fields.attrs;
                if (service === null || !isPlainRecord(attrs)) throw new Error('auth.effect: service and attrs required');
                const r = await httpRequest({ method: 'PUT', url: `${base}/api/auth/me/attrs/${encodeURIComponent(service)}`, body: attrs });
                ctx.dispatch(CoreAuthEvents.SERVICE_ATTRS_UPDATED, { service, attrs: r }, { causation_id: event.id, source: 'http' });
                return;
            }

            default:
                return;
        }
    };
}
