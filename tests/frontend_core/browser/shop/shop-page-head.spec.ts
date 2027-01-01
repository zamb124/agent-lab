/**
 * shop-page-head: контекстная шапка внутренних страниц конструктора —
 * имя магазина, раздел, крошки «Магазины / имя / раздел», статус,
 * ссылка на витрину; интеграция на orders/promos/home.
 */

import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { expectControlSpacing, expectToolbarGeometry } from '../helpers/control-geometry.js';
import { ensureTokensLoaded } from '../helpers/dom.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import {
    shopShopsResource,
    shopUpdateOp,
    shopCreateOp,
    shopPublishOp,
    shopSuspendOp,
    shopOrdersListOp,
    shopOrderSetStatusOp,
    shopPromosListOp,
    shopPromoCreateOp,
    shopPromoUpdateOp,
    shopPromoRemoveOp,
    shopProductsListOp,
    shopAiAutofillOp,
    shopDemosSeedOp,
    shopShelvesListOp, shopBannersListOp, shopShelfRemoveOp, shopShelvesReorderOp,
    shopBannerRemoveOp, shopBannersReorderOp, shopLoyaltyProgramGetOp, shopLoyaltyProgramSetOp,
} from '../../../../apps/shop/ui/events/resources/shop.resource.js';
import '../../../../apps/shop/ui/components/shop-page-head.js';
import '../../../../apps/shop/ui/pages/shop-orders-page.js';
import '../../../../apps/shop/ui/pages/shop-promos-page.js';
import '../../../../apps/shop/ui/pages/shop-home-page.js';
import '../../../../apps/shop/ui/pages/shop-builder-page.js';

const FACTORIES = [
    shopShopsResource,
    shopUpdateOp,
    shopCreateOp,
    shopPublishOp,
    shopSuspendOp,
    shopOrdersListOp,
    shopOrderSetStatusOp,
    shopPromosListOp,
    shopPromoCreateOp,
    shopPromoUpdateOp,
    shopPromoRemoveOp,
    shopProductsListOp,
    shopAiAutofillOp,
    shopDemosSeedOp,
    shopShelvesListOp, shopBannersListOp, shopShelfRemoveOp, shopShelvesReorderOp,
    shopBannerRemoveOp, shopBannersReorderOp, shopLoyaltyProgramGetOp, shopLoyaltyProgramSetOp,
];

const SHOP_ROUTES = [
    { key: 'shop_home', path: '', titleKey: 'routes.shop_home' },
    { key: 'shop_menu', path: ':shopId/menu', parent: 'shop_home', titleKey: 'routes.shop_menu' },
    { key: 'shop_builder', path: ':shopId/builder', parent: 'shop_home', titleKey: 'routes.shop_builder' },
    { key: 'shop_orders', path: ':shopId/orders', parent: 'shop_home', titleKey: 'routes.shop_orders' },
    { key: 'shop_promos', path: ':shopId/promos', parent: 'shop_home', titleKey: 'routes.shop_promos' },
    { key: 'shop_settings', path: ':shopId/settings', parent: 'shop_home', titleKey: 'routes.shop_settings' },
];

const PUBLISHED = { shop_id: 'shop_test', name: 'МОЙ МАГАЗ', slug: 'moy-magaz', status: 'published' };
const DRAFT = { shop_id: 'shop_test', name: 'МОЙ МАГАЗ', slug: 'moy-magaz', status: 'draft' };

type TestEl = HTMLElement & { shadowRoot: ShadowRoot } & Record<string, unknown>;

function shadow(el: TestEl): ShadowRoot {
    return el.shadowRoot;
}

function seedRouter(routeKey: string) {
    const bus = getPlatformBus();
    bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, { routes: SHOP_ROUTES });
    bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey, params: { shopId: 'shop_test' } });
}

function seedShop(row: Record<string, unknown>) {
    getPlatformBus().dispatch('shop/shops/list_loaded', { items: [row], total: 1 });
}

function crumbLabels(el: TestEl): string[] {
    const crumbs = el.shadowRoot.querySelector('platform-breadcrumbs') as TestEl;
    return [...crumbs.shadowRoot.querySelectorAll('.breadcrumb-item')].map((n) => (n.textContent ?? '').trim());
}

describe('shop-page-head: компонент', () => {
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('shop', { factories: FACTORIES });
    });

    it('показывает имя, раздел, статус и крошки «Магазины / имя / раздел»', async () => {
        seedRouter('shop_menu');
        const el = await fixture<TestEl>(html`
            <shop-page-head .shop=${PUBLISHED} shop-id="shop_test" section="Меню"></shop-page-head>
        `);
        await elementUpdated(el);
        expect(shadow(el).querySelector('page-header')?.shadowRoot?.querySelector('h1')!.textContent).to.contain('МОЙ МАГАЗ');
        expect(shadow(el).querySelector('.section-label')!.textContent).to.contain('Меню');
        expect(shadow(el).querySelector('.status')!.textContent).to.contain('Опубликован');
        expect(crumbLabels(el)).to.deep.equal(['Магазины', 'МОЙ МАГАЗ', 'Меню']);
    });

    it('published: ссылка на витрину ведёт на /public/s/<slug>', async () => {
        seedRouter('shop_menu');
        const el = await fixture<TestEl>(html`
            <shop-page-head .shop=${PUBLISHED} shop-id="shop_test" section="Меню"></shop-page-head>
        `);
        await elementUpdated(el);
        const link = shadow(el).querySelector('a.storefront') as HTMLAnchorElement | null;
        expect(link).to.exist;
        expect(link!.href).to.contain('/shop/api/v1/public/s/moy-magaz');
        expect(link!.target).to.equal('_blank');
    });

    it('draft: ссылки на витрину нет, статус «Черновик»', async () => {
        seedRouter('shop_menu');
        const el = await fixture<TestEl>(html`
            <shop-page-head .shop=${DRAFT} shop-id="shop_test" section="Меню"></shop-page-head>
        `);
        await elementUpdated(el);
        expect(shadow(el).querySelector('a.storefront')).to.equal(null);
        expect(shadow(el).querySelector('.status')!.textContent).to.contain('Черновик');
    });

    it('без магазина: заголовок — раздел, крошки без trail-сегмента', async () => {
        seedRouter('shop_orders');
        const el = await fixture<TestEl>(html`
            <shop-page-head .shop=${null} shop-id="shop_test" section="Заказы"></shop-page-head>
        `);
        await elementUpdated(el);
        expect(shadow(el).querySelector('page-header')?.shadowRoot?.querySelector('h1')!.textContent).to.contain('Заказы');
        expect(shadow(el).querySelector('.section-label')).to.equal(null);
        expect(crumbLabels(el)).to.deep.equal(['Магазины', 'Заказы']);
    });

    it('клик по крошке с именем ведёт в меню этого магазина', async () => {
        seedRouter('shop_orders');
        const el = await fixture<TestEl>(html`
            <shop-page-head .shop=${PUBLISHED} shop-id="shop_test" section="Заказы"></shop-page-head>
        `);
        await elementUpdated(el);
        const events: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeAny((event: { type: string; payload: unknown }) => events.push(event));

        const crumbs = shadow(el).querySelector('platform-breadcrumbs') as TestEl;
        const buttons = crumbs.shadowRoot.querySelectorAll('button.breadcrumb-item');
        (buttons[1] as HTMLButtonElement).click();

        const navigate = events.find((e) => e.type === CoreEvents.ROUTER_NAVIGATE_REQUESTED);
        expect(navigate).to.exist;
        expect(navigate!.payload).to.deep.equal({ routeKey: 'shop_menu', params: { shopId: 'shop_test' } });
    });
});

describe('shop-page-head: интеграция на страницах', () => {
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('shop', { factories: FACTORIES });
    });

    it('builder: у баннера и подборки одинаковые действия и остаётся место для названия', async () => {
        await ensureTokensLoaded();
        seedRouter('shop_builder');
        const page = await fixture<TestEl>(html`<shop-builder-page shop-id="shop_test"></shop-builder-page>`);
        const title = 'Новая коллекция '.repeat(5);
        const moves: number[] = [];
        Object.assign(page, {
            _shelves: () => [{ title, is_active: true, kind: 'manual', layout: 'grid' }],
            _banners: () => [{ title, is_active: true, subtitle: 'Описание', image_file_id: null }],
            _moveShelf: (_: unknown, step: number) => moves.push(step),
            _moveBanner: (_: unknown, step: number) => moves.push(step),
        });
        seedShop(DRAFT);
        await elementUpdated(page);
        await elementUpdated(page);
        const rows = shadow(page).querySelectorAll<HTMLElement>('.feed-row');
        expect(rows.length).to.equal(2);
        for (const row of rows) {
            row.style.cssText = 'box-sizing: border-box; width: 260px';
            const buttons = [...row.querySelectorAll('button')];
            expect(buttons.length).to.equal(4);
            expectToolbarGeometry(buttons);
            expectControlSpacing(buttons, 4);
            expect(row.scrollWidth).to.equal(row.clientWidth);
            expect(row.querySelector<HTMLElement>('.finfo')!.offsetWidth).to.be.at.least(128);
            buttons[0]!.click();
            buttons[1]!.click();
        }
        expect(moves).to.deep.equal([-1, 1, -1, 1]);
    });

    it('builder: повторный выбор единицы награды сохраняет введённое число', async () => {
        await ensureTokensLoaded();
        seedRouter('shop_builder');
        const page = await fixture<TestEl>(html`<shop-builder-page shop-id="shop_test"></shop-builder-page>`);
        seedShop({ ...DRAFT, features: { loyalty: true } });
        await elementUpdated(page);
        await elementUpdated(page);
        const unit = shadow(page).querySelector<TestEl>('.rpair platform-segmented-control')!;
        const amount = shadow(page).querySelector<TestEl>('.rpair platform-field')!;
        amount.dispatchEvent(new CustomEvent('change', { detail: { value: '750' } }));
        await elementUpdated(page);
        const [rubles, percent] = shadow(unit).querySelectorAll('button');
        rubles!.click();
        await elementUpdated(page);
        expect(amount.value).to.equal('750');
        percent!.click();
        await elementUpdated(page);
        expect(amount.value).to.equal('10');
        expect(percent!.getAttribute('aria-pressed')).to.equal('true');
    });

    it('orders: шапка показывает имя текущего магазина из коллекции', async () => {
        seedRouter('shop_orders');
        const el = await fixture<TestEl>(html`<shop-orders-page shop-id="shop_test"></shop-orders-page>`);
        seedShop(PUBLISHED);
        await elementUpdated(el);
        const head = shadow(el).querySelector('shop-page-head') as TestEl;
        expect(head).to.exist;
        await elementUpdated(head);
        expect(head.shadowRoot.querySelector('page-header')?.shadowRoot?.querySelector('h1')!.textContent).to.contain('МОЙ МАГАЗ');
        expect(crumbLabels(head)).to.deep.equal(['Магазины', 'МОЙ МАГАЗ', 'Заказы']);
    });

    it('keeps promotion commands together on a narrow card', async () => {
        await ensureTokensLoaded();
        seedRouter('shop_promos');
        const el = await fixture<TestEl>(html`<shop-promos-page style="display:block;width:320px" shop-id="shop_test"></shop-promos-page>`);
        el._promos = () => [{
            name: 'Бесплатная доставка', action: { type: 'free_delivery' }, condition: {},
            window: { from: '10:00' }, is_active: false, stacking: 'exclusive',
        }];
        seedShop(PUBLISHED);
        await elementUpdated(el);
        const card = shadow(el).querySelector<HTMLElement>('.promo')!;
        const controls = [...card.querySelectorAll('platform-button')].map(btn => btn.shadowRoot!.querySelector('button')!);
        expectToolbarGeometry(controls);
        expect(controls[0]!.getBoundingClientRect().y).to.equal(controls[1]!.getBoundingClientRect().y);
        expect(card.scrollWidth).to.be.at.most(card.clientWidth);
        expect(getComputedStyle(card).flexDirection).to.equal('row');
    });

    it('promos: шапка показывает имя текущего магазина и раздел', async () => {
        seedRouter('shop_promos');
        const el = await fixture<TestEl>(html`<shop-promos-page shop-id="shop_test"></shop-promos-page>`);
        seedShop(PUBLISHED);
        await elementUpdated(el);
        const head = shadow(el).querySelector('shop-page-head') as TestEl;
        expect(head).to.exist;
        await elementUpdated(head);
        expect(head.shadowRoot.querySelector('page-header')?.shadowRoot?.querySelector('h1')!.textContent).to.contain('МОЙ МАГАЗ');
        expect(crumbLabels(head)).to.deep.equal(['Магазины', 'МОЙ МАГАЗ', 'Акции']);
    });

    it('home: «Меню» — primary, разделы магазина — icon-only secondary', async () => {
        await ensureTokensLoaded();
        seedRouter('shop_home');
        const el = await fixture<TestEl>(html`<shop-home-page></shop-home-page>`);
        seedShop(DRAFT);
        await elementUpdated(el);
        const primary = shadow(el).querySelector('.actions platform-button.primary') as TestEl;
        expect(primary, 'primary-кнопка меню').to.exist;
        expect(primary.getAttribute('variant')).to.equal('primary');
        const navOps = [...shadow(el).querySelectorAll('.nav-ops platform-button')] as TestEl[];
        expectToolbarGeometry([primary, ...navOps].map(btn => shadow(btn).querySelector('button')!));
        expect(navOps.length).to.equal(3);
        for (const btn of navOps) {
            expect(btn.getAttribute('variant')).to.equal('secondary');
            expect(btn.hasAttribute('icon-only')).to.equal(true);
        }
    });
});
