import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { CoreEvents } from '@platform/lib/events/index.js';
import { CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { aTimeout, expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import '../../../../apps/frontend/ui/pages/products/product-ai-router-page.js';

describe('AI Router product entry', function () {
    this.timeout(30000);
    const theme = document.documentElement.dataset.theme;
    const fontSize = document.documentElement.style.fontSize;
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;
    let restoreFetch: (() => void) | undefined;

    beforeEach(() => resetPlatformState());
    afterEach(async () => {
        restoreFetch?.();
        restoreFetch = undefined;
        if (theme === undefined) delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = theme;
        document.documentElement.style.fontSize = fontSize;
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        await setViewport({ width: 1360, height: 900 });
    });

    for (const locale of ['ru', 'en'] as const) {
        it('distinguishes console login and access requests in ' + locale, async () => {
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            history.replaceState({}, '', (locale === 'en' ? '/en' : '') + '/products/ai-router');
            await ensureTokensLoaded();
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
            const page = await fixture<HTMLElement>(html`<product-ai-router-page></product-ai-router-page>`);
            const root = shadow(page);
            expect(qs(root, 'a.guide').getAttribute('href')).to.equal(
                locale === 'en' ? '/documentation/en/ai-router/' : '/documentation/ai-router/');
            expect(qs(root, 'h1').textContent).to.match(/Бесплатн|free/i);
            expect(qs(root, '.intro .switch [aria-pressed=true]').textContent).to.include('BYOK');
            const amount = (selector: string) => Number(qs(root, selector + ' strong').textContent
                ?.replace(/[^0-9.,]/g, '').replace(',', '.'));
            expect(amount('.price')).to.equal(4);
            expect(amount('.fee')).to.equal(0);
            qs(root, '.writes platform-button:nth-child(2)').click();
            await nextFrame();
            expect(amount('.price')).to.equal(4.25);
            expect(root.querySelectorAll('.segments .written')).to.have.length(2);
            expect(root.querySelectorAll('.segments .new')).to.have.length(2);
            qs(shadow(qs(root, '.writes platform-button:last-child')), 'button').focus();
            await sendKeys({ press: 'Enter' });
            await nextFrame();
            expect(amount('.price')).to.equal(5.5);
            expect(amount('.saving')).to.equal(4.5);
            for (const width of [1280, 390, 320]) {
                document.documentElement.dataset.theme = width === 390 ? 'dark' : 'light';
                document.documentElement.style.fontSize = width === 320 ? '125%' : fontSize;
                const height = width > 390 ? 900 : 844;
                await setViewport({ width, height });
                await document.fonts.ready;
                page.scrollIntoView({ block: 'start', behavior: 'instant' });
                await aTimeout(350);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/router-key-landing-' + locale + '-' + width + '.png', x: 0, y: 0, width, height,
                });
                qs(root, '.cache .console').scrollIntoView({ block: 'center', behavior: 'instant' });
                await aTimeout(200);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/router-cache-' + locale + '-' + width + '.png', x: 0, y: 0, width, height,
                });
                for (const element of root.querySelectorAll('.router-block, .console, .actions')) {
                    expect(element.scrollWidth, element.className).to.be.at.most(element.clientWidth + 1);
                }
            }
            qs(root, '.cache .switch platform-button:first-child').click();
            await nextFrame();
            expect(amount('.price')).to.equal(11.5);
            expect(amount('.extra')).to.equal(1.5);
            qs(root, '.intro .switch platform-button:last-child').click();
            await nextFrame();
            expect(root.querySelector('.fee')).to.equal(null);
            expect(qs(root, '.console .note').textContent).to.include('Managed');
            if (locale === 'en') {
                qs(root, '.actions platform-button:last-child').click();
            } else {
                let finishProbe!: () => void;
                const pendingProbe = new Promise<Response>(resolve => {
                    finishProbe = () => resolve(Response.json({ authenticated: false }));
                });
                restoreFetch = mockApiFetch(() => pendingProbe, '/api/auth/probe');
                bus.dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null, { source: 'system' });
                bus.dispatch(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED, null, { source: 'system' });
                await nextFrame();
                expect(bus.getState().auth.silentProbePending).to.equal(true);
                qs(root, '.open-console').click();
                qs(root, '.open-console').click();
                await nextFrame();
                expect(bus.getState().modals.stack).to.have.length(0);
                finishProbe();
            }
            await waitUntil(() => bus.getState().modals.stack.length === 1);
            const dialog = bus.getState().modals.stack[0];
            if (locale === 'en') {
                expect(dialog?.props?.initialProduct).to.equal('ai-router');
                expect(dialog?.props?.initialComment).to.match(/platform|managed/i);
            } else {
                expect(dialog?.kind).to.equal('auth.login');
                expect(dialog?.props?.returnPath).to.equal('/ai-router');
            }
        });
    }
});
