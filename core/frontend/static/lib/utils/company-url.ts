/**
 * Ссылки и подпись «адрес компании» с тем же shell-origin, что у текущей страницы.
 * Согласовано с core.utils.subdomain.build_subdomain_url (dev: localhost / lvh.me + порт).
 */

import {
    extractBaseDomainFromHostname,
    getPlatformBrandBootstrap,
} from './platform-brand.js';
import { notificationPath } from '../pwa/notification-url.js';

export interface CompanyHostContext {
    isProduction: boolean;
    baseDomain: string;
    portSuffix: string;
    protocol: string;
}

/** Desktop runs on the WebView's local origin. Resolve browser links against the signed-in server. */
export function companyWebOrigin(server: string, subdomain: string | null): string {
    const url = new URL(server);
    const label = subdomain?.trim().toLowerCase();
    if (!label || !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)
        || url.hostname.startsWith('[') || /^\d+(?:\.\d+){3}$/.test(url.hostname)) return url.origin;
    const host = url.hostname.replace(/^www\./, '');
    if (host.startsWith(label + '.')) return url.origin;
    const domains = getPlatformBrandBootstrap()?.supportedDomains;
    const base = domains?.find(domain => host === domain || host.endsWith('.' + domain));
    url.hostname = label + '.' + (base ?? host);
    return url.origin;
}

/** Only an explicit link through the picker may resume a page in the chosen company. */
export function companyReturnPath(page: URL): string | null {
    if (page.pathname !== '/select-company' && page.pathname !== '/select-company/') return null;
    const raw = page.searchParams.get('return_path');
    if (!raw?.startsWith('/') || raw.startsWith('//') || raw.includes('\\')) return null;
    const path = notificationPath(raw, page.origin);
    if (!path || /^\/(?:frontend\/)?(?:select-company|login|auth|api|desktop-auth)(?:[/?#]|$)/i.test(path)) return null;
    return path.includes('#') ? path : path + page.hash;
}

/**
 * @returns {CompanyHostContext}
 */
export function getCompanyHostContext(): CompanyHostContext {
    const hostname = window.location.hostname;
    const rawPort = window.location.port;
    const protocol = window.location.protocol.replace(':', '');

    if (hostname === 'localhost' || hostname.endsWith('.localhost') || hostname === '127.0.0.1'
        || hostname === 'lvh.me' || hostname.endsWith('.lvh.me')) {
        return {
            isProduction: false,
            baseDomain: extractBaseDomainFromHostname(hostname),
            portSuffix: rawPort ? `:${rawPort}` : ':8002',
            protocol,
        };
    }

    const brand = getPlatformBrandBootstrap();
    if (brand) {
        return {
            isProduction: brand.isProduction,
            baseDomain: brand.baseDomain,
            portSuffix: brand.portSuffix,
            protocol: brand.protocol,
        };
    }

    const baseDomain = extractBaseDomainFromHostname(hostname);
    const portSuffix = rawPort && rawPort !== '80' && rawPort !== '443' ? `:${rawPort}` : '';
    const isProduction = protocol === 'https' && portSuffix === '';
    return {
        isProduction,
        baseDomain,
        portSuffix,
        protocol,
    };
}

/**
 * @param {string} subdomain
 * @param {string} [path]
 * @returns {string}
 */
export function buildCompanySubdomainUrl(subdomain: string, path = '/'): string {
    const ctx = getCompanyHostContext();
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    return `${ctx.protocol}://${subdomain}.${ctx.baseDomain}${ctx.portSuffix}${normalizedPath}`;
}

/**
 * Текст превью: myco.lvh.me:8002 или myco.linnex.io
 *
 * @param {string} subdomain
 * @returns {string}
 */
export function formatCompanySubdomainLabel(subdomain: string) {
    const ctx = getCompanyHostContext();
    return `${subdomain}.${ctx.baseDomain}${ctx.portSuffix}`;
}

/**
 * Публичная «вершина» платформы без поддомена компании (лендинг после выхода и т.п.).
 *
 * @returns {string}
 */
export function getPlatformApexOriginUrl(): string {
    const ctx = getCompanyHostContext();
    return `${ctx.protocol}://${ctx.baseDomain}${ctx.portSuffix}/`;
}
