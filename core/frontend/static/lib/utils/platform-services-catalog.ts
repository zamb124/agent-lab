/**
 * Единый каталог продуктов платформы для витрины (иконки, бренд, ключи i18n).
 * ``productKey`` — ключ публичной продуктовой страницы ``products/<key>``
 * (роут ``product-<key>`` консоли); отсутствует у сервисов без такой страницы.
 */

export const SERVICE_LOGO_BASE = '/static/core/assets/service_logos';

export interface PlatformServiceEntry {
    id: string;
    nameKey: string;
    /** Подпись под именем в featured-плитке витрины (ключ i18n). */
    taglineKey?: string;
    logoSrc: string;
    brandFrom: string;
    brandTo: string;
    healthName: string;
    /** Ключ продуктовой страницы ``/products/<productKey>``; без неё — нет инфо-кнопки. */
    productKey?: string;
    /** Hero-плитка во всю ширину витрины — сервис уровня «над продуктами». */
    featured?: boolean;
    /**
     * Явный путь входа для продуктов без backend-сервиса с UI (десктопный
     * Linnex Agent): карточка ведёт на него вместо service-entry URL.
     */
    entryPath?: string;
}

export const PLATFORM_SERVICES: readonly PlatformServiceEntry[] = Object.freeze([
    Object.freeze({
        id: 'flows',
        nameKey: 'apps.flows.name',
        logoSrc: `${SERVICE_LOGO_BASE}/agents_logo.svg`,
        brandFrom: '#7c3aed',
        brandTo: '#0ea5e9',
        healthName: 'flows',
        productKey: 'agents',
    }),
    Object.freeze({
        id: 'linnex-agent',
        nameKey: 'apps.linnex_agent.name',
        logoSrc: `${SERVICE_LOGO_BASE}/linnex_agent_logo.svg`,
        brandFrom: '#22d3ee',
        brandTo: '#7c3aed',
        healthName: 'linnex-agent',
        productKey: 'linnex-agent',
        entryPath: '/products/linnex-agent',
    }),
    Object.freeze({
        id: 'networkle',
        nameKey: 'apps.networkle.name',
        logoSrc: `${SERVICE_LOGO_BASE}/networkle_logo.svg`,
        brandFrom: '#ec4899',
        brandTo: '#f97316',
        healthName: 'networkle',
        productKey: 'networkle',
    }),
    Object.freeze({
        id: 'sync',
        nameKey: 'apps.sync.name',
        logoSrc: `${SERVICE_LOGO_BASE}/sync_logo.svg`,
        brandFrom: '#0ea5e9',
        brandTo: '#6366f1',
        healthName: 'sync',
        productKey: 'sync',
    }),
    Object.freeze({
        id: 'worktracker',
        nameKey: 'apps.worktracker.name',
        logoSrc: `${SERVICE_LOGO_BASE}/worktracker_logo.svg`,
        brandFrom: '#6366f1',
        brandTo: '#14b8a6',
        healthName: 'worktracker',
        productKey: 'worktracker',
    }),
    Object.freeze({
        id: 'documents',
        nameKey: 'apps.documents.name',
        logoSrc: `${SERVICE_LOGO_BASE}/documents_logo.svg`,
        brandFrom: '#f59e0b',
        brandTo: '#ef4444',
        healthName: 'office',
        productKey: 'documents',
    }),
    Object.freeze({
        id: 'wiki',
        nameKey: 'apps.wiki.name',
        logoSrc: `${SERVICE_LOGO_BASE}/wiki_logo.svg`,
        brandFrom: '#8b5cf6',
        brandTo: '#22d3ee',
        healthName: 'wiki',
        productKey: 'wiki',
    }),
    Object.freeze({
        id: 'stock',
        nameKey: 'apps.stock.name',
        logoSrc: `${SERVICE_LOGO_BASE}/stock_logo.svg`,
        brandFrom: '#22c55e',
        brandTo: '#0ea5e9',
        healthName: 'stock',
        productKey: 'stock',
    }),
    Object.freeze({
        id: 'shop',
        nameKey: 'apps.shop.name',
        logoSrc: `${SERVICE_LOGO_BASE}/shop_logo.svg`,
        brandFrom: '#eab308',
        brandTo: '#f97316',
        healthName: 'shop',
        productKey: 'shop',
    }),
    Object.freeze({
        id: 'geo',
        nameKey: 'apps.geo.name',
        logoSrc: `${SERVICE_LOGO_BASE}/geo_logo.svg`,
        brandFrom: '#0ea5e9',
        brandTo: '#22c55e',
        healthName: 'geo',
        productKey: 'geo',
    }),
    Object.freeze({
        id: 'frontend',
        nameKey: 'apps.frontend.name',
        taglineKey: 'apps.frontend.menu_description',
        logoSrc: `${SERVICE_LOGO_BASE}/frontend_logo.svg`,
        brandFrom: '#6366f1',
        brandTo: '#0ea5e9',
        healthName: 'frontend',
        featured: true,
    }),
    Object.freeze({
        id: 'litserve',
        nameKey: 'apps.litserve.name',
        logoSrc: `${SERVICE_LOGO_BASE}/rag_logo.svg`,
        brandFrom: '#8b5cf6',
        brandTo: '#d946ef',
        healthName: 'provider_litserve',
    }),
    Object.freeze({
        id: 'grafana',
        nameKey: 'apps.grafana.name',
        logoSrc: `${SERVICE_LOGO_BASE}/frontend_logo.svg`,
        brandFrom: '#f97316',
        brandTo: '#f59e0b',
        healthName: 'grafana',
    }),
]);
