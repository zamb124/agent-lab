/**
 * Загрузка файла меню: кнопка показывает «Uploading…», отказ не запускает разбор
 * и оставляет черновик. Причина — текст ответа сервера.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import {
    shopAiDescribeBatchOp,
    shopAiEnhancePhotoOp,
    shopAiGeneratePhotoOp,
    shopBadgeIconsListOp,
    shopCategoriesListOp,
    shopCategoriesReorderOp,
    shopCategoryCreateOp,
    shopCategoryRemoveOp,
    shopCategoryUpdateOp,
    shopMenuImportDiscardOp,
    shopMenuImportGetOp,
    shopMenuImportPublishOp,
    shopMenuImportStartOp,
    shopMenuImportUpdateOp,
    shopProductRemoveOp,
    shopProductUpdateOp,
    shopProductsListOp,
    shopProductsReorderOp,
    shopShopsResource,
    shopUpdateOp,
} from '../../../../apps/shop/ui/events/resources/shop.resource.js';
import shopEn from '../../../../core/i18n/translations/en/shop.json' with { type: 'json' };
import '../../../../apps/shop/ui/pages/shop-menu-page.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/shop-menu-upload-pending.png';
const SHOT_FAILED = '/tmp/shop-menu-upload-failed.png';
const SHOP_ID = 'shop_test';
const FAILURE = 'menu file rejected';
const DISH = 'Борщ';

const DRAFT = {
    shop_id: SHOP_ID,
    status: 'ready',
    failure_reason: '',
    items: [{
        item_id: 'item-borscht',
        section_name: 'Супы',
        name: DISH,
        description: 'Со сметаной',
        price_minor: 35000,
        portion: '300 г',
        nutrition: { kcal: 180 },
        nutrition_is_per_100g: false,
        ingredients: ['свёкла'],
        allergens: [],
        photo_file_id: null,
        matched_product_id: null,
    }],
};

const FACTORIES = [
    shopShopsResource,
    shopUpdateOp,
    shopBadgeIconsListOp,
    shopCategoriesListOp,
    shopProductsListOp,
    shopCategoryCreateOp,
    shopCategoryUpdateOp,
    shopCategoryRemoveOp,
    shopCategoriesReorderOp,
    shopProductUpdateOp,
    shopProductRemoveOp,
    shopProductsReorderOp,
    shopMenuImportGetOp,
    shopMenuImportStartOp,
    shopMenuImportUpdateOp,
    shopMenuImportPublishOp,
    shopMenuImportDiscardOp,
    shopAiDescribeBatchOp,
    shopAiEnhancePhotoOp,
    shopAiGeneratePhotoOp,
    platformFileCreateOp,
];

const realRequest = platformWs.request;
const realFetch = window.fetch.bind(window);
let startCalls = 0;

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

function seedShopTranslations() {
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

function pageRoot(): TestEl {
    const page = document.querySelector('shop-menu-page');
    if (!(page instanceof HTMLElement)) throw new Error('menu page required');
    return page as TestEl;
}

function requestUrl(input: RequestInfo | URL): string {
    if (typeof input === 'string') return input;
    if (input instanceof URL) return input.href;
    return input.url;
}

async function shootUpload(path: string) {
    const actions = qs(shadow(pageRoot()), '.panel-actions');
    const name = qs<TestEl>(qs(shadow(pageRoot()), '.import-card'), 'platform-field');
    actions.scrollIntoView({ block: 'start' });
    const top = actions.getBoundingClientRect();
    const bottom = name.getBoundingClientRect();
    const x = Math.min(top.x, bottom.x);
    const y = top.y;
    const width = Math.max(top.right, bottom.right) - x;
    const height = bottom.bottom - y;
    if (width < 80 || height < 40) throw new Error('upload frame has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, x),
        y: Math.max(0, y),
        width,
        height,
    });
}

describe('shop menu upload failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        startCalls = 0;
        resetPlatformState();
        setDefaultI18nNamespace('shop');
        platformWs.request = (opts) => {
            if (opts.type === 'shop/menu_import/start_requested') {
                startCalls += 1;
                return Promise.reject(new WsTransportError('import start must not run', 'unavailable'));
            }
            if (opts.type === 'shop/menu_import/get_requested') {
                return Promise.resolve(DRAFT);
            }
            if (opts.type === 'shop/shops/list_requested') {
                return Promise.resolve({
                    items: [{ shop_id: SHOP_ID, name: 'Столовая', slug: 'stolovaya', status: 'published', badges: [], features: {} }],
                    total: 1,
                });
            }
            if (opts.type === 'shop/categories/list_requested') {
                return Promise.resolve({
                    items: [{ shop_category_id: 'soups', parent_id: null, name: 'Супы', sort: 0, is_active: true }],
                    total: 1,
                });
            }
            if (opts.type === 'shop/products/list_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
            const url = requestUrl(input);
            if (url.includes('upload-config') || url.includes('/files/uploads')) {
                return new Promise((resolve) => {
                    setTimeout(() => {
                        resolve(new Response(JSON.stringify({ detail: FAILURE }), {
                            status: 503,
                            headers: { 'content-type': 'application/json' },
                        }));
                    }, 1200);
                });
            }
            return realFetch(input, init);
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedShopTranslations();
        await loadTokens();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('отказ загрузки не запускает разбор и оставляет борщ', async () => {
        const page = await fixture<TestEl>(html`<shop-menu-page shop-id=${SHOP_ID}></shop-menu-page>`);
        await elementUpdated(page);
        seedShopTranslations();
        await waitUntil(() => shadow(pageRoot()).textContent?.includes('Import menu') === true, 'menu page', { timeout: 4000 });
        const opener = [...shadow(pageRoot()).querySelectorAll('platform-button')].find((button) => {
            return button.textContent?.includes('Import menu') === true;
        });
        if (!(opener instanceof HTMLElement)) throw new Error('import button required');
        opener.click();
        await waitUntil(() => shadow(pageRoot()).textContent?.includes('Супы') === true, 'draft open', { timeout: 4000 });
        seedShopTranslations();
        const name = qs<TestEl>(qs(shadow(pageRoot()), '.import-card'), 'platform-field');
        expect(name.value).to.equal(DISH);

        const input = qs<HTMLInputElement>(shadow(pageRoot()), '#menu-import-files');
        const transfer = new DataTransfer();
        transfer.items.add(new File(['меню'], 'меню.pdf', { type: 'application/pdf' }));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', { bubbles: true }));

        await waitUntil(
            () => shadow(pageRoot()).textContent?.includes('Uploading…') === true,
            'uploading',
            { timeout: 4000 },
        );
        seedShopTranslations();
        expect(shadow(pageRoot()).textContent).to.include('Супы');
        expect(name.value).to.equal(DISH);
        expect(startCalls).to.equal(0);
        await shootUpload(SHOT_PENDING);

        await waitUntil(
            () => shadow(pageRoot()).textContent?.includes(FAILURE) === true,
            'upload failure visible',
            { timeout: 4000 },
        );
        seedShopTranslations();
        expect(startCalls).to.equal(0);
        expect(name.value).to.equal(DISH);
        expect(shadow(pageRoot()).textContent).to.include('Супы');
        expect(qs(shadow(pageRoot()), '[data-menu-upload-error]').textContent).to.include(FAILURE);
        expect(shadow(pageRoot()).textContent).to.include('Read menu');
        await shootUpload(SHOT_FAILED);
    });
});
