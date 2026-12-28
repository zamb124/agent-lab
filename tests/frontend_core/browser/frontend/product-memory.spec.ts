import { setViewport } from '@web/test-runner-commands';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import '../../../../apps/frontend/ui/pages/products/product-memory-page.js';

describe('Linnex Memory', function () {
    this.timeout(30000);
    beforeEach(() => resetPlatformState());
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;

    afterEach(async () => {
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        await setViewport({ width: 1360, height: 900 });
    });

    it('returns to the memory catalog after login without opening the creation form', async () => {
        localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, 'ru');
        history.replaceState({}, '', '/products/memory');
        await ensureTokensLoaded();
        const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
        await waitUntil(() => Boolean(bus.getState().i18n.translations.ru?.frontend_products));
        const page = await fixture<HTMLElement>(html`<product-memory-page></product-memory-page>`);
        qs(shadow(page), '.open-catalog').click();
        await waitUntil(() => bus.getState().modals.stack.length === 1);
        const login = bus.getState().modals.stack[0];
        expect(login?.kind).to.equal('auth.login');
        expect(login?.props?.returnPath).to.match(/\/networkle\/memory$/);
    });

    for (const locale of ['ru', 'en']) {
        it(`показывает смену срока, источник и границы ответа (${locale})`, async () => {
            const prefix = locale === 'en' ? '/en' : '';
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            history.replaceState({}, '', `${prefix}/products/memory`);
            await ensureTokensLoaded();
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
            const page = await fixture<HTMLElement>(html`<product-memory-page></product-memory-page>`);
            const root = shadow(page);
            expect(root.querySelectorAll('h1')).to.have.length(1);
            expect(qs(root, '.signal').textContent).to.contain('19');
            expect(qs(root, '.subject s').textContent).to.contain('12');
            expect(qs(root, '.timeline details[open] p').textContent).to.contain('19');
            qs(root, '.quick platform-button').click();
            await nextFrame();
            expect(root.activeElement).to.equal(qs(root, 'networkle-memory-connect'));
            const connect = shadow(qs(root, 'networkle-memory-connect'));
            const snippet = () => shadow(qs(connect, 'networkle-memory-code'));
            expect(connect.querySelector('[data-protocol="test"]')).to.equal(null);
            expect(qs(snippet(), 'code').textContent).to.equal(new URL('/mcp', location.origin).href);
            expect(qs(snippet(), '[data-copy]').textContent).to.include(locale === 'ru' ? 'адрес' : 'URL');
            const installers = [...connect.querySelectorAll<HTMLAnchorElement>('.editors a')];
            expect(installers.length).to.be.at.least(4);
            for (const link of installers) {
                const url = new URL(link.href);
                expect(url.pathname).to.equal('/frontend/api/public/mcp/install');
                expect(link.textContent).to.include(url.searchParams.get('editor'));
            }
            qs(connect, '[data-protocol="api"]').click();
            await nextFrame();
            expect(qs(snippet(), 'code').textContent).to.include('/networkle/api/v1/memory/catalog');
            expect(qs(snippet(), 'code').textContent).to.include('PLATFORM_TOKEN');
            expect(connect.querySelector('.editors')).to.equal(null);
            const keyLink = qs(connect, 'a');
            expect(keyLink.getAttribute('href')).to.match(/\/api-keys\?create=memory$/);
            expect(keyLink.getAttribute('target')).to.equal('_blank');
            qs(connect, '[data-protocol="mcp"]').click();
            await nextFrame();
            window.scrollTo(0, 0);
            const numbers = new Intl.NumberFormat(locale);
            expect([...root.querySelectorAll('.trial dd')].map(node => node.textContent))
                .to.deep.equal([1000, 100, 50].map(value => numbers.format(value)));
            expect(qs(root, '.trial a').getAttribute('href')).to.equal(`/documentation${prefix}/memory/api/#limits`);
            expect(qs(root, '.quick a').getAttribute('href')).to.equal(`/documentation${prefix}/memory/`);
            expect(shadow(qs(root, 'landing-header')).querySelectorAll(`a[href="${prefix}/products/memory"]`)).to.have.length(2);
            for (const width of [1440, 768, 390, 320]) {
                await setViewport({ width, height: width > 390 ? 1024 : 844 });
                await document.fonts.ready;
                await nextFrame();
                const graph = qs(root, '.graph svg');
                expect(graph.getBoundingClientRect().width).to.be.greaterThan(0);
                expect(getComputedStyle(qs(root, '.graph .downlink')).display === 'none').to.equal(width > 760);
                expect(page.scrollWidth).to.be.at.most(page.clientWidth + 1);
            }
            const items = root.querySelectorAll<HTMLDetailsElement>('.marketing-faq-list > details');
            expect(items).to.have.length(6);
            for (const item of items) {
                const trigger = qs(item, 'summary');
                expect(getComputedStyle(item).borderTopWidth).to.equal('1px');
                expect(getComputedStyle(item).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
                expect(getComputedStyle(trigger).listStyleType).to.equal('none');
                expect(trigger.getBoundingClientRect().height).to.be.at.least(44);
                trigger.click();
                expect(item.open).to.equal(true);
                expect(qs(item, 'p').getBoundingClientRect().height).to.be.greaterThan(0);
                trigger.click();
                expect(item.open).to.equal(false);
            }
            const question = qs(root, '.timeline h2').textContent;
            const modes = root.querySelectorAll<HTMLElement>('.compare platform-button');
            expect(modes).to.have.length(2);
            modes[0]?.click();
            await nextFrame();
            expect(qs(root, '.timeline h2').textContent).to.equal(question);
            expect(qs(root, '.signal strong').textContent).to.equal(locale === 'ru' ? 'Нет даты' : 'No date');
            expect(qs(root, '.timeline .row p').textContent).not.to.include('19');
            expect(qs(root, '.timeline details p').textContent).not.to.include('19');
            expect(modes[0]?.getAttribute('aria-pressed')).to.equal('true');
            expect(page.scrollWidth).to.be.at.most(page.clientWidth + 1);
            modes[1]?.click();
            await nextFrame();
            expect(qs(root, '.timeline .row p').textContent).to.include('19');
            expect(qs(root, '.timeline details p').textContent).to.include('19');
            modes[0]?.click();
            await nextFrame();
            qs(root, '.timeline summary').click();
            qs(root, '.subject').click();
            await nextFrame();
            expect(qs(root, '.signal').textContent).to.contain('12');
            expect(qs(root, '.timeline details[open] p').textContent).to.contain('12');
            expect(root.querySelector('.subject s')).to.equal(null);
            for (const value of ['19', '19', locale === 'ru' ? 'Уточнить' : 'Ask first', '12']) {
                qs(root, '.row + .row platform-button').click();
                await nextFrame();
                expect(qs(root, '.signal').textContent).to.include(value);
                if (value === '19') expect(qs(root, '.timeline details').textContent).to.include('19');
            }
            qs(root, '.moment').click();
            await nextFrame();
            expect(qs(root, '.signal').textContent).to.contain('19');
            const records = root.querySelectorAll<HTMLElement>('.nodes button');
            expect(records).to.have.length(5);
            for (const [index, node] of records.entries()) {
                node.click();
                await nextFrame();
                expect(node.getAttribute('aria-pressed')).to.equal('true');
                expect(root.querySelectorAll('.reading article:not([hidden])')).to.have.length(1);
                expect(root.querySelectorAll('.reading article')[index]?.hasAttribute('hidden')).to.equal(false);
                expect(root.querySelectorAll('.graph svg g')[index]?.classList.contains('active')).to.equal(true);
                expect(qs(root, '.reading article:not([hidden]) p').textContent?.length).to.be.greaterThan(55);
            }
            qs(root, '.memory-block .choices platform-button:nth-child(3)').click();
            await nextFrame();
            expect(qs(root, '.marketing-hero-shot img').getAttribute('src')).to.contain('memory-entity');
            const shot = qs<HTMLImageElement>(root, '.tour img');
            qs(root, '.tour .magnify').click();
            await nextFrame();
            expect(qs(root, '.tour figure').hasAttribute('data-overview')).to.equal(true);
            for (const index of [3, 4, 1, 2]) {
                expect(qs(root, '.tour figure').getAttribute('data-shot')).to.equal(String(index));
                expect(qs(root, '.tour figcaption strong').textContent?.length).to.be.greaterThan(25);
                shot.scrollIntoView({ block: 'center' });
                await shot.decode();
                expect(shot.naturalWidth).to.be.at.least(1000);
                expect(qs<HTMLAnchorElement>(root, '.tour-footer a').href).to.equal(shot.src);
                expect(page.scrollWidth).to.be.at.most(page.clientWidth + 1);
                qs(root, '.tour .continue').click();
                await nextFrame();
            }
            qs(root, '.tour .magnify').click();
            await nextFrame();
            const frame = qs(root, '.tour .frame');
            expect(frame.scrollWidth).to.be.greaterThan(frame.clientWidth);
            expect(frame.scrollLeft).to.be.greaterThan(0);
            expect(frame.tabIndex).to.equal(0);
            qs(root, '.actions platform-button').click();
            await waitUntil(() => bus.getState().modals.stack.length === 1);
            const login = bus.getState().modals.stack[0];
            expect(login?.kind).to.equal('auth.login');
            expect(login?.props?.returnPath).to.match(/\/networkle\/namespaces\?create=memory$/);
        });
    }
});
