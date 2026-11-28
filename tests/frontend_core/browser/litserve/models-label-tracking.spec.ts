/**
 * Подписи карточки модели и отступ острова реестра — общие токены.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import litserveEn from '../../../../core/i18n/translations/en/litserve.json' with { type: 'json' };
import {
    linnexModelsResource,
    linnexModelRetryOp,
} from '../../../../apps/provider_litserve/ui/events/resources/models.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/provider_litserve/ui/pages/litserve-models-page.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { type TestEl } from '../helpers/dom.js';

const UPDATED_AT = '2026-11-20T09:30:00.000Z';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/litserve-models-label-tracking.png';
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

function seedLitserve() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, litserve: litserveEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'litserve' },
        { source: 'system' },
    );
}

describe('litserve models label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('litserve');
        window.fetch = (input: RequestInfo | URL) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/litserve/api/models')) {
                return Promise.resolve(new Response(JSON.stringify({
                    items: [{
                        model_id: 'mdl_qwen',
                        kind: 'embedding',
                        hf_model_id: 'Qwen/Qwen3-Embedding-0.6B',
                        api_model_id: 'qwen/qwen3-embedding-0.6b',
                        status: 'ready',
                        error: null,
                        created_at: '2026-11-01T09:30:00.000Z',
                        updated_at: UPDATED_AT,
                    }],
                    total: 1,
                    limit: 200,
                    offset: 0,
                }), { status: 200, headers: { 'content-type': 'application/json' } }));
            }
            return Promise.reject(new Error(`unexpected fetch ${url}`));
        };
        bootstrapTestBus({ factories: [linnexModelsResource, linnexModelRetryOp] });
        seedLitserve();
        await loadTokens();
        await setViewport({ width: 1280, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('подписи модели и отступ острова стоят на общих токенах', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="inset" style="display:none;padding:var(--island-page-inset);"></span>
                <platform-island padding="none" style="display:block;width:1080px;">
                    <linnex-models-page></linnex-models-page>
                </platform-island>
            </div>
        `);
        seedLitserve();
        await waitUntil(() => {
            const page = document.querySelector('linnex-models-page');
            if (!(page instanceof HTMLElement) || page.shadowRoot === null) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? header.shadowRoot?.textContent ?? '' : '';
            const text = page.shadowRoot.textContent ?? '';
            const updated = formatPlatformDateTime(UPDATED_AT, 'en');
            return title.includes('Model registry') && text.includes('Kind') && text.includes('qwen/qwen3-embedding-0.6b') && text.includes(updated);
        }, 'models ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const inset = document.querySelector('#inset');
        const page = document.querySelector('linnex-models-page');
        const label = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.meta-label') : null;
        const body = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.page-body') : null;
        if (!(track instanceof HTMLElement) || !(inset instanceof HTMLElement) || !(label instanceof HTMLElement) || !(body instanceof HTMLElement)) {
            throw new Error('models label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(body).paddingTop).to.equal(getComputedStyle(inset).paddingTop);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('models island required');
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
