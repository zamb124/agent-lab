import { describe, expect, it } from 'vitest';
import {
    FRONTEND_ROUTES,
    LANDING_ROUTE_KEYS,
    PUBLIC_ROUTE_KEYS,
} from '../../../../apps/frontend/ui/app/frontend-routes.js';

/**
 * Производные наборы маршрутов — единственный источник правды о классификации
 * навигации: маркетинг в поддереве landing, консоль в поддереве dashboard,
 * auth-страницы — предсессионные корни. Спека сторожит, чтобы новый маршрут
 * осознанно получил классификацию, а не провалился в умолчание.
 */
describe('frontend-routes', () => {
    it('LANDING содержит транзитивное поддерево landing', () => {
        expect(LANDING_ROUTE_KEYS.has('landing')).toBe(true);
        expect(LANDING_ROUTE_KEYS.has('blog-post')).toBe(true); // parent blog → landing
        expect(LANDING_ROUTE_KEYS.has('product-networkle')).toBe(true);
        expect(LANDING_ROUTE_KEYS.has('cookie-consent')).toBe(true);
    });

    it('LANDING не включает auth-страницы и консоль', () => {
        for (const key of ['login', 'desktop-auth', 'join', 'select-company', 'dashboard', 'lead-requests']) {
            expect(LANDING_ROUTE_KEYS.has(key)).toBe(false);
        }
    });

    it('PUBLIC — лендинг и ровно четыре предсессионные auth-страницы', () => {
        const authOnly = [...PUBLIC_ROUTE_KEYS].filter((key) => !LANDING_ROUTE_KEYS.has(key)).sort();
        expect(authOnly).toEqual(['desktop-auth', 'join', 'login', 'select-company']);
    });

    it('PUBLIC не включает консольные маршруты', () => {
        for (const key of ['dashboard', 'team', 'lead-requests', 'platform-tracing', 'settings']) {
            expect(PUBLIC_ROUTE_KEYS.has(key)).toBe(false);
        }
    });

    it('каждый маршрут классифицирован: PUBLIC и консоль покрывают реестр без пересечений', () => {
        const consoleKeys = FRONTEND_ROUTES.map((route) => route.key).filter((key) => !PUBLIC_ROUTE_KEYS.has(key));
        expect(consoleKeys.length).toBeGreaterThan(0);
        expect(PUBLIC_ROUTE_KEYS.size + consoleKeys.length).toBe(FRONTEND_ROUTES.length);
        for (const route of FRONTEND_ROUTES) {
            const inPublic = PUBLIC_ROUTE_KEYS.has(route.key);
            const inConsole = consoleKeys.includes(route.key);
            expect(inPublic !== inConsole).toBe(true);
        }
    });

    it('ключи маршрутов уникальны', () => {
        const keys = FRONTEND_ROUTES.map((route) => route.key);
        expect(new Set(keys).size).toBe(keys.length);
    });
});
