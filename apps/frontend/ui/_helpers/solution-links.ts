import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { FRONTEND_ROUTES } from '../app/frontend-routes.js';

/** Продукт в заявке и каталоге задаёт родитель маршрута. Идентификатор сервиса может отличаться. */
const solutions = FRONTEND_ROUTES.filter(({ path }) => path.startsWith('solutions/')).map(({ path, parent, titleKey }) => {
    if (!titleKey || !parent?.startsWith('product-')) throw new Error(`Invalid solution route: ${path}`);
    return { path, titleKey, slug: path.slice('solutions/'.length), owner: parent.slice('product-'.length) };
});

export function solutionRoute(slug: string) {
    return solutions.find(solution => solution.slug === slug);
}

export function solutionLinks(host: PlatformElement, locale: string, product?: string) {
    return solutions.filter(({ owner }) => !product || owner === product).map(({ path, titleKey, slug, owner }) => ({
        href: `${locale === 'en' ? '/en' : ''}/${path}`,
        title: host.t(titleKey, null, 'frontend'),
        description: host.t(`${slug}.nav_description`, null, 'frontend_products'),
        owner,
    }));
}
