/**
 * Заголовки выбора компании и приглашения того же кегля, что page-header.
 */

import { titleMetrics, titleOf } from '../helpers/page-title.js';
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import authEn from '../../../../core/i18n/translations/en/auth.json' with { type: 'json' };
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { previewInviteOp, offerInviteOp, acceptInviteOp } from '../../../../apps/frontend/ui/events/resources/invites.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/frontend/ui/pages/select-company-page.js';
import '../../../../apps/frontend/ui/pages/join-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/gate-page-titles.png';
const TITLE = 'Choose a company';

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn, auth: authEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

describe('gate page titles', function () {
    this.timeout(20_000);
    let restoreFetch: (() => void) | undefined;
    let restoreProviders: (() => void) | undefined;

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [previewInviteOp, offerInviteOp, acceptInviteOp] });
        seedFrontend();
        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, {}, { source: 'system' });
        await ensureTokensLoaded();
        await setViewport({ width: 2000, height: 900 });
        restoreProviders = mockApiFetch(() => new Promise(() => {}), '/api/auth/providers');
        restoreFetch = mockApiFetch(async () => Response.json({ items: [] }), '/api/companies/me');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch?.();
        restoreProviders?.();
        fixtureCleanup();
    });

    it('приглашение показывает только полученные способы входа и сохраняет обратный путь', async () => {
        const bus = getPlatformBus();
        const page = await fixture<TestEl>(html`<join-page></join-page>`);
        const root = page.shadowRoot;
        if (!root) throw new Error('Join page shadow root required');
        const labels = () => Array.from(root.querySelectorAll('.providers button'),
            (node) => node.textContent?.trim());
        seedFrontend();
        bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: 'yandex' }, { name: 'vk' }, { name: 'sber' }] });
        await waitUntil(() => labels().length === 3);
        expect(labels()).to.deep.equal(['Continue with Yandex', 'Continue with VK ID', 'Sign in with Sber ID']);
        bus.dispatch(CoreAuthEvents.PROVIDERS_LOAD_REQUESTED, null);
        await waitUntil(() => labels().length === 0);
        bus.dispatch(CoreAuthEvents.PROVIDERS_LOADED, { items: [{ name: 'vk' }] });
        await waitUntil(() => labels().length === 1);
        const starts: unknown[] = [];
        bus.subscribeType(CoreAuthEvents.OAUTH_START_REQUESTED, (event) => starts.push(event.payload));
        page.shadowRoot?.querySelector<HTMLButtonElement>('.providers button')?.click();
        expect(starts).to.deep.equal([{ provider: 'vk', return_path: location.pathname + location.search }]);
    });

    it('выбор компании и приглашение стоят тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;flex:0 0 860px;height:220px;">
                    <page-header id="island" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <select-company-page id="companies" style="min-height:0;height:auto;width:440px;padding:var(--island-page-inset);background:transparent;"></select-company-page>
                <join-page id="join" style="min-height:0;height:auto;width:460px;padding:0;align-items:stretch;"></join-page>
            </div>
        `);
        seedFrontend();
        await waitUntil(
            () => titleOf('#island').textContent === TITLE
                && titleOf('#companies').textContent === TITLE
                && titleOf('#join').textContent === 'Sign in to accept the invitation',
            'titles ready',
            { timeout: 4000 },
        );
        seedFrontend();

        const island = titleMetrics(titleOf('#island'));
        const companies = titleMetrics(titleOf('#companies'));
        const join = titleMetrics(titleOf('#join'));
        expect(companies.size).to.equal(island.size);
        expect(join.size).to.equal(island.size);
        expect(companies.weight).to.equal(island.weight);
        expect(join.weight).to.equal(island.weight);
        expect(companies.tracking).to.equal(island.tracking);
        expect(join.tracking).to.equal(island.tracking);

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
