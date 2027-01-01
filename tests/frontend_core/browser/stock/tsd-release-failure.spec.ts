/**
 * Очередь ТСД: отпуск своего задания показывает «Отпускаем…»,
 * отказ оставляет строку и пишет текст транспорта.
 */

import { mountTsdTokens, unmountTsdTokens } from './tsd-tokens.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { TSD_NATIVE_SCAN_EVENT } from '../../../../apps/stock/ui/pages/tsd/scan/scan-input.js';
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
    stockScanQuantityOp,
    stockScanLotOp,
    stockPutawaySuggestOp,
    stockTsdContextSlice,
    stockTsdOutboxSlice,
    stockTsdSessionSlice,
    tsdOutboxItem,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import stockTsdEn from '../../../../core/i18n/translations/en/stock_tsd.json' with { type: 'json' };
import '../../../../apps/stock/ui/pages/tsd/stock-tsd-home-page.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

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
    stockScanQuantityOp,
    stockScanLotOp,
    stockPutawaySuggestOp,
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

describe('терминал Stock, сканирование и доставка команд', function () {
    this.timeout(20_000);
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
        await ensureTokensLoaded();
        mountTsdTokens();
        await setViewport({ width: 430, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        unmountTsdTokens();
        platformWs.request = realRequest;
        document.documentElement.removeAttribute('data-theme');
        fixtureCleanup();
    });

    async function mountWarehouse(): Promise<void> {
        const page = await fixture<TestEl>(html`
            <div style="width:390px;min-height:720px;background:var(--bg-primary);">
                <stock-tsd-home-page></stock-tsd-home-page>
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
    }

    it('два одинаковых скана за время ввода количества получают два последовательных контекста', async () => {
        await mountWarehouse();
        const bus = getPlatformBus();
        const request = platformWs.request;
        const steps: string[] = [];
        const extraLoads: string[] = [];
        let finish: (() => void) | undefined;
        const quantity = new Promise((resolve) => {
            finish = () => resolve({ context: { flow: 'receive', step: 'dest' } });
        });
        platformWs.request = (opts) => {
            if (opts.type === 'stock/products/list_requested' || opts.type === 'stock/locations/list_requested') {
                extraLoads.push(opts.type);
            }
            if (opts.type === 'stock/scan/quantity_requested') return quantity;
            if (opts.type !== 'stock/scan/step_requested') return request(opts);
            const payload = opts.payload;
            if (!payload || typeof payload !== 'object' || !('context' in payload) || !('barcode' in payload)) {
                throw new Error('missing scan');
            }
            const context = payload.context;
            if (!context || typeof context !== 'object' || !('step' in context)) throw new Error('missing step');
            steps.push(`${String(context.step)}:${String(payload.barcode)}`);
            return Promise.resolve({ context: { flow: 'receive', step: steps.length === 1 ? 'product' : 'review' } });
        };
        bus.dispatch('stock/tsd_session/run_opened', {
            context: { flow: 'receive', step: 'quantity', product_id: LINE.product_id },
            move_id: LINE.move_id, expected: LINE,
        }, { source: 'local' });
        const root = shadow(pageRoot());
        await waitUntil(() => root.querySelector('stock-tsd-run') !== null);
        const run = qs(root, 'stock-tsd-run');
        await elementUpdated(run);
        qs(shadow(run), '.qty-fill').click();
        await elementUpdated(run);
        qs(shadow(run), '.ok').click();
        for (let index = 0; index < 2; index++) {
            window.dispatchEvent(new CustomEvent(TSD_NATIVE_SCAN_EVENT, { detail: { code: '123123' } }));
        }
        await elementUpdated(run);
        expect(steps).to.deep.equal([]);
        finish?.();
        await waitUntil(() => shadow(run).querySelector('.commit-btn') !== null, 'оба скана приняты');
        expect(steps).to.deep.equal(['dest:123123', 'product:123123']);
        expect(extraLoads).to.deep.equal([]);
    });

    it('офлайн проводка попадает в очередь один раз и доставляется с исходным ключом', async () => {
        await mountWarehouse();
        const bus = getPlatformBus();
        const request = platformWs.request;
        const commits: unknown[] = [];
        platformWs.request = (opts) => {
            if (opts.type !== 'stock/scan/commit_requested') return request(opts);
            commits.push(opts.payload);
            return Promise.resolve({ expected: null });
        };
        const root = shadow(pageRoot());
        const outbox = () => stockTsdOutboxSlice.selectors.slice(bus.getState()).items;
        bus.dispatch(CoreEvents.NETWORK_OFFLINE, null);
        bus.dispatch('stock/tsd_session/run_opened', {
            context: { flow: 'receive', step: 'review', lines: [LINE] },
            move_id: LINE.move_id, expected: LINE,
        }, { source: 'local' });
        await waitUntil(() => root.querySelector('stock-tsd-run') !== null);
        const run = qs(root, 'stock-tsd-run');
        await elementUpdated(run);
        for (const selector of ['.run-close', '.line-del']) {
            const action = qs(shadow(run), selector);
            expect(action.offsetWidth, selector).to.equal(56);
            expect(action.offsetHeight, selector).to.equal(56);
        }
        const track = qs(shadow(run), '.commit-btn');
        Object.defineProperty(navigator, 'onLine', { value: false, configurable: true });
        try {
            for (const key of ['Enter', ' ']) track.dispatchEvent(new KeyboardEvent('keydown', { key }));
            await elementUpdated(pageRoot());
            expect(outbox()).to.have.length(1);
            expect(commits).to.deep.equal([]);
        } finally {
            Reflect.deleteProperty(navigator, 'onLine');
        }
        const queued = outbox()[0]?.payload;
        expect(queued?.idempotency_key).to.be.a('string').and.not.equal('');
        bus.dispatch(CoreEvents.NETWORK_ONLINE, null);
        bus.dispatch(CoreEvents.WS_CONNECTED, { url: 'ws://localhost' });
        await waitUntil(() => outbox().length === 0, 'повторная доставка');
        expect(commits).to.deep.equal([queued]);
    });

    it('отказ сервера приостанавливает очередь до явного повтора, сохраняя порядок и ключи', async () => {
        await mountWarehouse();
        const bus = getPlatformBus();
        const root = shadow(pageRoot());
        const request = platformWs.request;
        const delivered: unknown[] = [];
        const first = tsdOutboxItem('stock/scan_commit', { move_id: 'move-first' });
        const second = tsdOutboxItem('stock/scan_commit', { move_id: 'move-second' });
        platformWs.request = (opts) => {
            if (opts.type !== 'stock/scan/commit_requested') return request(opts);
            delivered.push(opts.payload);
            if (delivered.length === 1) return Promise.reject(new WsTransportError('No access', 'forbidden'));
            return Promise.resolve({ expected: null });
        };
        const enqueue = stockTsdOutboxSlice.events.ENQUEUED;
        if (!enqueue) throw new Error('missing outbox event');
        for (const item of [first, second]) bus.dispatch(enqueue, item, { source: 'local' });
        expect(stockTsdOutboxSlice.selectors.slice(bus.getState()).items).to.have.length(2);
        bus.dispatch(CoreEvents.WS_CONNECTED, { url: 'ws://localhost' });
        await waitUntil(() => root.querySelector('.outbox-banner.rejected') !== null, 'явный отказ');
        const banner = qs(root, '.outbox-banner');
        banner.click();
        await elementUpdated(pageRoot());
        expect(banner.getAttribute('aria-expanded')).to.equal('true');
        expect(root.querySelectorAll('.outbox-retry')).to.have.length(1);
        expect(delivered).to.deep.equal([first.payload]);
        const retry = qs(root, '.outbox-retry');
        retry.click();
        retry.click();
        await waitUntil(() => root.querySelector('.outbox-banner') === null, 'команды доставлены');
        expect(delivered).to.deep.equal([first.payload, first.payload, second.payload]);
    });

    it('отказ отпуска оставляет молоко на карточке и показывает текст транспорта', async () => {
        await mountWarehouse();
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
