/** Проверяем реальный компонент на тестовом origin без запросов в магазины и на прод. */
import assert from 'node:assert/strict';
import test from 'node:test';
import { build } from 'esbuild';
import { chromium, webkit, devices } from 'playwright';
import { mobileProducts } from '../../scripts/build/mobile-links.ts';

const { agents } = mobileProducts();
const fixture = await build({
    stdin: {
        contents: `
            import { resetPlatformState, bootstrapTestBus } from './tests/frontend_core/browser/helpers/reset.ts';
            import { createIconEffect } from './core/frontend/static/lib/events/effects/icon.effect.ts';
            import './core/frontend/static/lib/components/pwa-install-banner.ts';
            import { CoreEvents } from './core/frontend/static/lib/events/contract.ts';
            import common from './core/i18n/translations/ru/common.json' with { type: 'json' };
            import pwa from './core/i18n/translations/ru/pwa.json' with { type: 'json' };
            resetPlatformState();
            const bus = bootstrapTestBus({ effects: [createIconEffect({ platformApexOrigin: location.origin })] });
            const banner = document.createElement('pwa-install-banner');
            document.body.append(banner);
            await banner.updateComplete;
            if (banner.hasAttribute('visible') || banner.shadowRoot.querySelector('.banner')) {
                throw new Error('Installation banner appeared before translations were ready');
            }
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { common, pwa } }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru' }, { source: 'system' });
        `,
        resolveDir: process.cwd(),
    },
    tsconfig: 'tsconfig.json',
    format: 'esm',
    write: false,
    bundle: true,
});
const scenarios = [
    ['Pixel 7', 'normal', 'play.google.com'],
    ['Pixel 7', 'related', 'intent://'],
    ['Pixel 7', 'wrong', 'play.google.com'],
    ['Pixel 7', 'denied', 'play.google.com'],
    ['Pixel 7', 'shell', ''],
    ['Pixel 7', 'unpublished', ''],
    ['Pixel 7', 'rustore', 'www.rustore.ru'],
    ['Pixel 7', 'standalone', ''],
    ['iPhone 13', 'normal', ''],
    ['iPhone 13', 'crios', 'apps.apple.com'],
    ['Desktop Chrome', 'normal', ''],
] as const;

for (const engine of [chromium, webkit]) {
    test(engine.name(), async t => {
        const browser = await engine.launch();
        t.after(() => browser.close());
        for (const [device, mode, expected] of scenarios) {
            await t.test(device + ' ' + mode, async scenario => {
                const context = await browser.newContext({
                    ...devices[device], viewport: { width: 320, height: 760 },
                    ...(mode === 'crios' ? { userAgent: 'iPhone CriOS/120 Safari/604.1' } : {}),
                });
                scenario.after(() => context.close());
                const page = await context.newPage();
                const errors: string[] = [];
                page.on('pageerror', error => errors.push(error.message));
                await page.addInitScript(({ mode, id }) => {
                    if (mode === 'shell') Object.defineProperty(window, 'androidBridge', { value: {} });
                    if (mode === 'standalone') Object.defineProperty(navigator, 'standalone', { value: true });
                    Object.defineProperty(navigator, 'getInstalledRelatedApps', { value: async () => {
                        if (mode === 'denied') throw new Error('denied');
                        if (mode === 'wrong') return [{ platform: 'play', id: 'other.package' }];
                        return mode === 'related' ? [{ platform: 'play', id }] : [];
                    } });
                }, { mode, id: agents.android });
                const stores = mode === 'unpublished' ? '' : mode === 'rustore' ? 'rustore' : 'apple,play';
                const head = stores ? `<meta name="linnex-stores" data-name="${agents.name}" content="${agents.android} ${stores}">` : '';
                await page.route('**/*', route => {
                    const path = new URL(route.request().url()).pathname;
                    if (path === '/products/agents') return route.fulfill({ contentType: 'text/html', body:
                        `<html data-theme="dark"><head><meta name="viewport" content="width=device-width">${head}
                        <link rel="stylesheet" href="/tokens.css"></head><body><script type="module" src="/test.js"></script></body></html>` });
                    if (path === '/test.js') return route.fulfill({ contentType: 'application/javascript', body: fixture.outputFiles[0].text });
                    if (path === '/tokens.css') return route.fulfill({ path: 'core/frontend/static/assets/css/tokens.css' });
                    if (path === '/static/core/assets/service_logos/agents_logo.svg' || path === '/static/core/assets/icons/close.svg') {
                        return route.fulfill({ path: path.replace('/static/core/', 'core/frontend/static/') });
                    }
                    return route.abort();
                });
                await page.goto('https://linnex.io/products/agents');
                const banner = page.locator('pwa-install-banner');
                assert.equal(await banner.count(), 1);
                if (expected) {
                    await banner.waitFor({ state: 'visible', timeout: 5000 });
                    assert.equal(await banner.locator('a').count(), 1);
                    assert.ok((await banner.locator('a').getAttribute('href'))?.includes(expected));
                    assert.equal(await banner.locator('.text').textContent(), agents.name);
                    const close = banner.locator('button');
                    assert.equal(await close.getAttribute('aria-label'), 'Закрыть');
                    if (mode === 'related') assert.equal(await banner.locator('a').textContent(), 'Открыть');
                    const rect = await close.boundingBox();
                    assert.ok(rect && rect.x + rect.width <= 320 && rect.height >= 44);
                    await close.click();
                    await page.reload({ waitUntil: 'domcontentloaded' });
                    await banner.waitFor({ state: 'attached' });
                }
                assert.equal(await banner.isVisible(), false);
                assert.deepEqual(errors, []);
            });
        }
    });
}
