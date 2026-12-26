import type { AuthState } from '../events/reducers/auth.js';
import type { CompanyRecord } from '../events/reducers/companies.js';

function text(value: unknown): string {
    return typeof value === 'string' ? value.trim() : '';
}

export function accountCompanyId({ activeCompanyId, user }: AuthState): string | null {
    return activeCompanyId || text(user?.raw?.active_company_id) || text(user?.raw?.company_id) || user?.company_id || null;
}

export function accountProfile(auth: AuthState, companies: readonly CompanyRecord[]) {
    const currentCompanyId = accountCompanyId(auth);
    const company = currentCompanyId ? companies.find(c => c.company_id === currentCompanyId) : undefined;
    const user = auth.user;
    const raw = user?.raw;
    const name = text(user?.name) || text(raw?.name) || [text(raw?.first_name), text(raw?.last_name)].filter(Boolean).join(' ');
    return {
        currentCompanyId,
        companyName: text(company?.name),
        canCreateCompany: Array.isArray(company?.role) && company.role.includes('owner'),
        avatar: { user_id: profileUserId(auth), avatar_url: text(raw?.avatar_url), name },
        name,
        email: Array.isArray(raw?.emails) ? text(raw.emails[0]) : '',
    };
}

export function profileUserId({ user }: AuthState): string {
    return text(user?.raw?.user_id) || text(user?.id);
}
