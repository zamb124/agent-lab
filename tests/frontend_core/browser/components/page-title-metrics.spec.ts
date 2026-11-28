/**
 * Заголовок страницы один: page-header и шапка витрины
 * одного размера, веса и трекинга.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import shopEn from '../../../../core/i18n/translations/en/shop.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/shop/ui/components/shop-page-head.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/page-title-metrics.png';

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedShop() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, shop: shopEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'shop' },
        { source: 'system' },
    );
}

function titleEl(hostId: string): HTMLElement {
    const host = document.querySelector(hostId);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${hostId} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${hostId} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return {
        size: style.fontSize,
        weight: style.fontWeight,
        tracking: style.letterSpacing,
    };
}

describe('page title metrics', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('shop');
        bootstrapTestBus();
        seedShop();
        await loadTokens();
        await setViewport({ width: 2600, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовки задач, склада и витрины одного кегля', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="title-stage" style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:stretch;">
                <platform-island style="display:block;width:800px;height:240px;">
                    <page-header id="tasks" title="Задачи" subtitle="Остров"></page-header>
                </platform-island>
                <platform-island style="display:block;width:800px;height:240px;">
                    <page-header id="stock" title="Склад" subtitle="Каркас склада"></page-header>
                </platform-island>
                <platform-island style="display:block;width:800px;height:240px;">
                    <shop-page-head
                        id="shop"
                        shop-id="shop_test"
                        section="Меню"
                        .shop=${{ shop_id: 'shop_test', name: 'Столовая', slug: 'stolovaya', status: 'published' }}
                    ></shop-page-head>
                </platform-island>
            </div>
        `);
        await waitUntil(() => titleEl('#tasks').textContent === 'Задачи' && titleEl('#shop').textContent === 'Столовая', 'titles ready', { timeout: 4000 });
        seedShop();

        const tasks = metrics(titleEl('#tasks'));
        const stock = metrics(titleEl('#stock'));
        const shop = metrics(titleEl('#shop'));
        expect(tasks.size).to.equal(stock.size);
        expect(tasks.size).to.equal(shop.size);
        expect(tasks.weight).to.equal(stock.weight);
        expect(tasks.weight).to.equal(shop.weight);
        expect(tasks.tracking).to.equal(stock.tracking);
        expect(tasks.tracking).to.equal(shop.tracking);
        expect(tasks.size).to.not.equal('0px');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
