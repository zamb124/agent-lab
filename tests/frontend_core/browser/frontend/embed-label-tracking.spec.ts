/**
 * Заголовки таблицы виджетов используют общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { embedConfigsResource } from '../../../../apps/frontend/ui/events/resources/embed.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/pages/embed-configs-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/embed-label-tracking.png';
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

describe('embed label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/embed_configs/list_requested') {
                return Promise.resolve({
                    items: [{
                        embed_id: 'emb_support',
                        company_id: 'co_1',
                        name: 'Чат поддержки',
                        flow_id: 'flow_support',
                        branch_id: 'default',
                        status: 'active',
                        presentation: 'drawer',
                        landing_visible: false,
                        landing_card_image_url: null,
                        landing_sort_order: 0,
                        voice_enabled: false,
                        voice_default_on: false,
                        session_share_enabled: false,
                        usage_count: 12,
                    }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                });
            }
            return Promise.resolve({});
        };
        bootstrapTestBus({ factories: [embedConfigsResource] });
        seedFrontend();
        await loadTokens();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('колонки виджетов стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:1320px;">
                    <frontend-embed-configs-page></frontend-embed-configs-page>
                </platform-island>
            </div>
        `);
        seedFrontend();
        await waitUntil(() => {
            const page = document.querySelector('frontend-embed-configs-page');
            if (!(page instanceof HTMLElement) || page.shadowRoot === null) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? header.shadowRoot?.textContent ?? '' : '';
            const text = page.shadowRoot.textContent ?? '';
            return title.includes('Embed widgets') && text.includes('Name') && text.includes('Чат поддержки');
        }, 'embed ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const page = document.querySelector('frontend-embed-configs-page');
        const heading = page instanceof HTMLElement ? page.shadowRoot?.querySelector('th') : null;
        if (!(probe instanceof HTMLElement) || !(heading instanceof HTMLElement)) {
            throw new Error('embed heading required');
        }
        expect(getComputedStyle(heading).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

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
