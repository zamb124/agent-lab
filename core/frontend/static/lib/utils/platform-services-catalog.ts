/**
 * Единый каталог продуктов платформы для витрины (иконки, бренд, ключи i18n).
 * ``productKey`` — ключ публичной продуктовой страницы ``products/<key>``
 * (роут ``product-<key>`` консоли); отсутствует у сервисов без такой страницы.
 */

import { getPlatformBrandBootstrap } from './platform-brand.js';

const SERVICE_LOGO_BASE = '/static/core/assets/service_logos';

export interface PlatformServiceEntry {
    id: PlatformServiceId;
    nameKey: string;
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

const services = [
    {
        id: 'flows',
        nameKey: 'apps.flows.name',
        healthName: 'flows',
        productKey: 'agents',
    },
    {
        id: 'linnex-agent',
        nameKey: 'apps.linnex_agent.name',
        healthName: 'linnex-agent',
        productKey: 'linnex-agent',
        entryPath: '/products/linnex-agent',
    },
    {
        id: 'networkle',
        nameKey: 'apps.networkle.name',
        healthName: 'networkle',
        productKey: 'networkle',
    },
    {
        id: 'sync',
        nameKey: 'apps.sync.name',
        healthName: 'sync',
        productKey: 'sync',
    },
    {
        id: 'worktracker',
        nameKey: 'apps.worktracker.name',
        healthName: 'worktracker',
        productKey: 'worktracker',
    },
    {
        id: 'documents',
        nameKey: 'apps.documents.name',
        healthName: 'office',
        productKey: 'documents',
    },
    {
        id: 'wiki',
        nameKey: 'apps.wiki.name',
        healthName: 'wiki',
        productKey: 'wiki',
    },
    {
        id: 'stock',
        nameKey: 'apps.stock.name',
        healthName: 'stock',
        productKey: 'stock',
    },
    {
        id: 'shop',
        nameKey: 'apps.shop.name',
        healthName: 'shop',
        productKey: 'shop',
    },
    {
        id: 'geo',
        nameKey: 'apps.geo.name',
        healthName: 'geo',
        productKey: 'geo',
    },
    {
        id: 'frontend',
        nameKey: 'apps.frontend.name',
        healthName: 'frontend',
        featured: true,
    },
    {
        id: 'grafana',
        nameKey: 'apps.grafana.name',
        healthName: 'grafana',
    },
] as const;

export const PLATFORM_SERVICES: readonly PlatformServiceEntry[] = Object.freeze(services.map(service => Object.freeze(service)));

// RAG has its own workspace but is not a standalone launcher entry.
export type PlatformServiceId = typeof services[number]['id'] | 'rag';

/** Product keys come from the public router or the service catalog. */
export function productLogoSrc(product: string): string {
    return `${SERVICE_LOGO_BASE}/${product.replaceAll('-', '_')}_logo.svg`;
}

export function serviceLogoSrc(id: PlatformServiceId): string {
    if (id === 'frontend' || id === 'grafana') {
        // The preview has no custom brand. An empty img src points back to the page.
        return getPlatformBrandBootstrap()?.logoPath.trim() || productLogoSrc('frontend');
    }
    const service = PLATFORM_SERVICES.find(entry => entry.id === id);
    return productLogoSrc(service?.productKey ?? id);
}
