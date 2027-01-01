import { setViewport } from '@web/test-runner-commands';
import { CoreEvents } from '@platform/lib/events/index.js';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import { landingAgentsLoadOp, landingDemoSessionOp } from '../../../../apps/frontend/ui/events/resources/landing-demo.resource.js';
import { FRONTEND_ROUTES } from '../../../../apps/frontend/ui/app/frontend-routes.js';
import { demoCards } from '../../../../apps/frontend/ui/components/landing/landing-demo.js';
import { leadSubmitOp } from '../../../../apps/frontend/ui/events/resources/leads.resource.js';
import { FrontendLeadFormModal } from '../../../../apps/frontend/ui/modals/lead-form-modal.js';
import '../../../../apps/frontend/ui/pages/solutions/shop-solutions.js';
import '../../../../apps/frontend/ui/pages/products/product-agents-page.js';
import '../../../../apps/frontend/ui/pages/solutions/lawyer-solution.js';

const solutions = [
    ['restaurant', 'shop', html`<solution-restaurant-page></solution-restaurant-page>`],
    ['coffee-shop', 'shop', html`<solution-coffee-shop-page></solution-coffee-shop-page>`],
    ['flowers', 'shop', html`<solution-flowers-page></solution-flowers-page>`],
    ['lawyer', 'agents', html`<solution-lawyer-page></solution-lawyer-page>`],
] as const;

describe('Отраслевые решения', function () {
    this.timeout(30000);
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    const initialPath = location.href;

    beforeEach(() => resetPlatformState());

    afterEach(() => {
        fixtureCleanup();
        resetPlatformState();
        history.replaceState({}, '', initialPath);
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
    });

    it('Показывает автоматическую локаль в обоих каталогах, фиксированную только в своём', () => {
        const items = ['auto', 'ru', 'en'].map(interface_locale => ({
            flow_id: 'chat', branch_id: 'main', embed_id: interface_locale, interface_locale,
        }));
        for (const locale of ['ru', 'en']) {
            expect(demoCards({ items }, locale).map(item => item.embed_id)).to.deep.equal(['auto', locale]);
        }
    });

    for (const locale of ['ru', 'en']) {
        const prefix = locale === 'en' ? '/en' : '';

        it(`Меню помещается на экране 320 px и возвращает фокус по Escape (${locale})`, async () => {
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            await ensureTokensLoaded();
            await setViewport({ width: 320, height: 740 });
            try {
                const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
                await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
                const header = await fixture<HTMLElement>(html`<landing-header></landing-header>`);
                const root = shadow(header);
                const burger = qs(root, '.burger');
                burger.click();
                await waitUntil(() => burger.getAttribute('aria-expanded') === 'true');
                await document.fonts.ready;
                const menu = qs(root, '.mobile-menu');
                const paths = FRONTEND_ROUTES.map(route => route.path).filter(path => path.startsWith('products/'));
                for (const section of [menu, qs(root, '#landing-products-menu')]) {
                    const cards = section.querySelectorAll<HTMLAnchorElement>('.product-nav-card[href*="/products/"]');
                    expect(cards.length).to.equal(paths.length);
                    for (const [i, card] of Array.from(cards).entries()) {
                        expect(card.pathname).to.equal((locale === 'en' ? '/en/' : '/') + paths[i]);
                        const label = qs(card, '.product-nav-card-title').textContent?.trim();
                        expect(label).to.be.a('string').and.not.empty;
                        expect(label).not.to.contain('header.product_');
                        expect(qs(card, 'img').getAttribute('src')).to.match(/_logo\.svg$/);
                    }
                }
                expect(menu.scrollWidth).to.equal(menu.clientWidth);
                expect(qs(root, '.login-btn').offsetHeight).to.equal(burger.offsetHeight);
                for (const link of menu.querySelectorAll('a')) {
                    expect(link.scrollWidth, link.textContent ?? '').to.be.at.most(link.clientWidth + 1);
                }
                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                await nextFrame();
                expect(burger.getAttribute('aria-expanded')).to.equal('false');
                expect(root.activeElement).to.equal(burger);
            } finally {
                await setViewport({ width: 1360, height: 900 });
            }
        });

        it(`Продукты и оба меню ведут в решения через маршруты SPA (${locale})`, async () => {
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            history.replaceState({}, '', `${prefix}/products/shop`);
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
            const page = await fixture<HTMLElement>(html`<product-shop-page></product-shop-page>`);
            const root = shadow(page);
            const agents = await fixture<HTMLElement>(html`<product-agents-page></product-agents-page>`);
            const agentsRoot = shadow(agents);
            const header = shadow(qs(root, 'landing-header'));
            const events: unknown[] = [];
            bus.subscribeAny((event) => {
                if (event.type === CoreEvents.ROUTER_NAVIGATE_REQUESTED) events.push(event.payload);
            });
            for (const [slug, owner] of solutions) {
                const selector = `a[href="${prefix}/solutions/${slug}"]`;
                expect(root.querySelectorAll(selector)).to.have.length(owner === 'shop' ? 1 : 0);
                expect(agentsRoot.querySelectorAll(selector)).to.have.length(owner === 'agents' ? 1 : 0);
                const card = qs(owner === 'shop' ? root : agentsRoot, selector);
                expect(getComputedStyle(card).borderRadius).to.equal('16px');
                const links = header.querySelectorAll<HTMLAnchorElement>(selector);
                expect(links).to.have.length(2);
                for (const link of links) {
                    const click = new Event('click', { bubbles: true, cancelable: true });
                    link.dispatchEvent(click);
                    expect(click.defaultPrevented).to.equal(true);
                    expect(events.pop()).to.include({ routeKey: `solution-${slug}` });
                }
            }
        });

        it(`Форма выделяет только Shop и сохраняет правки комментария (${locale})`, async () => {
            localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
            const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, leadSubmitOp] });
            await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.landing));
            const form = await fixture<FrontendLeadFormModal>(html`
                <frontend-lead-form-modal .initialProduct=${'shop'} .initialComment=${'QR'}></frontend-lead-form-modal>
            `);
            const root = shadow(form);
            const fields = root.querySelectorAll<HTMLElement & { checked: boolean }>('platform-switch');
            const selected = [...fields].filter((field) => field.checked);
            expect(selected.map((field) => field.getAttribute('aria-label'))).to.deep.equal(['Shop']);
            const comment = qs<HTMLElement & { value: string }>(root, 'platform-field[type="text"]');
            expect(comment.value).to.equal('QR');
            comment.dispatchEvent(new CustomEvent('change', { detail: { value: 'QR 5' } }));
            await form.updateComplete;
            expect(comment.value).to.equal('QR 5');
        });

        for (const [slug, owner, template] of solutions) {
            it(`${slug} — контент, адаптивность и заявка на ${owner} (${locale})`, async () => {
                localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, locale);
                history.replaceState({}, '', `${prefix}/solutions/${slug}`);
                const bus = bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice, leadSubmitOp, landingAgentsLoadOp, landingDemoSessionOp] });
                await waitUntil(() => Boolean(bus.getState().i18n.translations[locale]?.frontend_products));
                await ensureTokensLoaded();
                await setViewport({ width: 1440, height: 1024 });
                const page = await fixture<HTMLElement>(template);
                const root = shadow(page);
                expect(qs<HTMLLinkElement>(document, 'link[rel="canonical"]').href).to.equal(location.href);
                expect(root.querySelectorAll('.marketing-step-item')).to.have.length(4);
                if (slug === 'restaurant') {
                    const scenes = ['model-map', 'kanban-admin', 'menu-import', 'floor-plan', 'kitchen-kds', 'waiter-floor', 'analytics-dashboard'];
                    const shop = ['cafe-grid', 'cafe-product', 'admin-menu', 'admin-builder', 'admin-orders'];
                    const originals = [
                        ...scenes.map(name => `restaurant-${name}${locale === 'en' ? '-en' : ''}.png`),
                        ...shop.map(name => `shop-${name}.png`),
                    ];
                    const images = root.querySelectorAll<HTMLImageElement>('img[src$=".png"]');
                    expect(images).to.have.length(originals.length);
                    for (const name of originals) {
                        const image = qs<HTMLImageElement>(root, `img[src$="/${name}"]`);
                        expect(image.closest('details')).to.equal(null);
                        expect(image.closest('a')?.href).to.equal(image.src);
                        expect(image.alt).not.to.equal('');
                        image.loading = 'eager';
                        image.src = image.src.replace('/static/frontend/assets/', '/apps/frontend/ui/assets/');
                        await image.decode();
                        expect(image.naturalWidth).to.equal(2400);
                        expect(image.naturalHeight).to.equal(1500);
                        expect(image.getBoundingClientRect().width).to.be.greaterThan(0);
                    }
                    expect(root.querySelectorAll('.marketing-cycle > li')).to.have.length(7);
                    expect(root.querySelectorAll('.marketing-comparison tbody tr')).to.have.length(10);
                    expect(root.querySelectorAll('.marketing-economics tbody tr')).to.have.length(5);
                    expect(root.textContent).to.include('47');
                    expect(root.textContent).to.include('25%');
                    expect(root.textContent).to.include(locale === 'ru' ? '300 000 ₽' : '₽300,000');
                    expect(root.textContent).to.include(locale === 'ru' ? '75 000 ₽' : '₽75,000');
                    expect(root.textContent).to.include(locale === 'ru' ? 'Макет' : 'Mockup');
                }
                expect(root.textContent).not.to.match(/(?:restaurant|coffee-shop|flowers|shop|lawyer)\.[a-z_]+/);
                const shots = root.querySelectorAll<HTMLImageElement>('a.marketing-hero-shot img');
                const frames = owner === 'agents' ? ['question', 'details', 'draft'] : ['product', 'cart'];
                expect(shots).to.have.length(frames.length);
                for (const [index, shot] of shots.entries()) {
                    const suffix = owner === 'agents' ? `-${locale}` : '';
                    expect(shot.src).to.include(`/solution-${slug}-${frames[index]}${suffix}.webp`);
                    expect(shot.closest('a')?.href).to.equal(shot.src);
                    expect(shot.alt).not.to.equal('');
                    // Web Test Runner serves source assets directly from the repository.
                    shot.loading = 'eager';
                    shot.src = shot.src.replace('/static/frontend/assets/', '/apps/frontend/ui/assets/');
                    if (owner === 'agents') {
                        const source = qs<HTMLSourceElement>(shot.parentElement!, 'source');
                        expect(source.srcset).to.include(`/solution-${slug}-${frames[index]}${suffix}-mobile.webp`);
                        source.srcset = source.srcset.replace('/static/frontend/assets/', '/apps/frontend/ui/assets/');
                    }
                    await shot.decode();
                    expect(shot.naturalWidth).to.equal(2400);
                    expect(shot.naturalHeight).to.equal(Number(shot.getAttribute('height')));
                }
                for (const width of [1440, 768, 390]) {
                    await setViewport({ width, height: width === 390 ? 844 : 1024 });
                    await nextFrame();
                    if (owner === 'agents') {
                        for (const [index, shot] of shots.entries()) {
                            await shot.decode();
                            const narrow = width === 390 || (width === 768 && index > 0);
                            expect(shot.currentSrc.endsWith('-mobile.webp')).to.equal(narrow);
                            const sizes = narrow ? qs(shot.parentElement!, 'source') : shot;
                            expect(shot.naturalWidth).to.equal(2400);
                            expect(shot.naturalHeight).to.equal(Number(sizes.getAttribute('height')));
                        }
                    }
                    for (const section of root.querySelectorAll('section')) {
                        expect(section.scrollWidth, section.className).to.be.at.most(section.clientWidth + 1);
                    }
                }
                const modalEvents: unknown[] = [];
                bus.subscribeAny((event) => {
                    if (event.type === CoreEvents.UI_MODAL_OPEN) modalEvents.push(event.payload);
                });
                const buttons = root.querySelectorAll<HTMLElement>('.marketing-hero-cta platform-button, .marketing-cta platform-button');
                expect(buttons).to.have.length(2);
                if (owner === 'agents') {
                    expect(buttons.item(0).textContent).to.include(locale === 'ru' ? 'Задать вопрос' : 'Ask a question');
                    buttons.item(1).click();
                } else {
                    for (const button of buttons) button.click();
                }
                expect(modalEvents).to.have.length(owner === 'agents' ? 1 : 2);
                for (const payload of modalEvents) {
                    expect(payload).to.include({ kind: FrontendLeadFormModal.modalKind });
                    expect(payload).to.have.nested.property('props.initialProduct', owner);
                    expect(payload).to.have.nested.property('props.initialComment').that.is.a('string').and.not.empty;
                }
            });
        }
    }
});
