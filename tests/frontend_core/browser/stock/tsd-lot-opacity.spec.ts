/**
 * Партия на терминале склада: «Подтвердить» без номера и во время записи
 * берёт общую непрозрачность. Пробельный номер кнопку не включает.
 * Пока запись идёт, повторный клик команду не шлёт.
 */

import { mountTsdTokens, unmountTsdTokens } from './tsd-tokens.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapTsdRun, runPage, seedTsd, type RunPage } from './tsd-run-fixture.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';

const EMPTY_SHOT = '/tmp/tsd-lot-empty.png';
const READY_SHOT = '/tmp/tsd-lot-ready.png';
const BUSY_SHOT = '/tmp/tsd-lot-busy.png';
const realRequest = platformWs.request;

function lotButton(root: RunPage): HTMLButtonElement {
    const button = shadow(root).querySelector('button.lot-ok');
    if (!(button instanceof HTMLButtonElement)) throw new Error('lot confirm required');
    return button;
}

function lotNameField(root: RunPage): HTMLElement {
    const field = shadow(root).querySelector('platform-field.lot-input:not(.lot-date)');
    if (!(field instanceof HTMLElement)) throw new Error('lot name field required');
    return field;
}

function openQuantity(): void {
    getPlatformBus().dispatch('stock/tsd_session/step_applied', {
        context: {
            flow: 'receive',
            step: 'quantity',
            product_id: 'prod-steel',
            lot_id: null,
            lot_name: null,
            serial: null,
        },
        barcode: '',
        hint: '',
    }, { source: 'local' });
}

function setLotName(root: RunPage, value: string): void {
    lotNameField(root).dispatchEvent(new CustomEvent('change', {
        detail: { value },
        bubbles: true,
        composed: true,
    }));
}

function readFieldValue(field: HTMLElement): string {
    if (!('value' in field)) throw new Error('lot field value required');
    const value = field.value;
    if (typeof value !== 'string') throw new Error('lot field value required');
    return value;
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 280 || height < 180 || box.top < 0) {
        throw new Error(`tsd lot clip ${path} ${box.x},${box.y} ${box.width}x${height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('tsd lot confirm opacity', function () {
    this.timeout(20_000);
    const lotCalls: string[] = [];

    beforeEach(async () => {
        lotCalls.length = 0;
        bootstrapTsdRun();
        platformWs.request = (opts) => {
            if (opts.type === 'stock/scan/lot_requested') {
                const payload = opts.payload;
                const name = payload !== null && typeof payload === 'object' && 'lot_name' in payload
                    ? payload.lot_name
                    : '';
                if (typeof name !== 'string') throw new Error('lot_name required');
                lotCalls.push(name);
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

    it('пустой номер и запись партии гасят подтверждение общей непрозрачностью', async () => {
        const root = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <span id="title-size" style="display:none;font-size:var(--text-2xl);"></span>
            <div style="width:420px;padding:24px;">
                <stock-tsd-run></stock-tsd-run>
            </div>
        `);
        const muted = document.querySelector('#muted');
        const titleSize = document.querySelector('#title-size');
        if (!(muted instanceof HTMLElement) || !(titleSize instanceof HTMLElement)) {
            throw new Error('tsd lot probes required');
        }
        const mutedOpacity = getComputedStyle(muted).opacity;
        const titleFont = getComputedStyle(titleSize).fontSize;
        const run = runPage();
        await elementUpdated(run);
        seedTsd();
        openQuantity();
        await elementUpdated(run);
        await waitUntil(() => {
            const button = shadow(run).querySelector('button.lot-ok');
            const text = shadow(run).textContent;
            return button instanceof HTMLButtonElement
                && text !== null
                && text.includes('Сталь корпуса')
                && text.includes('Подтвердить')
                && text.includes('Партия');
        }, 'lot panel', { timeout: 4000 });

        const panel = shadow(run).querySelector('.lot-panel');
        const title = shadow(run).querySelector('.lot-title');
        const runTitle = shadow(run).querySelector('.run-title');
        if (!(panel instanceof HTMLElement) || !(title instanceof HTMLElement) || !(runTitle instanceof HTMLElement)) {
            throw new Error('lot panel chrome required');
        }
        const panelStyle = getComputedStyle(panel);
        expect(panelStyle.paddingTop).to.equal('16px');
        expect(panelStyle.paddingLeft).to.equal('16px');
        expect(panelStyle.borderRadius).to.equal('24px');
        expect(getComputedStyle(run).paddingTop).to.equal('0px');
        expect(getComputedStyle(title).fontSize).to.equal(titleFont);
        expect(runTitle.textContent).to.equal('Приёмка');

        const empty = lotButton(run);
        expect(empty.disabled).to.equal(true);
        expect(empty.textContent !== null && empty.textContent.includes('Подтвердить')).to.equal(true);
        await waitUntil(
            () => getComputedStyle(empty).opacity === mutedOpacity,
            'empty lot opacity',
            { timeout: 2000 },
        );
        expect(getComputedStyle(empty).cursor).to.equal('not-allowed');
        empty.click();
        expect(lotCalls.length).to.equal(0);
        await shoot(panel, EMPTY_SHOT);

        setLotName(run, '   ');
        await elementUpdated(run);
        const blank = lotButton(run);
        expect(blank.disabled).to.equal(true);
        expect(getComputedStyle(blank).opacity).to.equal(mutedOpacity);
        blank.click();
        expect(lotCalls.length).to.equal(0);

        setLotName(run, 'LOT-14');
        await elementUpdated(run);
        const ready = lotButton(run);
        await waitUntil(
            () => ready.disabled === false && getComputedStyle(ready).opacity === '1',
            'ready lot opacity',
            { timeout: 2000 },
        );
        expect(ready.textContent !== null && ready.textContent.includes('Подтвердить')).to.equal(true);
        expect(readFieldValue(lotNameField(run))).to.equal('LOT-14');
        await shoot(panel, READY_SHOT);

        getPlatformBus().dispatch('stock/scan_lot/requested', {
            warehouse_id: 'wh-yard',
            lot_name: 'LOT-14',
        }, { source: 'local' });
        await elementUpdated(run);
        await waitUntil(() => {
            const button = shadow(run).querySelector('button.lot-ok');
            return button instanceof HTMLButtonElement
                && button.disabled
                && button.querySelector('platform-spinner') !== null
                && getComputedStyle(button).opacity === mutedOpacity;
        }, 'busy lot opacity', { timeout: 3000 });
        const busy = lotButton(run);
        expect(lotCalls).to.deep.equal(['LOT-14']);
        busy.click();
        expect(lotCalls.length).to.equal(1);
        expect(getComputedStyle(busy).cursor).to.equal('not-allowed');
        await shoot(panel, BUSY_SHOT);
    });
});
