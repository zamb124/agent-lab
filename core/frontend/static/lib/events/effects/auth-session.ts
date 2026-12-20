import { launchNotification } from '../../pwa/push-registration.js';
import { mobileLauncherTarget, mobileResumeDashboard, mobileSessionRedirect } from '../../utils/auth-redirect.js';
import { buildCompanySubdomainUrl } from '../../utils/company-url.js';
import { mobileShell } from '../../utils/mobile-shell.js';
import { prepareChatStorage } from '../../utils/platform-storage.js';
import { httpRequest } from '../http.js';
import { isPlainRecord } from '../payload.js';
import type { AuthUser } from '../reducers/auth.js';

type PushFailure = (error: unknown) => void;
type SessionResult = { user: AuthUser } | { redirect: string; switchTo?: { company: string; path: string } };

interface AuthMeResponse extends Record<string, unknown> {
    user_id?: string; name?: string; email?: string; avatar_url?: string;
    company_id?: string; roles?: string[]; can_admin?: boolean;
}

function isAuthMeResponse(value: unknown): value is AuthMeResponse {
    if (!isPlainRecord(value) || typeof value.can_admin !== 'boolean') {
        return false;
    }
    for (const key of ['user_id', 'name', 'email', 'avatar_url', 'company_id'] as const) {
        const field = value[key];
        // Поля str | None сериализуются в null — это «отсутствует», не ошибка типа.
        if (field !== undefined && field !== null && typeof field !== 'string') {
            return false;
        }
    }
    if (value.roles !== undefined && (!Array.isArray(value.roles) || value.roles.some((role) => typeof role !== 'string'))) {
        return false;
    }
    return true;
}

export async function fetchCurrentUser(base: string): Promise<AuthUser> {
    const data = await httpRequest({ method: 'GET', url: `${base}/api/auth/me` });
    if (!isPlainRecord(data) || typeof data.can_admin !== 'boolean') {
        throw new Error('auth/me: can_admin must be a boolean');
    }
    if (!isAuthMeResponse(data)) {
        throw new Error('auth/me: response fields must be strings');
    }
    return {
        id: data.user_id,
        user_id: data.user_id,
        name: data.name,
        email: data.email,
        avatar_url: data.avatar_url,
        company_id: data.company_id,
        roles: Array.isArray(data.roles) ? data.roles : [],
        canAdmin: data.can_admin,
        raw: data,
    };
}

async function launchCompany(base: string, next: string, onPushFailure: PushFailure): Promise<SessionResult> {
    const data = await httpRequest({ method: 'GET', url: `${base}/api/auth/me?view=launch` });
    if (!isPlainRecord(data) || typeof data.user_id !== 'string' || !data.user_id
        || !(data.company_id === null && data.subdomain === null
            || typeof data.company_id === 'string' && data.company_id
                && typeof data.subdomain === 'string' && data.subdomain.trim())) {
        throw new Error('auth/me: invalid launch destination');
    }
    const user = { user_id: data.user_id, company_id: data.company_id ?? undefined };
    const notification = await launchNotification(user).catch((error: unknown) => {
        onPushFailure(error);
        return null;
    });
    const path = notification && notification.company === user.company_id ? notification.path : next;
    const redirect = data.subdomain ? buildCompanySubdomainUrl(data.subdomain, path) : '/select-company';
    if (notification?.company && notification.company !== user.company_id) {
        return { redirect, switchTo: { company: notification.company, path: notification.path } };
    }
    return { redirect };
}

async function resolveSession(base: string, page: URL | null, onPushFailure: PushFailure): Promise<SessionResult> {
    const entry = page && mobileLauncherTarget(page);
    if (entry) return launchCompany(base, entry, onPushFailure);
    const [user] = await Promise.all([
        fetchCurrentUser(base),
        page && mobileResumeDashboard(page) ? prepareChatStorage() : undefined,
    ]);
    const redirect = page && mobileSessionRedirect(page, user.user_id, user.company_id);
    return redirect ? { redirect } : { user };
}

// One document, one read. The ordinary auth effect owns errors, company switches
// and user state. Hand it the original result (including a rejected promise) once.
let initial: { base: string; href: string; result: Promise<SessionResult> } | undefined;

export async function resumeMobileSession(base: string): Promise<boolean> {
    if (!mobileShell) return false;
    const page = new URL(location.href);
    if (!mobileLauncherTarget(page) && !mobileResumeDashboard(page)) return false;
    const result = resolveSession(base, page, error => window.reportError(error));
    initial = { base, href: page.href, result };
    const destination = await result.catch(() => null);
    if (!destination || !('redirect' in destination) || destination.switchTo || location.href !== page.href) return false;
    location.replace(destination.redirect);
    return true;
}

export function loadSession(base: string, onPushFailure: PushFailure): Promise<SessionResult> {
    const pending = initial;
    initial = undefined;
    if (pending && pending.base === base && pending.href === location.href) return pending.result;
    return resolveSession(base, mobileShell ? new URL(location.href) : null, onPushFailure);
}
