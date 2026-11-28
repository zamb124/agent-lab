/**
 * Подписи плиток дашборда используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import {
    billingSubscriptionLoadOp,
    billingUsageLoadOp,
} from '../../../../apps/frontend/ui/events/resources/billing.resource.js';
import { servicesStatusLoadOp } from '../../../../apps/frontend/ui/events/resources/services-status.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/components/dashboard/dashboard-stat-strip.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/dashboard-stat-tile-tracking.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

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

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

describe('dashboard stat tile tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/billing/subscription_requested') {
                return Promise.resolve({
                    plan: 'basic',
                    balance: 1200,
                    current_month_spent: 800,
                });
            }
            if (opts.type === 'frontend/billing/usage_requested') {
                return Promise.resolve({});
            }
            return Promise.resolve({});
        };
        window.fetch = (input: RequestInfo | URL) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/frontend/api/services/status')) {
                return Promise.resolve(new Response(JSON.stringify({
                    items: [
                        { name: 'flows', status: 'ok' },
                        { name: 'sync', status: 'ok' },
                    ],
                    total: 2,
                    limit: 100,
                    offset: 0,
                }), { status: 200, headers: { 'content-type': 'application/json' } }));
            }
            return Promise.reject(new Error(`unexpected fetch ${url}`));
        };
        bootstrapTestBus({
            factories: [billingSubscriptionLoadOp, billingUsageLoadOp, servicesStatusLoadOp],
        });
        seedFrontend();
        await loadTokens();
        await setViewport({ width: 1280, height: 480 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('подписи метрик стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="gap" style="display:flex;gap:var(--space-1);"></span>
                <platform-island style="display:block;width:1080px;">
                    <dashboard-stat-strip></dashboard-stat-strip>
                </platform-island>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const strip = document.querySelector('dashboard-stat-strip');
            if (!(strip instanceof HTMLElement) || strip.shadowRoot === null) return false;
            const texts = [...strip.shadowRoot.querySelectorAll('dashboard-stat-tile')].map((tile) => (
                tile instanceof HTMLElement ? tile.shadowRoot?.textContent ?? '' : ''
            ));
            const joined = texts.join('\n');
            return joined.includes('Plan') && joined.includes('Basic') && joined.includes('2 / 2');
        }, 'dashboard strip ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const gap = document.querySelector('#gap');
        const strip = document.querySelector('dashboard-stat-strip');
        const tile = strip instanceof HTMLElement ? strip.shadowRoot?.querySelector('dashboard-stat-tile') : null;
        const label = tile instanceof HTMLElement ? tile.shadowRoot?.querySelector('.label') : null;
        const body = tile instanceof HTMLElement ? tile.shadowRoot?.querySelector('.body') : null;
        if (!(track instanceof HTMLElement) || !(gap instanceof HTMLElement) || !(label instanceof HTMLElement) || !(body instanceof HTMLElement)) {
            throw new Error('dashboard tile label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(body).gap).to.equal(getComputedStyle(gap).gap);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('dashboard island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
