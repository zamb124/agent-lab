/**
 * Край документа на острове один: padding="md", каркас склада и каркас витрины
 * начинаются с --island-page-inset. Заголовки стоят на одной линии от края острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/island-page-inset.png';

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

function titleBox(island: HTMLElement): DOMRect {
    const title = island.querySelector('.page-title');
    if (!(title instanceof HTMLElement)) throw new Error('page title required');
    return title.getBoundingClientRect();
}

function inset(island: HTMLElement): number {
    return titleBox(island).left - island.getBoundingClientRect().left;
}

describe('island page inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await loadTokens();
        await setViewport({ width: 1440, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовок острова, склада и витрины начинается на одном крае', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="island-stage" style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:stretch;">
                <platform-island id="crm" style="display:block;width:420px;height:220px;">
                    <h1 class="page-title" style="margin:0 0 var(--space-6);font-size:var(--text-3xl);font-weight:var(--font-bold);letter-spacing:var(--tracking-tight);color:var(--text-primary);">Задачи</h1>
                    <div style="color:var(--text-secondary);font-size:var(--text-base);">Остров md</div>
                </platform-island>
                <platform-island id="stock" padding="none" style="display:block;width:420px;height:220px;">
                    <div class="wrap" style="padding:var(--island-page-inset);box-sizing:border-box;">
                        <h1 class="page-title" style="margin:0 0 var(--space-6);font-size:var(--text-3xl);font-weight:var(--font-bold);letter-spacing:var(--tracking-tight);color:var(--text-primary);">Склад</h1>
                        <div style="color:var(--text-secondary);font-size:var(--text-base);">Каркас склада</div>
                    </div>
                </platform-island>
                <platform-island id="shop" padding="none" style="display:block;width:420px;height:220px;">
                    <div class="wrap" style="padding:var(--island-page-inset);box-sizing:border-box;">
                        <h1 class="page-title" style="margin:0 0 var(--space-6);font-size:var(--text-3xl);font-weight:var(--font-bold);letter-spacing:var(--tracking-tight);color:var(--text-primary);">Меню</h1>
                        <div style="color:var(--text-secondary);font-size:var(--text-base);">Каркас витрины</div>
                    </div>
                </platform-island>
            </div>
        `);
        await waitUntil(() => {
            const crm = document.querySelector('#crm');
            return crm instanceof HTMLElement && crm.shadowRoot?.querySelector('.island-content') instanceof HTMLElement;
        }, 'islands ready', { timeout: 4000 });

        const crm = document.querySelector('#crm');
        const stock = document.querySelector('#stock');
        const shop = document.querySelector('#shop');
        if (!(crm instanceof HTMLElement) || !(stock instanceof HTMLElement) || !(shop instanceof HTMLElement)) {
            throw new Error('comparison islands required');
        }
        const crmPad = getComputedStyle(qs(shadow(crm as TestEl), '.island-content')).paddingTop;
        const frame = document.createElement('div');
        frame.style.padding = 'var(--island-page-inset)';
        document.body.appendChild(frame);
        const framePad = getComputedStyle(frame).paddingTop;
        frame.remove();
        expect(crmPad).to.equal(framePad);
        expect(crmPad).to.not.equal('0px');

        const crmInset = inset(crm);
        const stockInset = inset(stock);
        const shopInset = inset(shop);
        expect(Math.abs(crmInset - stockInset)).to.be.below(0.5);
        expect(Math.abs(crmInset - shopInset)).to.be.below(0.5);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
