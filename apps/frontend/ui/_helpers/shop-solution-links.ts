import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { FRONTEND_ROUTES } from '../app/frontend-routes.js';

const shopSolutions = FRONTEND_ROUTES.filter(({ parent }) => parent === 'product-shop');

export function shopSolutionLinks(host: PlatformElement, locale: string) {
    return shopSolutions.map(({ path, titleKey }) => {
        const slug = path.slice('solutions/'.length);
        if (!titleKey) throw new Error(`Missing solution title for ${path}`);
        return {
            href: `${locale === 'en' ? '/en' : ''}/${path}`,
            title: host.t(titleKey, null, 'frontend'),
            description: host.t(`${slug}.nav_description`, null, 'frontend_products'),
        };
    });
}
