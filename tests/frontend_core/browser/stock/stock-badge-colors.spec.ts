/**
 * Бейджи склада красятся общими токенами статуса.
 * Журнал движений — остров страницы. Карточка ячейки и просрочка
 * пересчёта берут те же цвета.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import stockRu from '../../../../core/i18n/translations/ru/stock.json' with { type: 'json' };
import {
    stockProductsResource,
    stockLocationsResource,
    stockWarehousesResource,
    stockQuantsResource,
    stockMovesList,
    stockLocationCountDueOp,
    stockQuantInventorySetOp,
    stockQuantInventoryApplyOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import '../../../../apps/stock/ui/pages/stock-moves-page.js';
import '../../../../apps/stock/ui/pages/stock-locations-page.js';
import '../../../../apps/stock/ui/pages/stock-inventory-page.js';

const MOVES_SHOT = '/tmp/stock-moves-badges.png';
const LOCATION_SHOT = '/tmp/stock-location-badges.png';
const DUE_SHOT = '/tmp/stock-inventory-due.png';
const realRequest = platformWs.request;

const WAREHOUSE = { warehouse_id: 'wh-yard', name: 'Северная верфь' };
const BIN = {
    location_id: 'loc-bin',
    name: 'А-01',
    complete_name: 'Северная верфь/А-01',
    warehouse_id: 'wh-yard',
    parent_id: null,
    usage: 'bin',
    pick_sequence: 10,
    level: 1,
    putaway_blocked: true,
    removal_blocked: true,
    is_active: false,
    allow_negative: false,
    last_count_at: '2020-01-01T00:00:00Z',
};
const RECV = {
    location_id: 'loc-recv',
    name: 'Приёмка',
    complete_name: 'Северная верфь/Приёмка',
    warehouse_id: 'wh-yard',
    parent_id: null,
    usage: 'bin',
    pick_sequence: 20,
    level: 1,
    putaway_blocked: false,
    removal_blocked: false,
    is_active: true,
    allow_negative: false,
};

function move(state: string, qty: number): Record<string, unknown> {
    return {
        date: '2026-11-20T08:30:00Z',
        product_id: 'prod-steel',
        location_id: 'loc-recv',
        location_dest_id: 'loc-bin',
        product_qty: qty,
        state,
        transfer_id: state === 'done' ? 'a1b2c3d4-hull' : '',
    };
}

function seedStock(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, stock: stockRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'stock' },
        { source: 'system' },
    );
}

function pageOf(tag: string): HTMLElement {
    const el = document.querySelector(tag);
    if (!(el instanceof HTMLElement)) throw new Error(`${tag} required`);
    return el;
}

function badgeByText(root: HTMLElement, text: string): HTMLElement {
    for (const node of shadow(root).querySelectorAll('.badge')) {
        if (node instanceof HTMLElement && node.textContent !== null && node.textContent.includes(text)) {
            return node;
        }
    }
    throw new Error(`badge ${text} required`);
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 200 || height < 120 || box.top < 0) {
        throw new Error(`stock badge clip ${path} ${box.x},${box.y} ${box.width}x${height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('stock status badge colors', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({
            factories: [
                stockProductsResource,
                stockLocationsResource,
                stockWarehousesResource,
                stockQuantsResource,
                stockMovesList,
                stockLocationCountDueOp,
                stockQuantInventorySetOp,
                stockQuantInventoryApplyOp,
            ],
        });
        setDefaultI18nNamespace('stock');
        seedStock();
        platformWs.request = (opts) => {
            if (opts.type === 'stock/products/list_requested') {
                return Promise.resolve({
                    items: [{ product_id: 'prod-steel', name: 'Сталь корпуса' }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/locations/list_requested') {
                return Promise.resolve({ items: [BIN, RECV], total: 2 });
            }
            if (opts.type === 'stock/warehouses/list_requested') {
                return Promise.resolve({ items: [WAREHOUSE], total: 1 });
            }
            if (opts.type === 'stock/quants/list_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            if (opts.type === 'stock/moves/list_requested') {
                return Promise.resolve({
                    items: [move('done', 12), move('cancel', 2), move('draft', 1)],
                    next_cursor: null,
                    has_more: false,
                });
            }
            if (opts.type === 'stock/locations/count_due_requested') {
                return Promise.resolve({ items: [BIN, RECV] });
            }
            throw new Error(`unexpected stock request ${opts.type}`);
        };
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 900 });
        document.documentElement.setAttribute('data-theme', 'light');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('журнал движений красит статусы общими токенами на острове', async () => {
        await fixture<TestEl>(html`
            <span id="ok" style="display:none;color:var(--success);background:var(--success-bg);"></span>
            <span id="bad" style="display:none;color:var(--error);background:var(--error-bg);"></span>
            <span id="neutral" style="display:none;color:var(--text-secondary);background:var(--bg-secondary);"></span>
            <span id="link" style="display:none;color:var(--accent);"></span>
            <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
            <div style="width:1040px;">
                <stock-moves-page></stock-moves-page>
            </div>
        `);
        const ok = document.querySelector('#ok');
        const bad = document.querySelector('#bad');
        const neutral = document.querySelector('#neutral');
        const link = document.querySelector('#link');
        const track = document.querySelector('#track');
        if (!(ok instanceof HTMLElement) || !(bad instanceof HTMLElement)
            || !(neutral instanceof HTMLElement) || !(link instanceof HTMLElement)
            || !(track instanceof HTMLElement)) {
            throw new Error('stock color probes required');
        }
        const page = pageOf('stock-moves-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(() => shadow(page).textContent?.includes('Выполнено') === true, 'moves badges', { timeout: 4000 });

        const wrap = shadow(page).querySelector('.wrap');
        const head = shadow(page).querySelector('th');
        if (!(wrap instanceof HTMLElement) || !(head instanceof HTMLElement)) {
            throw new Error('moves island required');
        }
        expect(getComputedStyle(wrap).paddingTop).to.equal('24px');
        expect(getComputedStyle(wrap).paddingLeft).to.equal('24px');
        expect(getComputedStyle(head).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);

        const done = badgeByText(page, 'Выполнено');
        const cancel = badgeByText(page, 'Отменено');
        const draft = badgeByText(page, 'Черновик');
        expect(getComputedStyle(done).backgroundColor).to.equal(getComputedStyle(ok).backgroundColor);
        expect(getComputedStyle(done).color).to.equal(getComputedStyle(ok).color);
        expect(getComputedStyle(cancel).backgroundColor).to.equal(getComputedStyle(bad).backgroundColor);
        expect(getComputedStyle(cancel).color).to.equal(getComputedStyle(bad).color);
        expect(getComputedStyle(draft).backgroundColor).to.equal(getComputedStyle(neutral).backgroundColor);
        expect(getComputedStyle(draft).color).to.equal(getComputedStyle(neutral).color);
        const transfer = shadow(page).querySelector('a.link');
        if (!(transfer instanceof HTMLElement)) throw new Error('transfer link required');
        expect(getComputedStyle(transfer).color).to.equal(getComputedStyle(link).color);
        await shoot(wrap, MOVES_SHOT);
    });

    it('карточка ячейки красит блокировки общим предупреждением', async () => {
        await fixture<TestEl>(html`
            <span id="warn" style="display:none;color:var(--warning);background:var(--warning-bg);"></span>
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="width:1040px;height:720px;">
                <stock-locations-page location-id="loc-bin" style="display:block;height:100%;"></stock-locations-page>
            </div>
        `);
        const warn = document.querySelector('#warn');
        const muted = document.querySelector('#muted');
        if (!(warn instanceof HTMLElement) || !(muted instanceof HTMLElement)) {
            throw new Error('location probes required');
        }
        const page = pageOf('stock-locations-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(() => shadow(page).textContent?.includes('Размещение заблокировано') === true, 'location badges', { timeout: 4000 });
        const main = shadow(page).querySelector('.main');
        if (!(main instanceof HTMLElement)) throw new Error('location pane required');
        expect(getComputedStyle(main).paddingTop).to.equal('24px');
        expect(getComputedStyle(main).paddingLeft).to.equal('24px');
        const blocked = badgeByText(page, 'Размещение заблокировано');
        const inactive = badgeByText(page, 'Неактивна');
        expect(getComputedStyle(blocked).backgroundColor).to.equal(getComputedStyle(warn).backgroundColor);
        expect(getComputedStyle(blocked).color).to.equal(getComputedStyle(warn).color);
        expect(getComputedStyle(inactive).opacity).to.equal(getComputedStyle(muted).opacity);
        await shoot(main, LOCATION_SHOT);
    });

    it('просрочка пересчёта красится общим цветом ошибки', async () => {
        await fixture<TestEl>(html`
            <span id="bad" style="display:none;color:var(--error);"></span>
            <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
            <div style="width:1040px;height:640px;">
                <stock-inventory-page style="display:block;height:100%;"></stock-inventory-page>
            </div>
        `);
        const bad = document.querySelector('#bad');
        const track = document.querySelector('#track');
        if (!(bad instanceof HTMLElement) || !(track instanceof HTMLElement)) {
            throw new Error('inventory probes required');
        }
        const page = pageOf('stock-inventory-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(() => {
            const text = shadow(page).textContent;
            return text !== null
                && text.includes('Ячейки к пересчёту')
                && text.includes('Северная верфь/А-01')
                && text.includes('дн. просрочки');
        }, 'count due', { timeout: 4000 });
        const days = shadow(page).querySelector('.days');
        const section = shadow(page).querySelector('.section');
        const side = shadow(page).querySelector('.side');
        if (!(days instanceof HTMLElement) || !(section instanceof HTMLElement) || !(side instanceof HTMLElement)) {
            throw new Error('due row required');
        }
        expect(getComputedStyle(days).color).to.equal(getComputedStyle(bad).color);
        expect(getComputedStyle(section).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(side).paddingTop).to.equal('12px');
        await shoot(side, DUE_SHOT);
    });
});
