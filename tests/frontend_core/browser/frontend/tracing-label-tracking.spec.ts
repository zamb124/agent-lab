/**
 * Заголовки таблицы трейсинга используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import {
    tracingSpansList,
    tracingFacets,
    tracingTraceLoadOp,
} from '../../../../apps/frontend/ui/events/resources/tracing.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/pages/admin/tracing-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/tracing-label-tracking.png';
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

describe('tracing label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/platform_tracing/spans_requested') {
                return Promise.resolve({
                    items: [{
                        start_time: '2026-11-20T09:30:00.000Z',
                        service_name: 'flows',
                        operation_name: 'llm_node',
                        event_type: 'flows/session/started',
                        company_name: 'Север',
                        company_id: 'co_1',
                        user_display_name: 'Анна Соколова',
                        user_id: 'u-anna',
                        trace_id: 'trace_abcdef0123456789',
                    }],
                    next_cursor: null,
                    has_more: false,
                });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [tracingSpansList, tracingFacets, tracingTraceLoadOp] });
        seedFrontend();
        await loadTokens();
        await setViewport({ width: 1500, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('колонки трейсинга стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:1320px;">
                    <frontend-tracing-page></frontend-tracing-page>
                </platform-island>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const page = document.querySelector('frontend-tracing-page');
            if (!(page instanceof HTMLElement) || page.shadowRoot === null) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? header.shadowRoot?.textContent ?? '' : '';
            const text = page.shadowRoot.textContent ?? '';
            return title.includes('Tracing (admin)') && text.includes('Time') && text.includes('llm_node');
        }, 'tracing ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const page = document.querySelector('frontend-tracing-page');
        const heading = page instanceof HTMLElement ? page.shadowRoot?.querySelector('th') : null;
        if (!(probe instanceof HTMLElement) || !(heading instanceof HTMLElement) || !(page instanceof HTMLElement) || page.shadowRoot === null) {
            throw new Error('tracing heading required');
        }
        expect(getComputedStyle(heading).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const table = page.shadowRoot.querySelector('table');
        if (!(table instanceof HTMLElement)) throw new Error('tracing table required');
        const stageBox = stage.getBoundingClientRect();
        const tableBox = table.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: stageBox.x,
            y: stageBox.y,
            width: stageBox.width,
            height: Math.ceil(tableBox.bottom - stageBox.top + 16),
        });
    });
});
