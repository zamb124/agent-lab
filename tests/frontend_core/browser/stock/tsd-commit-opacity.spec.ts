/**
 * Проверка на терминале: бегунок проводки берёт общую непрозрачность,
 * пока запись идёт. Повторный Enter и сдвиг пальцем вторую команду не шлют.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { tsdTokens } from '../../../../apps/stock/ui/pages/tsd/tsd-tokens.js';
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

const READY_SHOT = '/tmp/tsd-commit-ready.png';
const BUSY_SHOT = '/tmp/tsd-commit-busy.png';
const TSD_STYLE_ID = 'tsd-commit-opacity-tokens';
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

function slider(root: RunPage): HTMLElement {
    const track = shadow(root).querySelector('.commit-btn');
    if (!(track instanceof HTMLElement)) throw new Error('commit slider required');
    return track;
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
    style.textContent = tsdTokens.cssText.replace(':host', ':root');
    document.head.appendChild(style);
}

function commitMoveId(payload: unknown): string {
    if (payload === null || typeof payload !== 'object') throw new Error('commit payload required');
    if (!('move_id' in payload) || typeof payload.move_id !== 'string') {
        throw new Error('commit move required');
    }
    if (payload.move_id !== 'move-hull') throw new Error('commit move required');
    if (!('idempotency_key' in payload) || typeof payload.idempotency_key !== 'string' || payload.idempotency_key === '') {
        throw new Error('commit key required');
    }
    return payload.move_id;
}

function openReview(): void {
    getPlatformBus().dispatch('stock/tsd_context/warehouse_set', {
        warehouse_id: 'wh-yard',
        warehouse_name: 'Северная верфь',
    }, { source: 'local' });
    getPlatformBus().dispatch('stock/tsd_session/run_opened', {
        context: {
            flow: 'receive',
            step: 'review',
            lines: [{
                location_id: 'loc-recv',
                location_dest_id: 'loc-bin',
                product_id: 'prod-steel',
                quantity: 12,
                lot_name: 'LOT-14',
            }],
        },
        move_id: 'move-hull',
    }, { source: 'local' });
}

function gradientStops(image: string): Array<[number, number, number]> {
    const stops: Array<[number, number, number]> = [];
    const rgb = /rgb\((\d+),\s*(\d+),\s*(\d+)\)/g;
    let match = rgb.exec(image);
    while (match !== null) {
        const red = match[1];
        const green = match[2];
        const blue = match[3];
        if (red === undefined || green === undefined || blue === undefined) {
            throw new Error(`commit gradient ${image}`);
        }
        stops.push([Number(red), Number(green), Number(blue)]);
        match = rgb.exec(image);
    }
    const wide = /color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\)/g;
    let wideMatch = wide.exec(image);
    while (wideMatch !== null) {
        const red = wideMatch[1];
        const green = wideMatch[2];
        const blue = wideMatch[3];
        if (red === undefined || green === undefined || blue === undefined) {
            throw new Error(`commit gradient ${image}`);
        }
        stops.push([
            Math.round(Number(red) * 255),
            Math.round(Number(green) * 255),
            Math.round(Number(blue) * 255),
        ]);
        wideMatch = wide.exec(image);
    }
    if (stops.length !== 2) throw new Error(`commit gradient ${image}`);
    return stops;
}

function shadowUsesSuccess(shadow: string, okRgb: [number, number, number]): boolean {
    const red = okRgb[0];
    const green = okRgb[1];
    const blue = okRgb[2];
    if (red === undefined || green === undefined || blue === undefined) return false;
    if (shadow.includes(`${red}, ${green}, ${blue}`)) return true;
    const wide = /color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)/.exec(shadow);
    if (wide === null) return false;
    const wideRed = wide[1];
    const wideGreen = wide[2];
    const wideBlue = wide[3];
    if (wideRed === undefined || wideGreen === undefined || wideBlue === undefined) return false;
    return Math.abs(Math.round(Number(wideRed) * 255) - red) <= 1
        && Math.abs(Math.round(Number(wideGreen) * 255) - green) <= 1
        && Math.abs(Math.round(Number(wideBlue) * 255) - blue) <= 1;
}

function rgbChannels(color: string): [number, number, number] {
    const match = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(color);
    if (match === null) throw new Error(`color ${color}`);
    const red = match[1];
    const green = match[2];
    const blue = match[3];
    if (red === undefined || green === undefined || blue === undefined) throw new Error(`color ${color}`);
    return [Number(red), Number(green), Number(blue)];
}

function chevronOpacity(root: HTMLElement): { rest: string; peak: string; still: string } {
    let rest = '';
    let peak = '';
    let still = '';
    for (const sheet of shadow(root).adoptedStyleSheets) {
        for (const rule of sheet.cssRules) {
            if (rule instanceof CSSStyleRule && rule.selectorText === '.commit-hint platform-icon') {
                rest = rule.style.opacity;
            }
            if (rule instanceof CSSKeyframesRule && rule.name === 'commit-chev') {
                for (const frame of rule.cssRules) {
                    if (!(frame instanceof CSSKeyframeRule)) continue;
                    const stops = frame.keyText.split(',').map((stop) => stop.trim());
                    if (stops.includes('0%') || stops.includes('100%')) rest = frame.style.opacity;
                    if (stops.includes('50%')) peak = frame.style.opacity;
                }
            }
            if (rule instanceof CSSMediaRule && rule.conditionText.includes('prefers-reduced-motion')) {
                for (const inner of rule.cssRules) {
                    if (inner instanceof CSSStyleRule && inner.selectorText === '.commit-hint platform-icon') {
                        still = inner.style.opacity;
                    }
                }
            }
        }
    }
    if (rest === '' || peak === '' || still === '') throw new Error('chevron opacity rules required');
    return { rest, peak, still };
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 280 || height < 180 || box.top < 0) {
        throw new Error(`tsd commit clip ${path} ${box.x},${box.y} ${box.width}x${height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('tsd commit opacity', function () {
    this.timeout(20_000);
    const commits: string[] = [];

    beforeEach(async () => {
        commits.length = 0;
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
                    items: [{ product_id: 'prod-steel', name: 'Сталь корпуса', tracking: 'lot' }],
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
            if (opts.type === 'stock/scan/commit_requested') {
                commits.push(commitMoveId(opts.payload));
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

    for (const cancel of ['pointercancel', 'lostpointercapture', 'blur', 'Escape', 'return']) {
        it(`${cancel} после порога отменяет проводку и освобождает следующий жест`, async () => {
            openReview();
            const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
            const track = slider(run);
            track.setPointerCapture = () => {};
            const pointer = (type: string, x: number) => track.dispatchEvent(new PointerEvent(type, {
                pointerId: 17, isPrimary: true, clientX: x, bubbles: true,
            }));
            const end = track.clientWidth;
            expect(end).to.be.greaterThan(100);
            pointer('pointerdown', 10);
            pointer('pointermove', end);
            await elementUpdated(run);
            expect(track.getAttribute('aria-valuenow')).to.equal('100');
            if (cancel === 'blur') window.dispatchEvent(new Event('blur'));
            else if (cancel === 'Escape') track.dispatchEvent(new KeyboardEvent('keydown', { key: cancel }));
            else if (cancel !== 'return') pointer(cancel, end);
            pointer('pointerup', cancel === 'return' ? 10 : end);
            await elementUpdated(run);
            expect(commits).to.deep.equal([]);
            expect(track.getAttribute('aria-valuenow')).to.equal('0');
            pointer('pointerdown', 10);
            pointer('pointerup', end);
            await waitUntil(() => commits.length > 0);
            expect(commits).to.deep.equal(['move-hull']);
        });
    }

    it('автоповтор не проводит строку, два нажатия до отрисовки дают одну команду', async () => {
        openReview();
        const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
        const track = slider(run);
        track.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', repeat: true }));
        await elementUpdated(run);
        expect(commits).to.deep.equal([]);
        for (const key of ['Enter', ' ']) track.dispatchEvent(new KeyboardEvent('keydown', { key }));
        await elementUpdated(run);
        expect(commits).to.deep.equal(['move-hull']);
        expect(track.getAttribute('aria-disabled')).to.equal('true');
    });

    it('проводка гасит бегунок общей непрозрачностью', async () => {
        openReview();
        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <span id="ok" style="display:none;color:var(--success);background:var(--success-bg);"></span>
            <div style="width:420px;padding:24px;">
                <stock-tsd-run style="display:block;height:auto;min-height:max-content;flex:none;"></stock-tsd-run>
            </div>
        `);
        const muted = document.querySelector('#muted');
        const ok = document.querySelector('#ok');
        if (!(muted instanceof HTMLElement) || !(ok instanceof HTMLElement)) {
            throw new Error('tsd commit probe required');
        }
        const mutedOpacity = getComputedStyle(muted).opacity;
        const okColor = getComputedStyle(ok).color;
        const okBg = getComputedStyle(ok).backgroundColor;
        const run = runPage();
        await elementUpdated(run);
        seedTsd();
        await waitUntil(() => {
            const track = shadow(run).querySelector('.commit-btn');
            const text = shadow(run).textContent;
            return track instanceof HTMLElement
                && track.getAttribute('aria-label') === 'Завершить'
                && text !== null
                && text.includes('Завершить · 1')
                && text.includes('Сталь корпуса')
                && text.includes('LOT-14')
                && text.includes('Проверьте и подтвердите');
        }, 'review slider', { timeout: 4000 });

        const ready = slider(run);
        expect(ready.classList.contains('busy')).to.equal(false);
        expect(ready.querySelector('platform-spinner')).to.equal(null);
        expect(ready.querySelector('platform-icon') !== null).to.equal(true);
        expect(getComputedStyle(ready).opacity).to.equal('1');
        expect(getComputedStyle(ready).cursor).to.equal('pointer');
        expect(getComputedStyle(ready).height).to.equal('88px');
        expect(getComputedStyle(ready).borderRadius).to.equal('24px');
        expect(ready.tabIndex).to.equal(0);
        expect(getComputedStyle(run).paddingTop).to.equal('0px');
        const paint = getComputedStyle(ready);
        const stops = gradientStops(paint.backgroundImage);
        const start = stops[0];
        const end = stops[1];
        if (start === undefined || end === undefined) throw new Error('commit gradient required');
        const okRgb = rgbChannels(okColor);
        expect(start[0]).to.equal(okRgb[0]);
        expect(start[1]).to.equal(okRgb[1]);
        expect(start[2]).to.equal(okRgb[2]);
        const endGreen = end[1];
        const startGreen = start[1];
        if (endGreen === undefined || startGreen === undefined || endGreen >= startGreen) {
            throw new Error('commit gradient does not deepen');
        }
        expect(paint.boxShadow.includes('22, 163, 74')).to.equal(false);
        if (!shadowUsesSuccess(paint.boxShadow, okRgb)) {
            throw new Error(`commit shadow ${paint.boxShadow}`);
        }
        const banner = shadow(run).querySelector('.step-banner.review');
        if (!(banner instanceof HTMLElement)) throw new Error('review banner required');
        expect(getComputedStyle(banner).backgroundColor).to.equal(okBg);
        const surface = shadow(run).querySelector('.run');
        if (!(surface instanceof HTMLElement)) throw new Error('tsd run surface required');
        await waitUntil(() => {
            const title = shadow(run).querySelector('.step-title');
            if (!(title instanceof HTMLElement)) return false;
            const titleBox = title.getBoundingClientRect();
            const runBox = surface.getBoundingClientRect();
            const trackBox = ready.getBoundingClientRect();
            return titleBox.height > 16
                && titleBox.bottom <= runBox.bottom + 1
                && trackBox.bottom <= runBox.bottom + 1
                && trackBox.height >= 80;
        }, 'review frame', { timeout: 2000 });
        const pulse = chevronOpacity(run);
        expect(pulse.rest).to.equal('var(--opacity-disabled)');
        expect(pulse.peak).to.equal('1');
        expect(pulse.still).to.equal('var(--opacity-disabled)');
        await shoot(surface, READY_SHOT);

        ready.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        await elementUpdated(run);
        await waitUntil(() => {
            const track = shadow(run).querySelector('.commit-btn');
            const text = shadow(run).textContent;
            return track instanceof HTMLElement
                && track.classList.contains('busy')
                && track.querySelector('platform-spinner') !== null
                && getComputedStyle(track).opacity === mutedOpacity
                && text !== null
                && text.includes('Провести');
        }, 'commit busy', { timeout: 3000 });
        const busy = slider(run);
        expect(getComputedStyle(busy).cursor).to.equal('not-allowed');
        expect(busy.tabIndex).to.equal(-1);
        expect(commits).to.deep.equal(['move-hull']);
        busy.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        busy.dispatchEvent(new PointerEvent('pointerdown', {
            pointerId: 1,
            clientX: 24,
            bubbles: true,
        }));
        await elementUpdated(run);
        expect(commits).to.deep.equal(['move-hull']);
        expect(slider(run).classList.contains('sliding')).to.equal(false);
        const busySurface = shadow(run).querySelector('.run');
        if (!(busySurface instanceof HTMLElement)) throw new Error('tsd busy surface required');
        const trackBox = slider(run).getBoundingClientRect();
        const busyBox = busySurface.getBoundingClientRect();
        if (trackBox.bottom > busyBox.bottom + 1) throw new Error('commit slider outside the run');
        await shoot(busySurface, BUSY_SHOT);
    });
});
