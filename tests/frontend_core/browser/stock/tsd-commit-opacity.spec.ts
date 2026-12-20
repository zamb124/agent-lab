/**
 * Проверка на терминале: бегунок проводки берёт общую непрозрачность,
 * пока запись идёт. Повторный Enter и сдвиг пальцем вторую команду не шлют.
 */

import { mountTsdTokens, unmountTsdTokens } from './tsd-tokens.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapTsdRun, runPage, seedTsd } from './tsd-run-fixture.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { tsdScanIdle } from '../../../../apps/stock/ui/pages/tsd/scan/tsd-scan-lock.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { emulateMedia, executeServerCommand, sendMouse, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const READY_SHOT = '/tmp/tsd-commit-ready.png';
const BUSY_SHOT = '/tmp/tsd-commit-busy.png';
const realRequest = platformWs.request;

function slider(root: HTMLElement): HTMLElement {
    const track = shadow(root).querySelector('.commit-btn');
    if (!(track instanceof HTMLElement)) throw new Error('commit slider required');
    return track;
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

describe('терминал Stock, ввод и проводка', function () {
    this.timeout(20_000);
    const commits: string[] = [];

    beforeEach(async () => {
        commits.length = 0;
        bootstrapTsdRun();
        platformWs.request = (opts) => {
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
        unmountTsdTokens();
        fixtureCleanup();
    });

    function openQuantity(flow = 'receive', move = 'move-hull'): void {
        getPlatformBus().dispatch('stock/tsd_session/run_opened', {
            context: { flow, step: 'quantity', product_id: 'prod-steel', lot_name: 'LOT-14' },
            move_id: move, expected: { quantity: 12.5, product_id: 'prod-steel' },
        }, { source: 'local' });
    }

    it('количество на 320 px, подстановка, шаги, запрет пустого и нуля вне пересчёта', async () => {
        openReview();
        openQuantity();
        await setViewport({ width: 320, height: 900 });
        const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
        const root = shadow(run);
        const ok = qs<HTMLButtonElement>(root, '.ok');
        const amount = () => qs(root, '.qty-display').textContent?.trim();
        const tap = async (selector: string) => {
            const button = qs<HTMLButtonElement>(root, selector);
            const r = button.getBoundingClientRect();
            expect(r.height).to.be.at.least(56);
            expect(r.width).to.be.at.least(56);
            if (matchMedia('(pointer: coarse)').matches) {
                await executeServerCommand('tap-control', { x: r.left + r.width / 2, y: r.top + r.height / 2 });
            } else button.click();
            await elementUpdated(run);
        };
        expect(ok.disabled).to.equal(true);
        await tap('.numpad button:nth-child(11)');
        expect(ok.disabled).to.equal(true);
        await tap('.numpad button:nth-child(12)');
        await tap('.numpad button:nth-child(10)');
        expect(ok.disabled).to.equal(true);
        await tap('.qty-fill');
        expect(amount()).to.equal('12.5');
        await tap('.qty-step button:last-child');
        expect(amount()).to.equal('13.5');
        await tap('.qty-step button:first-child');
        expect(amount()).to.equal('12.5');
        expect(ok.disabled).to.equal(false);
        expect(run.scrollWidth).to.be.at.most(run.clientWidth);
        openQuantity('count', 'move-count');
        await elementUpdated(run);
        expect(ok.disabled).to.equal(true);
        await tap('.numpad button:nth-child(10)');
        expect(ok.disabled).to.equal(false);
    });

    it('отказ сохраняет дробь, двойной ввод не дублирует запрос, поздний ответ не меняет другую строку', async () => {
        openReview();
        openQuantity();
        const request = platformWs.request;
        const values: unknown[] = [];
        let finish: (() => void) | undefined;
        const result = new Promise((resolve) => {
            finish = () => resolve({ context: { flow: 'receive', step: 'review' } });
        });
        platformWs.request = (opts) => {
            if (opts.type !== 'stock/scan/quantity_requested') return request(opts);
            const payload = opts.payload;
            if (!payload || typeof payload !== 'object' || !('quantity' in payload)) throw new Error('quantity missing');
            values.push(payload.quantity);
            if (values.length === 1) return Promise.reject(new WsTransportError('Denied', 'forbidden'));
            return result;
        };
        const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
        const root = shadow(run);
        qs(root, '.qty-fill').click();
        await elementUpdated(run);
        const ok = qs<HTMLButtonElement>(root, '.ok');
        ok.click();
        ok.click();
        await tsdScanIdle();
        await elementUpdated(run);
        expect(values).to.deep.equal([12.5]);
        expect(qs(root, '.qty-display').textContent?.trim()).to.equal('12.5');
        expect(root.querySelector('[role="alert"]')).to.exist;
        ok.click();
        await elementUpdated(run);
        expect(ok.disabled).to.equal(true);
        openQuantity('count', 'move-next');
        finish?.();
        await tsdScanIdle();
        await elementUpdated(run);
        expect(values).to.deep.equal([12.5, 12.5]);
        expect(qs(root, '.qty-display').textContent?.trim()).to.equal('0');
        expect(root.querySelector('[role="alert"]')).to.equal(null);
    });

    it('реальная мышь ведёт бегунок, редактирование закрыто до открытия следующей строки', async () => {
        openReview();
        const request = platformWs.request;
        let finish: (() => void) | undefined;
        const nextLine = new Promise((resolve) => {
            finish = () => resolve({ context: { flow: 'receive', step: 'quantity' }, move_id: 'move-next' });
        });
        platformWs.request = (opts) => {
            if (opts.type === 'stock/scan/commit_requested') {
                commits.push(commitMoveId(opts.payload));
                return Promise.resolve({ expected: { move_line_id: 'line-next' } });
            }
            if (opts.type === 'stock/scan/open_requested') return nextLine;
            return request(opts);
        };
        const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
        const track = slider(run);
        const rect = track.getBoundingClientRect();
        const y = Math.round(rect.top + rect.height / 2);
        await sendMouse({ type: 'move', position: [Math.round(rect.left + 36), y] });
        await sendMouse({ type: 'down' });
        try {
            await sendMouse({ type: 'move', position: [Math.round(rect.right - 24), y] });
            expect(track.getAttribute('aria-valuenow')).to.equal('100');
        } finally {
            await sendMouse({ type: 'up' });
        }
        await waitUntil(() => commits.length === 1);
        let scansReady = false;
        const idle = tsdScanIdle().then(() => { scansReady = true; });
        await elementUpdated(run);
        expect(scansReady).to.equal(false);
        expect(qs<HTMLButtonElement>(shadow(run), '.line-del').disabled).to.equal(true);
        expect(qs<HTMLButtonElement>(shadow(run), '.run-close').disabled).to.equal(true);
        finish?.();
        await idle;
        await elementUpdated(run);
        expect(shadow(run).querySelector('.numpad')).to.exist;
    });

    it('отказ правил не повторяется, таймаут повторяет проводку с прежним ключом', async () => {
        openReview();
        const request = platformWs.request;
        const keys: unknown[] = [];
        platformWs.request = (opts) => {
            if (opts.type !== 'stock/scan/commit_requested') return request(opts);
            const payload = opts.payload;
            if (typeof payload !== 'object' || !payload || !('idempotency_key' in payload)) throw new Error('missing key');
            keys.push(payload.idempotency_key);
            return Promise.reject(new WsTransportError('Failed', keys.length === 1 ? 'forbidden' : 'ws_timeout'));
        };
        const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
        const track = slider(run);
        for (const count of [1, 3]) {
            track.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
            await tsdScanIdle();
            await elementUpdated(run);
            expect(keys.length).to.equal(count);
            expect(new Set(keys).size).to.equal(1);
            expect(track.getAttribute('aria-disabled')).to.equal('false');
            expect(shadow(run).querySelector('[role="alert"]')).to.exist;
        }
    });

    for (const cancel of ['pointercancel', 'lostpointercapture', 'blur', 'Escape', 'return', 'outside']) {
        it(`${cancel} после порога отменяет проводку и освобождает следующий жест`, async () => {
            openReview();
            const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
            const track = slider(run);
            track.setPointerCapture = () => {};
            const bounds = track.getBoundingClientRect();
            const pointer = (type: string, x: number, y = bounds.top + 20) => track.dispatchEvent(new PointerEvent(type, {
                pointerId: 17, isPrimary: true, clientX: x + bounds.left, clientY: y, bubbles: true,
            }));
            const end = track.clientWidth - 4;
            expect(end).to.be.greaterThan(100);
            pointer('pointerdown', 10);
            pointer('pointermove', end);
            await elementUpdated(run);
            expect(track.getAttribute('aria-valuenow')).to.equal('100');
            if (cancel === 'blur') window.dispatchEvent(new Event('blur'));
            else if (cancel === 'Escape') track.dispatchEvent(new KeyboardEvent('keydown', { key: cancel }));
            else if (cancel !== 'return' && cancel !== 'outside') pointer(cancel, end);
            pointer('pointerup', cancel === 'return' ? 10 : end, cancel === 'outside' ? bounds.bottom + 10 : undefined);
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
        track.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
        track.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', repeat: true }));
        await elementUpdated(run);
        expect(commits).to.deep.equal([]);
        for (const key of ['Enter', ' ']) track.dispatchEvent(new KeyboardEvent('keydown', { key }));
        await elementUpdated(run);
        expect(commits).to.deep.equal(['move-hull']);
        expect(track.getAttribute('aria-disabled')).to.equal('true');
    });

    it('при сокращении движения бегунок возвращается сразу, подсказка остаётся статичной', async () => {
        openReview();
        await emulateMedia({ reducedMotion: 'reduce' });
        try {
            const run = await fixture<TestEl>(html`<stock-tsd-run></stock-tsd-run>`);
            const track = slider(run);
            for (const selector of ['.commit-thumb', '.commit-fill']) {
                const style = getComputedStyle(qs(track, selector));
                expect(style.transitionDuration).to.equal('0s');
            }
            expect(getComputedStyle(qs(track, '.commit-hint platform-icon')).animationName).to.equal('none');
        } finally {
            await emulateMedia({ reducedMotion: 'no-preference' });
        }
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

        seedTsd();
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
