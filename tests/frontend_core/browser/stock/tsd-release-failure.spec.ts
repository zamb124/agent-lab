/**
 * Очередь ТСД: отпуск своего задания показывает «Отпускаем…»,
 * отказ оставляет строку и пишет текст транспорта.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import {
    stockLocationCountDueOp,
    stockLocationsResource,
    stockProductsResource,
    stockQueueResource,
    stockWarehousesResource,
    stockWavesResource,
    stockContainerMoveOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import {
    stockMoveLinesExceptionOp,
    stockMoveLinesNextOp,
    stockMoveLinesReleaseOp,
    stockOperatorPulseOp,
    stockResourceLoginOp,
    stockResourcesLogoutOp,
    stockScanAdhocCommitOp,
    stockScanCommitOp,
    stockScanCountCommitOp,
    stockScanOpenOp,
    stockScanStepOp,
    stockTsdContextSlice,
    stockTsdOutboxSlice,
    stockTsdSessionSlice,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import stockTsdEn from '../../../../core/i18n/translations/en/stock_tsd.json' with { type: 'json' };
import '../../../../apps/stock/ui/pages/tsd/stock-tsd-home-page.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/stock-tsd-release-pending.png';
const SHOT_FAILED = '/tmp/stock-tsd-release-failed.png';
const FAILURE = 'release rejected';
const PRODUCT = 'Молоко 3,2%';

const LINE = {
    move_line_id: 'line-milk',
    company_id: 'co-1',
    move_id: 'move-1',
    product_id: 'prod-milk',
    location_id: 'loc-recv',
    location_dest_id: 'loc-a',
    assigned_user_id: 'op-1',
    kind: 'quantity',
    state: 'open',
    quantity: 12,
    created_at: '2026-11-28T10:00:00Z',
};

const FACTORIES = [
    stockWarehousesResource,
    stockQueueResource,
    stockProductsResource,
    stockLocationsResource,
    stockWavesResource,
    stockLocationCountDueOp,
    stockContainerMoveOp,
    stockTsdContextSlice,
    stockTsdSessionSlice,
    stockTsdOutboxSlice,
    stockScanStepOp,
    stockScanOpenOp,
    stockScanCommitOp,
    stockScanCountCommitOp,
    stockScanAdhocCommitOp,
    stockResourceLoginOp,
    stockResourcesLogoutOp,
    stockMoveLinesNextOp,
    stockMoveLinesReleaseOp,
    stockMoveLinesExceptionOp,
    stockOperatorPulseOp,
];

const realRequest = platformWs.request;
let releaseAttempts = 0;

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

function seedTsdTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, stock_tsd: stockTsdEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'stock_tsd' },
        { source: 'system' },
    );
}

function pageRoot(): TestEl {
    const page = document.querySelector('stock-tsd-home-page');
    if (!(page instanceof HTMLElement)) throw new Error('tsd home required');
    return page as TestEl;
}

async function shootCard(path: string) {
    const card = qs(shadow(pageRoot()), '.task-card');
    card.scrollIntoView({ block: 'center' });
    const box = card.getBoundingClientRect();
    if (box.width < 80 || box.height < 40) throw new Error('task card has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, box.x),
        y: Math.max(0, box.y),
        width: box.width,
        height: box.height,
    });
}

describe('stock tsd release failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('stock_tsd');
        releaseAttempts = 0;
        document.documentElement.setAttribute('data-theme', 'light');
        platformWs.request = (opts) => {
            if (opts.type === 'stock/move_lines/release_requested') {
                releaseAttempts += 1;
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 350);
                });
            }
            if (opts.type === 'stock/queue/list_requested') {
                return Promise.resolve({ items: [LINE], total: 1 });
            }
            if (opts.type === 'stock/products/list_requested') {
                return Promise.resolve({
                    items: [{ product_id: 'prod-milk', name: PRODUCT }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/locations/list_requested') {
                return Promise.resolve({
                    items: [
                        { location_id: 'loc-recv', name: 'Приёмка', complete_name: 'Склад/Приёмка', usage: 'bin' },
                        { location_id: 'loc-a', name: 'А-01', complete_name: 'Склад/А-01', usage: 'bin' },
                    ],
                    total: 2,
                });
            }
            if (opts.type === 'stock/waves/list_requested' || opts.type === 'stock/warehouses/list_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            if (opts.type === 'stock/locations/count_due_requested') {
                return Promise.resolve({ items: [] });
            }
            if (opts.type === 'stock/operator/pulse_requested') {
                return Promise.resolve({ lines_done: 0, units_done: 0, lines_per_hour: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedTsdTranslations();
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
            user: { user_id: 'op-1', name: 'Оператор', company_id: 'co-1' },
        });
        await loadTokens();
        await setViewport({ width: 430, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.documentElement.removeAttribute('data-theme');
        fixtureCleanup();
    });

    it('отказ отпуска оставляет молоко на карточке и показывает текст транспорта', async () => {
        const page = await fixture<TestEl>(html`
            <div style="width:390px;min-height:720px;background:var(--bg-primary);">
                <stock-tsd-home-page style="--tsd-touch-lg:72px;"></stock-tsd-home-page>
            </div>
        `);
        await elementUpdated(page);
        seedTsdTranslations();
        const warehouseSet = stockTsdContextSlice.events.WAREHOUSE_SET;
        if (warehouseSet === undefined) throw new Error('warehouse set event required');
        getPlatformBus().dispatch(warehouseSet, {
            warehouse_id: 'wh-1',
            warehouse_name: 'Основной',
        });
        await waitUntil(() => shadow(pageRoot()).textContent?.includes(PRODUCT) === true);
        seedTsdTranslations();
        expect(shadow(pageRoot()).textContent).to.include('Склад/Приёмка');

        qs(shadow(pageRoot()), '.task-release').click();
        await waitUntil(() => shadow(pageRoot()).textContent?.includes('Releasing…') === true);
        seedTsdTranslations();
        expect(shadow(pageRoot()).textContent).to.include(PRODUCT);
        await shootCard(SHOT_PENDING);

        await waitUntil(() => releaseAttempts >= 2 && shadow(pageRoot()).textContent?.includes(FAILURE) === true);
        seedTsdTranslations();
        expect(shadow(pageRoot()).textContent).to.include(PRODUCT);
        expect(shadow(pageRoot()).textContent).to.include('Склад/А-01');
        expect(qs(shadow(pageRoot()), '.task-release-error').textContent).to.include(FAILURE);
        const release = qs<TestEl>(shadow(pageRoot()), '.task-release');
        expect(release.disabled).to.equal(false);
        await shootCard(SHOT_FAILED);
    });
});
