/**
 * Подписи листа исключения TSD используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import stockTsdEn from '../../../../core/i18n/translations/en/stock_tsd.json' with { type: 'json' };
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import {
    stockTsdSessionSlice,
    stockTsdContextSlice,
    stockTsdOutboxSlice,
    stockMoveLinesExceptionOp,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import '@platform/lib/components/platform-bottom-sheet-stack.js';
import '../../../../apps/stock/ui/pages/tsd/tsd-exception-sheet.js';
import { settleAnimations, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const TSD_STYLE_ID = 'tsd-exception-tracking-tokens';
const SHOT = '/tmp/tsd-exception-label-tracking.png';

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

function mountTsdTokens() {
    const style = document.createElement('style');
    style.id = TSD_STYLE_ID;
    style.textContent = `
        :root {
            --tsd-touch-min: 56px;
            --tsd-touch-lg: 72px;
            --tsd-touch-xl: 88px;
            --tsd-text-body: var(--text-lg);
            --tsd-text-title: var(--text-2xl);
            --tsd-text-hero: var(--text-3xl);
            --tsd-error: #dc2626;
            --tsd-error-subtle: #fee2e2;
        }
    `;
    document.head.appendChild(style);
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
    const sheet = document.querySelector('stock-tsd-exception-sheet');
    if (!(sheet instanceof HTMLElement) || sheet.shadowRoot === null) {
        throw new Error('exception sheet required');
    }
    return sheet;
}

describe('tsd exception label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('stock_tsd');
        document.documentElement.setAttribute('data-theme', 'light');
        bootstrapTestBus({
            factories: [
                stockTsdSessionSlice,
                stockTsdContextSlice,
                stockTsdOutboxSlice,
                stockMoveLinesExceptionOp,
                platformFileCreateOp,
            ],
        });
        seedTsd();
        await loadTokens();
        mountTsdTokens();
        await setViewport({ width: 420, height: 2000 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        document.documentElement.removeAttribute('data-theme');
        document.getElementById(TSD_STYLE_ID)?.remove();
        document.querySelectorAll('stock-tsd-exception-sheet, platform-bottom-sheet-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('подписи исключения стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="section" style="display:none;font-size:var(--text-sm);letter-spacing:var(--tracking-wide);"></span>
                <platform-bottom-sheet-stack></platform-bottom-sheet-stack>
            </div>
        `);
        getPlatformBus().dispatch(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, {
            kind: 'stock.tsd_exception',
            props: { move_line_id: 'ml_1', max_qty: '5' },
        });
        await elementUpdated(stage);
        seedTsd();
        await waitUntil(() => {
            const sheet = document.querySelector('stock-tsd-exception-sheet');
            const text = sheet instanceof HTMLElement ? sheet.shadowRoot?.textContent ?? '' : '';
            return text.includes('Line problem')
                && text.includes('Reason')
                && text.includes('Not on shelf')
                && text.includes('Shortage, pcs')
                && text.includes('up to 5')
                && text.includes('Photo')
                && text.includes('Send report');
        }, 'exception sheet ready', { timeout: 4000 });

        const probe = document.querySelector('#section');
        const title = sheetRoot().shadowRoot?.querySelector('.section-title');
        if (!(probe instanceof HTMLElement) || !(title instanceof HTMLElement)) {
            throw new Error('exception section title required');
        }
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const panel = sheetRoot().shadowRoot?.querySelector('.panel');
        if (!(panel instanceof HTMLElement)) throw new Error('exception panel required');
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
