/**
 * Выход из приёмки на терминале: крестик берёт общую непрозрачность,
 * пока строка отпускается в очередь. Повторный клик команду не шлёт.
 * Кнопка проблемы в это время остаётся яркой.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import stockTsdRu from '../../../../core/i18n/translations/ru/stock_tsd.json' with { type: 'json' };
import {
    stockScanQuantityOp,
    stockScanLotOp,
    stockScanCommitOp,
    stockScanCountCommitOp,
    stockScanAdhocCommitOp,
    stockPutawaySuggestOp,
    stockMoveLinesReleaseOp,
    stockScanOpenOp,
    stockTsdSessionSlice,
    stockTsdContextSlice,
    stockTsdOutboxSlice,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import {
    stockProductsResource,
    stockLocationsResource,
    stockContainerMoveOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import '../../../../apps/stock/ui/pages/tsd/stock-tsd-run.js';

const READY_SHOT = '/tmp/tsd-exit-ready.png';
const BUSY_SHOT = '/tmp/tsd-exit-busy.png';
const TSD_STYLE_ID = 'tsd-exit-opacity-tokens';
const realRequest = platformWs.request;

type RunPage = HTMLElement & {
    updateComplete: Promise<boolean>;
};

function isRun(el: Element): el is RunPage {
    return el instanceof HTMLElement
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function runPage(): RunPage {
    const el = document.querySelector('stock-tsd-run');
    if (el === null || !isRun(el)) throw new Error('tsd run required');
    return el;
}

function exitButton(root: RunPage): HTMLButtonElement {
    const button = shadow(root).querySelector('button.run-close:not(.problem)');
    if (!(button instanceof HTMLButtonElement)) throw new Error('tsd exit required');
    return button;
}

function problemButton(root: RunPage): HTMLButtonElement {
    const button = shadow(root).querySelector('button.run-close.problem');
    if (!(button instanceof HTMLButtonElement)) throw new Error('tsd problem required');
    return button;
}

function seedTsd(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, stock_tsd: stockTsdRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'stock_tsd' },
        { source: 'system' },
    );
}

function mountTsdTokens(): void {
    const previous = document.getElementById(TSD_STYLE_ID);
    if (previous !== null) previous.remove();
    const style = document.createElement('style');
    style.id = TSD_STYLE_ID;
    style.textContent = `
        :root {
            --tsd-touch-min: 56px;
            --tsd-text-body: var(--text-lg);
            --tsd-text-title: var(--text-2xl);
            --tsd-text-hero: var(--text-3xl);
            --tsd-warn: var(--warning);
            --tsd-warn-subtle: color-mix(in srgb, var(--warning) 16%, var(--bg-surface));
            --tsd-info: var(--accent);
            --tsd-info-subtle: var(--accent-subtle);
        }
    `;
    document.head.appendChild(style);
}

function releaseLineId(payload: unknown): string {
    if (payload === null || typeof payload !== 'object') throw new Error('release payload required');
    if (!('warehouse_id' in payload) || payload.warehouse_id !== 'wh-yard') {
        throw new Error('release warehouse required');
    }
    if (!('move_line_ids' in payload) || !Array.isArray(payload.move_line_ids)) {
        throw new Error('release lines required');
    }
    const lineId = payload.move_line_ids[0];
    if (typeof lineId !== 'string' || payload.move_line_ids.length !== 1) {
        throw new Error('release line required');
    }
    return lineId;
}

function openReceive(): void {
    getPlatformBus().dispatch('stock/tsd_context/warehouse_set', {
        warehouse_id: 'wh-yard',
        warehouse_name: 'Северная верфь',
    }, { source: 'local' });
    getPlatformBus().dispatch('stock/tsd_session/run_opened', {
        context: {
            flow: 'receive',
            step: 'product',
        },
        move_id: 'move-hull',
        expected: {
            move_line_id: 'line-steel',
            product_id: 'prod-steel',
            location_id: 'loc-recv',
            location_dest_id: 'loc-bin',
            quantity: 12,
        },
    }, { source: 'local' });
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 280 || height < 180 || box.top < 0) {
        throw new Error(`tsd exit clip ${path} ${box.x},${box.y} ${box.width}x${height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('tsd exit opacity', function () {
    this.timeout(20_000);
    const releaseLines: string[] = [];

    beforeEach(async () => {
        releaseLines.length = 0;
        resetPlatformState();
        bootstrapTestBus({
            factories: [
                stockTsdSessionSlice,
                stockTsdContextSlice,
                stockTsdOutboxSlice,
                stockProductsResource,
                stockLocationsResource,
                stockScanQuantityOp,
                stockScanLotOp,
                stockScanOpenOp,
                stockScanCommitOp,
                stockScanCountCommitOp,
                stockScanAdhocCommitOp,
                stockContainerMoveOp,
                stockMoveLinesReleaseOp,
                stockPutawaySuggestOp,
            ],
        });
        setDefaultI18nNamespace('stock_tsd');
        seedTsd();
        platformWs.request = (opts) => {
            if (opts.type === 'stock/products/list_requested') {
                return Promise.resolve({
                    items: [{ product_id: 'prod-steel', name: 'Сталь корпуса', tracking: 'none' }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/locations/list_requested') {
                return Promise.resolve({
                    items: [
                        { location_id: 'loc-recv', name: 'Приёмка', complete_name: 'Северная верфь/Приёмка', usage: 'bin' },
                        { location_id: 'loc-bin', name: 'А-01', complete_name: 'Северная верфь/А-01', usage: 'bin' },
                    ],
                    total: 2,
                });
            }
            if (opts.type === 'stock/move_lines/release_requested') {
                releaseLines.push(releaseLineId(opts.payload));
                return new Promise(() => {});
            }
            throw new Error(`unexpected stock request ${opts.type}`);
        };
        await ensureTokensLoaded();
        mountTsdTokens();
        await setViewport({ width: 900, height: 980 });
        document.documentElement.setAttribute('data-theme', 'light');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        const style = document.getElementById(TSD_STYLE_ID);
        if (style !== null) style.remove();
        fixtureCleanup();
    });

    it('отпуск строки гасит крестик выхода общей непрозрачностью', async () => {
        openReceive();
        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="width:420px;padding:24px;">
                <stock-tsd-run style="display:block;height:auto;min-height:max-content;flex:none;"></stock-tsd-run>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('tsd exit probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const run = runPage();
        await elementUpdated(run);
        seedTsd();
        await waitUntil(() => {
            const button = shadow(run).querySelector('button.run-close:not(.problem)');
            const text = shadow(run).textContent;
            return button instanceof HTMLButtonElement
                && button.getAttribute('aria-label') === 'Завершить'
                && text !== null
                && text.includes('Приёмка')
                && text.includes('Сталь корпуса')
                && text.includes('Северная верфь/Приёмка')
                && text.includes('Отсканируйте товар');
        }, 'receive run', { timeout: 4000 });

        const ready = exitButton(run);
        expect(ready.disabled).to.equal(false);
        expect(ready.querySelector('platform-icon') !== null).to.equal(true);
        expect(getComputedStyle(ready).opacity).to.equal('1');
        expect(getComputedStyle(ready).cursor).to.equal('pointer');
        expect(getComputedStyle(ready).width).to.equal('56px');
        expect(getComputedStyle(ready).height).to.equal('56px');
        expect(getComputedStyle(run).paddingTop).to.equal('0px');
        const surface = shadow(run).querySelector('.run');
        if (!(surface instanceof HTMLElement)) throw new Error('tsd run surface required');
        await waitUntil(() => {
            const title = shadow(run).querySelector('.step-title');
            if (!(title instanceof HTMLElement)) return false;
            const titleBox = title.getBoundingClientRect();
            const runBox = surface.getBoundingClientRect();
            return titleBox.height > 16 && titleBox.bottom <= runBox.bottom + 1;
        }, 'banner title in frame', { timeout: 2000 });
        await shoot(surface, READY_SHOT);

        ready.click();
        await elementUpdated(run);
        await waitUntil(() => {
            const button = shadow(run).querySelector('button.run-close:not(.problem)');
            const text = shadow(run).textContent;
            return button instanceof HTMLButtonElement
                && button.disabled
                && button.querySelector('platform-spinner') !== null
                && getComputedStyle(button).opacity === mutedOpacity
                && text !== null
                && text.includes('Отпускаем…');
        }, 'exit busy', { timeout: 3000 });
        const busy = exitButton(run);
        expect(getComputedStyle(busy).cursor).to.equal('not-allowed');
        expect(busy.getAttribute('aria-busy')).to.equal('true');
        expect(releaseLines).to.deep.equal(['line-steel']);
        busy.click();
        expect(releaseLines).to.deep.equal(['line-steel']);
        const problem = problemButton(run);
        expect(problem.disabled).to.equal(false);
        expect(getComputedStyle(problem).opacity).to.equal('1');
        const busySurface = shadow(run).querySelector('.run');
        if (!(busySurface instanceof HTMLElement)) throw new Error('tsd busy surface required');
        const busyTitle = shadow(run).querySelector('.step-title');
        if (!(busyTitle instanceof HTMLElement)) throw new Error('banner title required');
        const busyTitleBox = busyTitle.getBoundingClientRect();
        const busyBox = busySurface.getBoundingClientRect();
        if (busyTitleBox.bottom > busyBox.bottom + 1) {
            throw new Error('banner title outside the run');
        }
        await shoot(busySurface, BUSY_SHOT);
    });
});
