import { setViewport } from '@web/test-runner-commands';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { FRONTEND_ROUTES } from '../../../../apps/frontend/ui/app/frontend-routes.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import { landingAgentsLoadOp, landingDemoSessionOp } from '../../../../apps/frontend/ui/events/resources/landing-demo.resource.js';
import { leadSubmitOp } from '../../../../apps/frontend/ui/events/resources/leads.resource.js';
import '../../../../apps/frontend/ui/app/marketing-pages.js';

describe('Самостоятельная настройка на публичных страницах', function () {
    this.timeout(30000);
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;
    const pages = FRONTEND_ROUTES.filter(({ path }) => path.startsWith('products/') || path.startsWith('solutions/'));
    beforeEach(() => resetPlatformState());
    afterEach(async () => {
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        await setViewport({ width: 1360, height: 900 });
    });

    for (const locale of ['ru', 'en']) {
        it(`инструкции открываются на языке страницы, до входа и без заявки (${locale})`, async () => {
            const prefix = locale === 'en' ? '/en' : '';
            const docs = '/documentation' + prefix;
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            history.replaceState({}, '', prefix + '/');
            await ensureTokensLoaded();
            await setViewport({ width: 320, height: 700 });
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice, leadSubmitOp, landingAgentsLoadOp, landingDemoSessionOp] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
            const container = await fixture<HTMLElement>(html`<main></main>`);
            for (const { key, path, parent } of pages) {
                history.replaceState({}, '', prefix + '/' + path);
                const page = document.createElement(key + '-page');
                container.replaceChildren(page);
                await nextFrame();
                const root = shadow(page);
                const guides = qs(root, '.product-guides');
                const links = Array.from(guides.querySelectorAll<HTMLAnchorElement>('a'));
                expect(links, path).to.have.length(2);
                expect(new Set(links.map(a => a.pathname)).size, path).to.equal(2);
                for (const link of links) {
                    expect(link.pathname, path).to.match(new RegExp('^' + docs + '/scenarios/[a-z-]+/[a-z0-9-]+/$'));
                    expect(link.textContent, path).not.to.match(/\{|guide\d|undefined/);
                    expect(link.clientHeight, path).to.be.at.least(44);
                    expect(link.scrollWidth, path).to.be.at.most(link.clientWidth + 1);
                }
                if (parent === 'product-shop') {
                    expect(qs<HTMLAnchorElement>(root, 'a.setup-guide').href).to.equal(links[0]?.href);
                }
                if (key === 'product-agents') {
                    expect(qs<HTMLAnchorElement>(root, '.marketing-back-link').pathname).to.equal(prefix + '/products/worktracker');
                }
                if (key === 'product-worktracker') expect(links[1]?.pathname).to.contain('operator-takeover-dialog');
                if (key === 'product-wiki') expect(links[1]?.pathname).to.contain('page-version-history');
                if (key === 'product-ai-router') {
                    for (const id of ['router-check-access', 'router-find-charge']) {
                        expect(qs<HTMLAnchorElement>(root, `a[href$="#${id}"]`).pathname).to.equal(docs + '/ai-router/');
                    }
                }
                if (key === 'product-linnex-agent') {
                    for (const selector of ['.marketing-hero-cta', '.marketing-cta']) {
                        qs(root, selector + ' platform-button').click();
                        expect(root.activeElement).to.equal(qs(root, '.marketing-download'));
                    }
                }
                expect(bus.getState().modals.stack, path).to.have.length(0);
            }
        });
    }
});
