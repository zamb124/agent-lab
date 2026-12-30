/**
 * Подписи плиток дашборда используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { FRONTEND_ROUTES, PUBLIC_ROUTE_KEYS } from '../../../../apps/frontend/ui/app/frontend-routes.js';
import { PLATFORM_SERVICES } from '@platform/lib/utils/platform-services-catalog.js';
import type { PlatformServicesLauncher } from '@platform/lib/components/platform-services-launcher.js';
import '../../../../apps/frontend/ui/pages/dashboard-page.js';
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import billingEn from '../../../../core/i18n/translations/en/billing.json' with { type: 'json' };
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { billingSubscriptionLoadOp } from '../../../../apps/frontend/ui/events/resources/billing.resource.js';
import { servicesStatusLoadOp } from '../../../../apps/frontend/ui/events/resources/services-status.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/dashboard-stat-tile-tracking.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn, billing: billingEn } },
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
    let syncStatus: 'healthy' | 'unhealthy';
    let statusRequests: number;

    beforeEach(async () => {
        syncStatus = 'healthy';
        statusRequests = 0;
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/billing/subscription_requested') {
                return Promise.resolve({
                    plan: 'basic',
                    balance: 1200,
                    available_balance: 950,
                    router_held: 250,
                    current_month_spent: '0.0000000000000123456789',
                });
            }
            return Promise.resolve({});
        };
        window.fetch = (input: RequestInfo | URL) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/frontend/api/services/status')) {
                statusRequests++;
                return Promise.resolve(new Response(JSON.stringify({
                    items: [
                        { name: 'flows', status: 'healthy', url: '/flows', response_time: 4 },
                        { name: 'sync', status: syncStatus, url: '/sync', response_time: syncStatus === 'healthy' ? 8 : null },
                    ],
                    total: 2,
                    limit: 100,
                    offset: 0,
                }), { status: 200, headers: { 'content-type': 'application/json' } }));
            }
            return Promise.reject(new Error(`unexpected fetch ${url}`));
        };
        bootstrapTestBus({
            factories: [billingSubscriptionLoadOp, servicesStatusLoadOp],
        });
        seedFrontend();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 480 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('открывает локальные модели только из закрытого раздела AI Router', async () => {
        const routes = FRONTEND_ROUTES.filter(route => route.path === 'ai-router/models');
        expect(routes).to.have.length(1);
        expect(routes[0]?.parent).to.equal('ai-router');
        expect(PUBLIC_ROUTE_KEYS.has(routes[0]!.key)).to.equal(false);
        const grid = await fixture<TestEl>(html`<dashboard-services-grid></dashboard-services-grid>`);
        const launcher = grid.shadowRoot!.querySelector<PlatformServicesLauncher>('platform-services-launcher')!;
        await launcher.updateComplete;
        const ids = [...launcher.shadowRoot!.querySelectorAll('[data-service-id]')].map(tile => tile.getAttribute('data-service-id'));
        expect(ids).to.include('flows');
        expect(new Set(ids).size).to.equal(ids.length);
        expect(ids).to.deep.equal(launcher.includeServiceIds?.filter(id => id !== 'grafana'));
        expect(ids).not.to.include('inference');
        expect(launcher.shadowRoot!.querySelector('.catalog-info')).to.exist;
        expect(PLATFORM_SERVICES.map(service => service.id)).not.to.include('inference');
        for (const locale of [platformEn, platformRu]) {
            expect(locale.apps).not.to.have.property('inference');
            for (const service of PLATFORM_SERVICES) {
                expect(locale).to.have.nested.property(service.nameKey);
                expect(locale).to.have.nested.property(service.nameKey.replace(/\.name$/, '.menu_description'));
            }
        }
    });

    async function renderStrip(expectedOnline: string) {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="gap" style="display:flex;gap:var(--space-1);"></span>
                <platform-island style="display:block;width:1080px;">
                    <dashboard-page></dashboard-page>
                </platform-island>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const strip = document.querySelector('dashboard-page')?.shadowRoot?.querySelector('dashboard-stat-strip');
            if (!(strip instanceof HTMLElement) || strip.shadowRoot === null) return false;
            const texts = [...strip.shadowRoot.querySelectorAll('dashboard-stat-tile')].map((tile) => (
                tile instanceof HTMLElement ? tile.shadowRoot?.textContent ?? '' : ''
            ));
            const joined = texts.join('\n');
            return joined.includes('Plan') && joined.includes('Basic') && joined.includes('950') && joined.includes(expectedOnline);
        }, 'dashboard strip ready', { timeout: 4000 });

        const grid = stage.querySelector('dashboard-page')!.shadowRoot!.querySelector('dashboard-services-grid')!;
        const launcher = grid.shadowRoot!.querySelector<PlatformServicesLauncher>('platform-services-launcher')!;
        expect(launcher.healthByServiceId?.sync).to.equal(syncStatus);
        expect(statusRequests).to.equal(1);
        const spent = stage.querySelector('dashboard-page')!.shadowRoot!.querySelector('dashboard-stat-strip')!
            .shadowRoot!.querySelectorAll('dashboard-stat-tile')[2];
        expect(spent?.getAttribute('value')).to.equal('0.0000000000000123456789 ₽');
        return stage;
    }

    it('учитывает недоступный сервис только в общем количестве', async () => {
        syncStatus = 'unhealthy';
        await renderStrip('1 / 2');
    });

    it('подписи метрик стоят на общем трекинге', async () => {
        const stage = await renderStrip('2 / 2');
        const track = document.querySelector('#track');
        const gap = document.querySelector('#gap');
        const strip = document.querySelector('dashboard-page')?.shadowRoot?.querySelector('dashboard-stat-strip');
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
