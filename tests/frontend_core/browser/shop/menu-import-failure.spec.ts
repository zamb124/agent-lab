/**
 * Импорт меню: старт и правка строки показывают намерение и текст отказа.
 * Черновик блюда не подменяется до ответа сервера.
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
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_START_PENDING = '/tmp/shop-menu-import-start-pending.png';
const SHOT_START_FAILED = '/tmp/shop-menu-import-start-failed.png';
const SHOT_ITEM_PENDING = '/tmp/shop-menu-import-item-pending.png';
const SHOT_ITEM_FAILED = '/tmp/shop-menu-import-item-failed.png';
const SHOP_ID = 'shop_test';
const START_FAILURE = 'menu file rejected';
const ITEM_FAILURE = 'dish name rejected';
const CONFIRMED_NAME = 'Борщ';
const PENDING_NAME = 'Борщ домашний';

const DRAFT = {
    shop_id: SHOP_ID,
    status: 'ready',
    failure_reason: '',
    items: [{
        item_id: 'item-borscht',
        section_name: 'Супы',
        name: CONFIRMED_NAME,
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

function readButton(): TestEl & { loading: boolean } {
    const found = [...shadow(pageRoot()).querySelectorAll('platform-button')].find((button) => {
        return button.textContent?.includes('Read menu') === true;
    });
    if (!(found instanceof HTMLElement)) throw new Error('read menu button required');
    return found as TestEl & { loading: boolean };
}

function nameField(): TestEl {
    return qs<TestEl>(qs(shadow(pageRoot()), '.import-card'), 'platform-field');
}

async function shoot(selector: string, path: string) {
    const node = qs(shadow(pageRoot()), selector);
    node.scrollIntoView({ block: 'center' });
    const box = node.getBoundingClientRect();
    if (box.width < 80 || box.height < 40) throw new Error(`${selector} has no box`);
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, box.x),
        y: Math.max(0, box.y),
        width: box.width,
        height: box.height,
    });
}

async function shootStart(path: string) {
    const actions = qs(shadow(pageRoot()), '.panel-actions');
    const name = nameField();
    actions.scrollIntoView({ block: 'start' });
    const top = actions.getBoundingClientRect();
    const bottom = name.getBoundingClientRect();
    const x = Math.min(top.x, bottom.x);
    const y = top.y;
    const width = Math.max(top.right, bottom.right) - x;
    const height = bottom.bottom - y;
    if (width < 80 || height < 40) throw new Error('import start frame has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, x),
        y: Math.max(0, y),
        width,
        height,
    });
}

describe('shop menu import failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('shop');
        platformWs.request = (opts) => {
            if (opts.type === 'shop/menu_import/start_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(START_FAILURE, 'unavailable')), 400);
                });
            }
            if (opts.type === 'shop/menu_import/update_item_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(ITEM_FAILURE, 'unavailable')), 400);
                });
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
        bootstrapTestBus({ factories: FACTORIES });
        seedShopTranslations();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 1200 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ старта и правки оставляет борщ и показывает текст транспорта', async () => {
        const page = await fixture<TestEl>(html`<shop-menu-page shop-id=${SHOP_ID}></shop-menu-page>`);
        await elementUpdated(page);
        seedShopTranslations();
        await waitUntil(() => shadow(pageRoot()).textContent?.includes('Import menu') === true);
        seedShopTranslations();

        const opener = [...shadow(pageRoot()).querySelectorAll('platform-button')].find((button) => {
            return button.textContent?.includes('Import menu') === true;
        });
        if (!(opener instanceof HTMLElement)) throw new Error('import button required');
        opener.click();
        await waitUntil(() => shadow(pageRoot()).textContent?.includes('Супы') === true);
        seedShopTranslations();

        getPlatformBus().dispatch(shopMenuImportStartOp.events.REQUESTED, {
            shop_id: SHOP_ID,
            file_ids: ['file-menu'],
        });
        await waitUntil(() => readButton().loading === true && shadow(pageRoot()).textContent?.includes('Starting the read…') === true);
        seedShopTranslations();
        expect(shadow(pageRoot()).textContent).to.include('Супы');
        await shootStart(SHOT_START_PENDING);

        await waitUntil(() => shadow(pageRoot()).textContent?.includes(START_FAILURE) === true);
        seedShopTranslations();
        expect(qs(shadow(pageRoot()), '.panel .import-error').textContent).to.include(START_FAILURE);
        expect(readButton().loading).to.equal(false);
        expect(shadow(pageRoot()).textContent).to.include('Супы');
        await shootStart(SHOT_START_FAILED);
        const choices = [...shadow(pageRoot()).querySelectorAll<HTMLButtonElement>('.import-card .allergens button')];
        expect(choices).to.have.length(14);
        expect(new Set(choices.map(button => button.offsetHeight)).size).to.equal(1);
        for (const button of choices) {
            expect(button.getAttribute('aria-pressed')).to.equal('false');
            expect(getComputedStyle(button).borderRadius).to.equal('9999px');
        }

        nameField().dispatchEvent(new CustomEvent('change', {
            detail: { value: PENDING_NAME },
            bubbles: true,
        }));
        await waitUntil(() => nameField().value === PENDING_NAME && shadow(pageRoot()).textContent?.includes('Saving…') === true);
        seedShopTranslations();
        await shoot('.import-card', SHOT_ITEM_PENDING);

        await waitUntil(() => shadow(pageRoot()).textContent?.includes(ITEM_FAILURE) === true);
        seedShopTranslations();
        expect(nameField().value).to.equal(CONFIRMED_NAME);
        expect(qs(shadow(pageRoot()), '.import-card .import-error').textContent).to.include(ITEM_FAILURE);
        await shoot('.import-card', SHOT_ITEM_FAILED);

        const allergen = () => qs(shadow(pageRoot()), '.import-card .allergens button');
        allergen().click();
        await waitUntil(() => allergen().getAttribute('aria-pressed') === 'true', 'pending allergen');
        await waitUntil(() => allergen().getAttribute('aria-pressed') === 'false', 'rollback allergen');
    });
});
