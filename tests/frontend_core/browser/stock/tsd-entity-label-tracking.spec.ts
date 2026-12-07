/**
 * Подписи карточки сущности TSD используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import stockTsdEn from '../../../../core/i18n/translations/en/stock_tsd.json' with { type: 'json' };
import {
    stockTsdSessionSlice,
    stockTsdContextSlice,
    stockProductItemOp,
    stockLocationItemOp,
    stockScanOpenOp,
    stockResourceLoginOp,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import {
    stockQuantsResource,
    stockProductsResource,
    stockLocationsResource,
    stockContainerItemOp,
    stockTransferItemOp,
    stockLotsListOp,
    stockTransferReturnOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import '@platform/lib/components/platform-bottom-sheet-stack.js';
import '../../../../apps/stock/ui/pages/tsd/tsd-entity-sheet.js';
import { settleAnimations, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/tsd-entity-label-tracking.png';
const realRequest = platformWs.request;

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

function seedTsd() {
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

function sheetRoot(): HTMLElement {
    const sheet = document.querySelector('stock-tsd-entity-sheet');
    if (!(sheet instanceof HTMLElement) || sheet.shadowRoot === null) {
        throw new Error('entity sheet required');
    }
    return sheet;
}

describe('tsd entity label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('stock_tsd');
        document.documentElement.setAttribute('data-theme', 'light');
        platformWs.request = (opts) => {
            if (opts.type === 'stock/products/item_requested') {
                return Promise.resolve({
                    product_id: 'prod_borscht',
                    name: 'Борщ',
                    sku: 'SKU-001',
                    image_file_ids: [],
                });
            }
            if (opts.type === 'stock/quants/list_requested') {
                return Promise.resolve({
                    items: [{
                        quant_id: 'quant_1',
                        product_id: 'prod_borscht',
                        location_id: 'loc_a01',
                        quantity: 24,
                        reserved_quantity: 0,
                    }],
                    total: 1,
                    limit: 500,
                    offset: 0,
                });
            }
            if (opts.type === 'stock/locations/list_requested') {
                return Promise.resolve({
                    items: [{
                        location_id: 'loc_a01',
                        name: 'A-01',
                        complete_name: 'Север / A-01',
                        usage: 'internal',
                    }],
                    total: 1,
                    limit: 500,
                    offset: 0,
                });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({
            factories: [
                stockTsdSessionSlice,
                stockTsdContextSlice,
                stockQuantsResource,
                stockProductsResource,
                stockLocationsResource,
                stockProductItemOp,
                stockLocationItemOp,
                stockContainerItemOp,
                stockTransferItemOp,
                stockResourceLoginOp,
                stockScanOpenOp,
                stockLotsListOp,
                stockTransferReturnOp,
            ],
        });
        seedTsd();
        getPlatformBus().dispatch('stock/tsd_context/warehouse_set', {
            warehouse_id: 'wh_1',
            warehouse_name: 'Север',
        }, { source: 'local' });
        getPlatformBus().dispatch('stock/tsd_session/step_applied', {
            context: { flow: 'inquiry', lines: [] },
            resolution: {
                entity_kind: 'product',
                entity_id: 'prod_borscht',
                product_id: 'prod_borscht',
                barcode: '460000000001',
            },
            barcode: '460000000001',
            error: null,
            hint: '',
            expected: null,
        }, { source: 'local' });
        await loadTokens();
        await setViewport({ width: 420, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.documentElement.removeAttribute('data-theme');
        document.querySelectorAll('stock-tsd-entity-sheet, platform-bottom-sheet-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('подписи карточки товара стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="kind" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="section" style="display:none;font-size:var(--text-sm);letter-spacing:var(--tracking-wide);"></span>
                <span id="gap" style="display:flex;gap:var(--space-1);"></span>
                <platform-bottom-sheet-stack></platform-bottom-sheet-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, {
            kind: 'stock.tsd_entity',
            props: {},
        });
        await elementUpdated(stage);
        seedTsd();
        await waitUntil(() => {
            const sheet = document.querySelector('stock-tsd-entity-sheet');
            const text = sheet instanceof HTMLElement ? sheet.shadowRoot?.textContent ?? '' : '';
            return text.includes('Product') && text.includes('Борщ') && text.includes('On hand') && text.includes('Север / A-01') && text.includes('24');
        }, 'entity sheet ready', { timeout: 4000 });

        const kindProbe = document.querySelector('#kind');
        const sectionProbe = document.querySelector('#section');
        const gap = document.querySelector('#gap');
        const kind = sheetRoot().shadowRoot?.querySelector('.kind');
        const section = sheetRoot().shadowRoot?.querySelector('.section-title');
        const head = sheetRoot().shadowRoot?.querySelector('.head-body');
        if (!(kindProbe instanceof HTMLElement) || !(sectionProbe instanceof HTMLElement) || !(gap instanceof HTMLElement)) {
            throw new Error('entity probes required');
        }
        if (!(kind instanceof HTMLElement) || !(section instanceof HTMLElement) || !(head instanceof HTMLElement)) {
            throw new Error('entity labels required');
        }
        expect(getComputedStyle(kind).letterSpacing).to.equal(getComputedStyle(kindProbe).letterSpacing);
        expect(getComputedStyle(section).letterSpacing).to.equal(getComputedStyle(sectionProbe).letterSpacing);
        expect(getComputedStyle(head).gap).to.equal(getComputedStyle(gap).gap);

        const panel = sheetRoot().shadowRoot?.querySelector('.panel');
        if (!(panel instanceof HTMLElement)) throw new Error('entity panel required');
        await settleAnimations(panel);
        const box = panel.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
