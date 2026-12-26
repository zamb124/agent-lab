import { getDefaultI18nNamespace, setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { describe, it, expect } from 'vitest';
import {
    buildDocumentsCatalogEntryUrl,
    buildFrontendPublicPath,
    buildServiceEntryUrl,
} from '@platform/lib/utils/build-service-entry-url.js';

describe('buildFrontendPublicPath', () => {
    const withWindow = (loc: Partial<Location>, fn: () => void) => {
        const prev = globalThis.window;
        Object.defineProperty(globalThis, 'window', { value: { location: loc }, configurable: true, writable: true });
        try {
            fn();
        } finally {
            Object.defineProperty(globalThis, 'window', { value: prev, configurable: true, writable: true });
        }
    };

    it('keeps Capacitor on the unified gateway even on a local development domain', () => {
        withWindow({ hostname: 'tenant.lvh.me', port: '19493', protocol: 'https:' }, () => {
            window.Capacitor = { isNativePlatform: () => true };
            expect(buildServiceEntryUrl('flows')).toBe('/flows');
            expect(buildServiceEntryUrl('frontend')).toBe('/dashboard');
            expect(buildFrontendPublicPath('/agent')).toBe('/agent');
        });
    });

    it('routes a desktop product through the frontend without a service port', () => {
        withWindow({ hostname: 'localhost', port: '8001', protocol: 'http:' }, () => {
            expect(buildServiceEntryUrl('linnex-agent')).toBe('http://localhost:8002/products/linnex-agent');
        });
        withWindow({ hostname: 'linnex.io', protocol: 'https:' }, () => {
            expect(buildServiceEntryUrl('linnex-agent')).toBe('/products/linnex-agent');
        });
    });

    it('throws when path is invalid', () => {
        withWindow(
            { hostname: 'linnex.io', port: '', protocol: 'https:' },
            () => {
                expect(() => buildFrontendPublicPath('')).toThrow(
                    'buildFrontendPublicPath: path must be a non-empty string starting with /',
                );
                expect(() => buildFrontendPublicPath('agent')).toThrow(
                    'buildFrontendPublicPath: path must be a non-empty string starting with /',
                );
            },
        );
    });

    it('returns path as-is on production host', () => {
        withWindow(
            { hostname: 'linnex.io', port: '', protocol: 'https:' },
            () => {
                expect(buildFrontendPublicPath('/agent')).toBe('/agent');
            },
        );
    });

    it('returns path as-is when already on frontend dev port', () => {
        withWindow(
            { hostname: 'system.lvh.me', port: '8002', protocol: 'http:' },
            () => {
                expect(buildFrontendPublicPath('/agent')).toBe('/agent');
            },
        );
    });

    it('keeps links inside the running app on a non-standard port', () => {
        const previous = getDefaultI18nNamespace();
        try {
            setDefaultI18nNamespace('sync');
            withWindow({ hostname: 'system.lvh.me', port: '9005', protocol: 'http:' }, () => {
                expect(buildServiceEntryUrl('sync')).toBe('/sync');
                expect(buildFrontendPublicPath('/team')).toBe('http://system.lvh.me:8002/team');
            });
        } finally {
            setDefaultI18nNamespace(previous);
        }
    });

    it('adds frontend port for flows dev host', () => {
        withWindow(
            { hostname: 'system.lvh.me', port: '8001', protocol: 'http:' },
            () => {
                expect(buildFrontendPublicPath('/agent')).toBe('http://system.lvh.me:8002/agent');
            },
        );
    });

    it('adds frontend dev port from other service host', () => {
        withWindow(
            { hostname: 'system.lvh.me', port: '9001', protocol: 'http:' },
            () => {
                expect(buildFrontendPublicPath('/agent')).toBe('http://system.lvh.me:8002/agent');
            },
        );
    });
});

describe('buildDocumentsCatalogEntryUrl', () => {
    const withWindow = (loc: Partial<Location>, fn: () => void) => {
        const prev = globalThis.window;
        Object.defineProperty(globalThis, 'window', { value: { location: loc }, configurable: true, writable: true });
        try {
            fn();
        } finally {
            Object.defineProperty(globalThis, 'window', { value: prev, configurable: true, writable: true });
        }
    };

    it('throws without catalog_id or namespace', () => {
        withWindow(
            { hostname: 'system.lvh.me', port: '8001', protocol: 'http:', origin: 'http://system.lvh.me:8001' },
            () => {
                expect(() => buildDocumentsCatalogEntryUrl('', 'default')).toThrow(
                    'buildDocumentsCatalogEntryUrl: catalog_id required',
                );
                expect(() => buildDocumentsCatalogEntryUrl('cat-1', '')).toThrow(
                    'buildDocumentsCatalogEntryUrl: namespace required',
                );
            },
        );
    });

    it('adds namespace and catalog_id on documents dev port', () => {
        withWindow(
            { hostname: 'system.lvh.me', port: '8001', protocol: 'http:', origin: 'http://system.lvh.me:8001' },
            () => {
                expect(buildDocumentsCatalogEntryUrl('cat-1', 'default')).toBe(
                    'http://system.lvh.me:8008/documents?namespace=default&catalog_id=cat-1',
                );
            },
        );
    });
});
