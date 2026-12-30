/**
 * Согласовано с core.utils.domain.extract_subdomain / extract_base_domain.
 * Используется, чтобы не держать консоль и сервисы на apex без субдомена компании.
 */

import { isPlainRecord } from '../events/payload.js';
import { extractBaseDomainFromHostname } from './platform-brand.js';
import {
    getCompanyHostContext,
    buildCompanySubdomainUrl,
} from './company-url.js';

/**
 * @param {string} hostname
 * @returns {string | null} субдомен или null (apex / www / bare dev host)
 */
export function extractSubdomainFromHostname(hostname: string): string | null {
    if (typeof hostname !== 'string' || hostname.length === 0) {
        throw new Error('extractSubdomainFromHostname: hostname required');
    }
    const h = hostname.toLowerCase();
    const base = extractBaseDomainFromHostname(h);
    if (h === base || h === `www.${base}`) {
        return null;
    }
    if (h.endsWith(`.${base}`)) {
        const sub = h.slice(0, h.length - (`.${base}`).length);
        if (sub.length > 0) {
            return sub;
        }
    }
    return null;
}

/**
 * @param {object} user
 * @param {ReadonlyArray<{ company_id: string, subdomain?: string }>} companiesList
 * @returns {string | null}
 */
export interface CompanyListEntry {
    company_id: string;
    subdomain?: string;
}

export function companyListEntries(companies: readonly unknown[]): CompanyListEntry[] {
    return companies.map(company => {
        if (!isPlainRecord(company) || typeof company.company_id !== 'string' || !company.company_id) {
            throw new Error('companyListEntries: company_id required');
        }
        const entry: CompanyListEntry = { company_id: company.company_id };
        if (typeof company.subdomain === 'string' && company.subdomain) entry.subdomain = company.subdomain;
        return entry;
    });
}

export interface CompanyHostUser {
    company_id?: string | undefined;
    raw?: { company_id?: string | undefined } | undefined;
}

export function resolveActiveCompanySubdomain(
    user: CompanyHostUser | null | undefined,
    companiesList: ReadonlyArray<CompanyListEntry>,
): string | null {
    if (!user) {
        return null;
    }
    if (!Array.isArray(companiesList)) {
        throw new Error('resolveActiveCompanySubdomain: companiesList must be an array');
    }
    let activeId;
    if (typeof user.company_id === 'string' && user.company_id.length > 0) {
        activeId = user.company_id;
    } else if (user.raw && typeof user.raw.company_id === 'string' && user.raw.company_id.length > 0) {
        activeId = user.raw.company_id;
    } else {
        return null;
    }
    const entry = companiesList.find((c) => c.company_id === activeId);
    if (!entry) {
        return null;
    }
    if (typeof entry.subdomain === 'string' && entry.subdomain.length > 0) {
        return entry.subdomain;
    }
    return null;
}

/**
 * URL на «оболочку» (тот же baseDomain), без субдомена — для /select-company.
 *
 * @param {string} path
 * @returns {string}
 */
export function buildShellOriginPathUrl(path: string): string {
    const ctx = getCompanyHostContext();
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    return `${ctx.protocol}://${ctx.baseDomain}${ctx.portSuffix}${normalizedPath}`;
}

export function companySelectionUrl(path: string) {
    return buildShellOriginPathUrl('/select-company?' + new URLSearchParams({return_path: path}));
}

/**
 * @param {string | null} hostSubdomain
 * @param {string} activeCompanySubdomain
 * @returns {boolean}
 */
function _companySubdomainMatchesHost(hostSubdomain: string | null, activeCompanySubdomain: string): boolean {
    const want = String(activeCompanySubdomain).trim().toLowerCase();
    if (want.length === 0) {
        return false;
    }
    if (hostSubdomain === null) {
        return false;
    }
    return String(hostSubdomain).trim().toLowerCase() === want;
}

/**
 * @param {{ status: string, user: object | null }} auth
 * @param {ReadonlyArray<{ company_id: string, subdomain?: string }>} companiesList
 * @param {boolean} companiesLoading
 * @param {{ loadCompanies: () => void }} [handlers]
 * @param {string} [pathForCompanySubdomain] при наличии субдомена: перейти на этот path (например `/dashboard`), иначе берётся текущий path
 * @returns {'ok' | 'wait' | 'replaced' | 'replaced_select'}
 */
export interface CompanyHostAuth {
    status: string;
    user: CompanyHostUser | null;
}

export function applyCompanyHostRedirectIfNeeded(
    auth: CompanyHostAuth | null | undefined,
    companiesList: ReadonlyArray<CompanyListEntry>,
    companiesLoading: boolean,
    handlers?: { loadCompanies: () => void },
    pathForCompanySubdomain?: string,
): 'ok' | 'wait' | 'replaced' | 'replaced_select' {
    if (auth == null) {
        return 'ok';
    }
    if (auth.status !== 'authenticated') {
        return 'ok';
    }
    if (typeof window === 'undefined') {
        return 'ok';
    }
    const hostSubdomain = extractSubdomainFromHostname(window.location.hostname);
    if (companiesLoading) {
        return 'wait';
    }
    if (companiesList.length === 0) {
        if (handlers && typeof handlers.loadCompanies === 'function') {
            handlers.loadCompanies();
        }
        return 'wait';
    }
    const activeCompanySubdomain = resolveActiveCompanySubdomain(auth.user, companiesList)
        ?? (hostSubdomain === null && companiesList.length === 1 ? companiesList[0]?.subdomain : null);
    const rawPath = pathForCompanySubdomain || window.location.pathname + window.location.search + window.location.hash;
    if (activeCompanySubdomain) {
        if (!_companySubdomainMatchesHost(hostSubdomain, activeCompanySubdomain)) {
            const pathNorm = rawPath.startsWith('/') ? rawPath : `/${rawPath}`;
            const next = buildCompanySubdomainUrl(activeCompanySubdomain, pathNorm);
            if (next !== window.location.href) {
                window.location.replace(next);
                return 'replaced';
            }
        }
        return 'ok';
    }
    if (hostSubdomain !== null) {
        return 'ok';
    }
    if (window.location.pathname === '/select-company' || window.location.pathname === '/select-company/') {
        return 'ok';
    }
    const selectUrl = companySelectionUrl(rawPath);
    if (selectUrl !== window.location.href) {
        window.location.replace(selectUrl);
        return 'replaced_select';
    }
    return 'ok';
}
