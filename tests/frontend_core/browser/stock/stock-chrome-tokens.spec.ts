/**
 * Остатки, тара и оценка склада: строка группы, выбранная тара
 * и подписи KPI стоят на общих токенах. Остров страницы — 24px.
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
    stockWarehousePulseOp,
    stockTransferItemOp,
    stockTransferConfirmOp,
    stockTransferAssignOp,
    stockTransferCancelOp,
    stockTransferValidateOp,
    stockTransferReturnOp,
    stockContainersListOp,
    stockContainerItemOp,
    stockContainerMoveOp,
    stockValuationReportOp,
    stockValuationLayersListOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import '../../../../apps/stock/ui/pages/stock-home-page.js';
import '../../../../apps/stock/ui/pages/stock-transfer-page.js';
import '../../../../apps/stock/ui/pages/stock-stock-report-page.js';
import '../../../../apps/stock/ui/pages/stock-packages-page.js';
import '../../../../apps/stock/ui/pages/stock-valuation-page.js';
import '../../../../apps/stock/ui/pages/stock-valuation-journal-page.js';

const REPORT_SHOT = '/tmp/stock-report-group.png';
const PACKAGE_SHOT = '/tmp/stock-package-active.png';
const VALUE_SHOT = '/tmp/stock-valuation-kpis.png';
const JOURNAL_SHOT = '/tmp/stock-valuation-journal.png';
const realRequest = platformWs.request;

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

function declaredBackground(root: HTMLElement, selector: string): string {
    for (const sheet of shadow(root).adoptedStyleSheets) {
        for (const rule of sheet.cssRules) {
            if (rule instanceof CSSStyleRule && rule.selectorText === selector) {
                const background = rule.style.background;
                if (background === '') throw new Error(`${selector} background required`);
                return background;
            }
        }
    }
    throw new Error(`rule ${selector} required`);
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 200 || height < 140 || box.top < 0) {
        throw new Error(`stock chrome clip ${path} ${box.x},${box.y} ${box.width}x${height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('stock report chrome tokens', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({
            factories: [
                stockProductsResource,
                stockLocationsResource,
                stockWarehousesResource,
                stockQuantsResource,
                stockWarehousePulseOp,
                stockTransferItemOp,
                stockTransferConfirmOp,
                stockTransferAssignOp,
                stockTransferCancelOp,
                stockTransferValidateOp,
                stockTransferReturnOp,
                stockContainersListOp,
                stockContainerItemOp,
                stockContainerMoveOp,
                stockValuationReportOp,
                stockValuationLayersListOp,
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
                return Promise.resolve({
                    items: [{
                        location_id: 'loc-bin',
                        name: 'А-01',
                        complete_name: 'Северная верфь/А-01',
                        warehouse_id: 'wh-yard',
                        parent_id: null,
                        usage: 'bin',
                    }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/warehouses/list_requested') {
                return Promise.resolve({
                    items: [{ warehouse_id: 'wh-yard', name: 'Северная верфь', code: 'SV' }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/warehouse/pulse_requested') {
                return Promise.resolve({ quants: [], transfers: [{ name: 'Отгрузка', state: 'draft' }] });
            }
            if (opts.type === 'stock/transfers/item_requested') {
                return Promise.resolve({ transfer: { name: 'Отгрузка', state: 'assigned' }, lines: [] });
            }
            if (opts.type === 'stock/quants/list_requested') {
                return Promise.resolve({
                    items: [{
                        location_id: 'loc-bin',
                        product_id: 'prod-steel',
                        quantity: 12,
                        reserved_quantity: 2,
                        lot_id: null,
                        owner_entity_id: null,
                    }],
                    total: 1,
                });
            }
            if (opts.type === 'stock/containers/list_requested') {
                return Promise.resolve({
                    items: [{
                        location_id: 'box-1',
                        name: 'Короб корпуса',
                        complete_name: 'Северная верфь/Короб корпуса',
                        warehouse_id: 'wh-yard',
                        parent_id: 'loc-bin',
                        usage: 'container',
                    }],
                });
            }
            if (opts.type === 'stock/containers/item_requested') {
                return Promise.resolve({ quants: [], children: [] });
            }
            if (opts.type === 'stock/valuation/report_requested') {
                return Promise.resolve({
                    items: [{
                        product_id: 'prod-steel',
                        name: 'Сталь корпуса',
                        sku: 'STL-14',
                        quantity: 12,
                        avg_cost: 100,
                        value: 1200,
                    }],
                    total_value: 1200,
                    products_count: 1,
                });
            }
            if (opts.type === 'stock/valuation/layers_list_requested') {
                return Promise.resolve({ items: [], total: 0 });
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

    it('на 320px пустой раздел не оставляет шапку таблицы, а соседний сохраняет перевод', async () => {
        await setViewport({ width: 320, height: 560 });
        const home = await fixture<TestEl>(html`<stock-home-page></stock-home-page>`);
        seedStock();
        const root = shadow(home);
        await waitUntil(() => !!root.querySelector('tbody tr'));
        expect(root.querySelectorAll('table').length).to.equal(1);
        expect(root.querySelector('platform-empty-state')?.getAttribute('title')).to.equal(stockRu.home.empty_quants);
        expect(root.querySelector('tbody')?.textContent).to.contain(stockRu.moves.state_draft);
        expect(home.scrollWidth).to.be.at.most(320);
    });

    it('в пустом переводе видны статус и пояснение без шапки таблицы', async () => {
        await setViewport({ width: 320, height: 560 });
        const detail = await fixture<TestEl>(html`<stock-transfer-page transfer-id="82"></stock-transfer-page>`);
        seedStock();
        const root = shadow(detail);
        await waitUntil(() => !!root.querySelector('page-header'));
        expect(root.querySelector('table')).to.equal(null);
        expect(root.querySelector('platform-empty-state')?.getAttribute('title')).to.equal(stockRu.transfer.empty_lines);
        expect(root.querySelector('page-header')?.getAttribute('subtitle')).to.contain(stockRu.moves.state_assigned);
    });

    it('группа остатков и ссылка ячейки стоят на общих токенах острова', async () => {
        await fixture<TestEl>(html`
            <span id="neutral" style="display:none;background:var(--bg-secondary);"></span>
            <span id="link" style="display:none;color:var(--accent);"></span>
            <div style="width:1040px;">
                <stock-stock-report-page></stock-stock-report-page>
            </div>
        `);
        const neutral = document.querySelector('#neutral');
        const linkProbe = document.querySelector('#link');
        if (!(neutral instanceof HTMLElement) || !(linkProbe instanceof HTMLElement)) {
            throw new Error('report probes required');
        }
        const page = pageOf('stock-stock-report-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(
            () => shadow(page).textContent?.includes('Северная верфь/А-01') === true,
            'stock report group',
            { timeout: 4000 },
        );
        const wrap = shadow(page).querySelector('.wrap');
        const group = shadow(page).querySelector('tr.group');
        if (!(wrap instanceof HTMLElement) || !(group instanceof HTMLElement)) {
            throw new Error('report group required');
        }
        expect(getComputedStyle(wrap).paddingTop).to.equal('24px');
        expect(getComputedStyle(wrap).paddingLeft).to.equal('24px');
        expect(getComputedStyle(group).backgroundColor).to.equal(getComputedStyle(neutral).backgroundColor);

        const control = shadow(page).querySelector('platform-segmented-control');
        if (!(control instanceof HTMLElement)) throw new Error('report grouping required');
        control.dispatchEvent(new CustomEvent('change', { detail: { value: 'product' }, bubbles: true }));
        await elementUpdated(page);
        await waitUntil(
            () => shadow(page).querySelector('a.link') instanceof HTMLElement,
            'report location link',
            { timeout: 3000 },
        );
        const link = shadow(page).querySelector('a.link');
        if (!(link instanceof HTMLElement)) throw new Error('location link required');
        expect(link.textContent).to.equal('Северная верфь/А-01');
        expect(getComputedStyle(link).color).to.equal(getComputedStyle(linkProbe).color);
        const lotHead = shadow(page).querySelectorAll('th')[1];
        if (!(lotHead instanceof HTMLElement) || lotHead.textContent !== 'Партия') {
            throw new Error('lot column required');
        }
        await shoot(wrap, REPORT_SHOT);
    });

    it('выбранная тара берёт общий акцент, строка при наведении — общий фон', async () => {
        await fixture<TestEl>(html`
            <span id="accent" style="display:none;background:var(--accent-subtle);"></span>
            <div style="width:1040px;height:640px;">
                <stock-packages-page style="display:block;height:100%;"></stock-packages-page>
            </div>
        `);
        const accent = document.querySelector('#accent');
        if (!(accent instanceof HTMLElement)) throw new Error('package probe required');
        const page = pageOf('stock-packages-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(
            () => shadow(page).textContent?.includes('Короб корпуса') === true,
            'package list',
            { timeout: 4000 },
        );
        expect(declaredBackground(page, '.pkg:hover')).to.equal('var(--bg-secondary)');
        const row = shadow(page).querySelector('.pkg');
        if (!(row instanceof HTMLElement)) throw new Error('package row required');
        row.click();
        await elementUpdated(page);
        await waitUntil(
            () => shadow(page).querySelector('.pkg.active') instanceof HTMLElement,
            'package selected',
            { timeout: 3000 },
        );
        const active = shadow(page).querySelector('.pkg.active');
        const main = shadow(page).querySelector('.main');
        const side = shadow(page).querySelector('.side');
        if (!(active instanceof HTMLElement) || !(main instanceof HTMLElement) || !(side instanceof HTMLElement)) {
            throw new Error('package chrome required');
        }
        expect(getComputedStyle(active).backgroundColor).to.equal(getComputedStyle(accent).backgroundColor);
        expect(getComputedStyle(main).paddingTop).to.equal('24px');
        expect(getComputedStyle(side).paddingTop).to.equal('24px');
        const heading = shadow(page).querySelector('.section h2');
        if (!(heading instanceof HTMLElement)) throw new Error('package heading required');
        expect(heading.textContent).to.equal('Содержимое');
        await shoot(page, PACKAGE_SHOT);
    });

    it('подписи стоимости запасов стоят на общем трекинге острова', async () => {
        await fixture<TestEl>(html`
            <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
            <div style="width:1040px;">
                <stock-valuation-page></stock-valuation-page>
            </div>
        `);
        const track = document.querySelector('#track');
        if (!(track instanceof HTMLElement)) throw new Error('valuation probe required');
        const page = pageOf('stock-valuation-page');
        await elementUpdated(page);
        seedStock();
        await waitUntil(
            () => shadow(page).textContent?.includes('Сталь корпуса') === true,
            'valuation report',
            { timeout: 4000 },
        );
        const wrap = shadow(page).querySelector('.wrap');
        const metrics = shadow(page).querySelectorAll('platform-metric-card');
        expect(metrics).to.have.length(3);
        const label = shadow(metrics[0]!).querySelector('.label');
        if (!(wrap instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('valuation island required');
        }
        expect(getComputedStyle(wrap).paddingTop).to.equal('24px');
        expect(getComputedStyle(wrap).paddingLeft).to.equal('24px');
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(label.textContent).to.equal('Стоимость запасов');
        await shoot(wrap, VALUE_SHOT);
    });

    it('группировка журнала обновляет фильтр и счётчик без перезагрузки', async () => {
        await fixture<TestEl>(html`
            <div style="width:1040px;">
                <stock-valuation-journal-page></stock-valuation-journal-page>
            </div>
        `);
        const page = pageOf('stock-valuation-journal-page');
        await elementUpdated(page);
        seedStock();
        const root = shadow(page);
        const wrap = root.querySelector('.wrap');
        const group = root.querySelector<TestEl>('[data-group-by]');
        const bar = root.querySelector<TestEl>('platform-filter-bar');
        if (!(wrap instanceof HTMLElement) || !group || !bar) throw new Error('journal grouping required');
        await waitUntil(() => group.label === 'Группировка', 'valuation journal');
        expect(getComputedStyle(wrap).paddingTop).to.equal('24px');
        expect(bar.activeCount).to.equal(0);
        group.dispatchEvent(new CustomEvent('change', { detail: { value: 'day' } }));
        await elementUpdated(page);
        expect(group.value).to.equal('day');
        expect(bar.activeCount).to.equal(1);
        await shoot(wrap, JOURNAL_SHOT);
    });
});
