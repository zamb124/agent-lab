/**
 * Утилита deep-link путей: чистые функции, тестируем как pure.
 */

import { describe, it, expect } from 'vitest';
import { hrefForDeepLinkNavigation } from '@platform/lib/utils/platform-deeplink-paths.js';

describe('hrefForDeepLinkNavigation', () => {
    it('тот же origin — pathname + search + hash', () => {
        const opened = new URL('https://linnex.io/join?x=1#frag');
        expect(hrefForDeepLinkNavigation(opened, 'https://linnex.io')).toBe('/join?x=1#frag');
    });

    it('короткая ссылка /l/ обрабатывается как внутренний path', () => {
        const opened = new URL('https://linnex.io/l/PFOGc35jDs7b3SkH');
        expect(hrefForDeepLinkNavigation(opened, 'https://linnex.io')).toBe('/l/PFOGc35jDs7b3SkH');
    });

    it('двойной слеш не превращает путь в посторонний домен', () => {
        const url = new URL('https://linnex.io//example.com/x');
        expect(hrefForDeepLinkNavigation(url, url.origin)).toBe(url.href);
    });

    it('другой origin — полный href', () => {
        const opened = new URL('https://acme.linnex.io/networkle/');
        expect(hrefForDeepLinkNavigation(opened, 'https://linnex.io')).toBe('https://acme.linnex.io/networkle/');
    });

    it('на корне без search/hash — просто /', () => {
        const opened = new URL('https://linnex.io/');
        expect(hrefForDeepLinkNavigation(opened, 'https://linnex.io')).toBe('/');
    });
});
