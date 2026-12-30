/**
 * Построение URL входа в сервисный UI (тот же контракт, что и в platform-user).
 */

import { isCapacitorNativePlatform } from './native-app-shell.js';
import { getDefaultI18nNamespace } from './i18n-namespace.js';
import { PLATFORM_SERVICES } from './platform-services-catalog.js';

const SERVICE_DEV_PORTS: Readonly<Record<string, string>> = Object.freeze({
    flows: '8001',
    frontend: '8002',
    networkle: '8003',
    rag: '8004',
    sync: '8005',
    worktracker: '8021',
    documents: '8008',
    wiki: '8023',
    stock: '8026',
    shop: '8027',
    geo: '8028',
    grafana: '3000',
});

function isLocalHost(hostname: string): boolean {
    return (
        hostname === 'localhost'
        || hostname === '127.0.0.1'
        || hostname.endsWith('.localhost')
        || hostname.endsWith('.lvh.me')
    );
}

export function publicSupportPath(locale: string): string {
    return locale === 'en' ? '/en/support' : '/support';
}

export function currentServiceId(): string | undefined {
    return getDefaultI18nNamespace()?.split('_')[0];
}

function serviceUrl(serviceId: string, path: string): string {
    const { hostname, port, protocol } = window.location;
    if (isCapacitorNativePlatform() || !isLocalHost(hostname)) return path;
    const targetPort = SERVICE_DEV_PORTS[serviceId];
    if (!Object.hasOwn(SERVICE_DEV_PORTS, serviceId) || !targetPort) {
        throw new Error(`buildServiceEntryUrl: unknown service id "${serviceId}"`);
    }
    return serviceId === currentServiceId() || port === targetPort ? path : `${protocol}//${hostname}:${targetPort}${path}`;
}

/**
 * @param {string} serviceId
 * @returns {string}
 */
export function buildServiceEntryUrl(serviceId: string): string {
    if (typeof serviceId !== 'string' || serviceId.length === 0) {
        throw new Error('buildServiceEntryUrl: serviceId required');
    }
    const entryPath = PLATFORM_SERVICES.find((entry) => entry.id === serviceId)?.entryPath;
    if (entryPath) return buildFrontendPublicPath(entryPath);
    if (serviceId === 'grafana') {
        const hostname = window.location.hostname;
        if (isLocalHost(hostname)) {
            return `${window.location.protocol}//${hostname}:${SERVICE_DEV_PORTS['grafana']}/`;
        }
        const hostParts = hostname.split('.');
        if (hostParts.length >= 2) {
            const baseDomain = hostParts.slice(-2).join('.');
            return `${window.location.protocol}//grafana.${baseDomain}/`;
        }
        return `${window.location.protocol}//grafana.${hostname}/`;
    }
    return serviceUrl(serviceId, serviceId === 'frontend' ? '/dashboard' : `/${serviceId}`);
}

/**
 * @param {string} catalogId
 * @param {string} namespace
 * @returns {string}
 */
export function buildDocumentsCatalogEntryUrl(catalogId: string, namespace: string): string {
    if (typeof catalogId !== 'string' || catalogId.length === 0) {
        throw new Error('buildDocumentsCatalogEntryUrl: catalog_id required');
    }
    if (typeof namespace !== 'string' || namespace.length === 0) {
        throw new Error('buildDocumentsCatalogEntryUrl: namespace required');
    }
    const base = buildServiceEntryUrl('documents');
    const url = new URL(base, window.location.origin);
    url.searchParams.set('namespace', namespace);
    url.searchParams.set('catalog_id', catalogId);
    if (base.startsWith('/')) {
        return `${url.pathname}${url.search}`;
    }
    return url.toString();
}

/**
 * @param {string} path — абсолютный path на frontend (например `/agent`)
 * @returns {string}
 */
export function buildFrontendPublicPath(path: string): string {
    if (typeof path !== 'string' || path.length === 0 || !path.startsWith('/')) {
        throw new Error('buildFrontendPublicPath: path must be a non-empty string starting with /');
    }
    return serviceUrl('frontend', path);
}

/**
 * Редирект на страницу входа (общий для PlatformApp и обработки 401).
 */
export function redirectToLogin() {
    const currentPath = window.location.pathname;
    if (currentPath === '/login' || currentPath === '/frontend/login') {
        return;
    }

    window.location.href = loginEntryUrl(window.location.href);
}

export function loginEntryUrl(currentUrl: string) {
    const login = new URL(buildFrontendPublicPath('/login'), window.location.origin);
    const target = new URL(currentUrl, window.location.origin);
    if (target.origin !== window.location.origin || target.pathname.startsWith('//')) {
        throw new Error('Invalid login destination');
    }
    login.searchParams.set('redirect_uri', new URL(target.pathname + target.search + target.hash, login).href);
    return login.href;
}
