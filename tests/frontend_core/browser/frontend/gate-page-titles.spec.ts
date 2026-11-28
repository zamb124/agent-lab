/**
 * Заголовки выбора компании и приглашения того же кегля, что page-header.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { previewInviteOp, acceptInviteOp } from '../../../../apps/frontend/ui/events/resources/invites.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/frontend/ui/pages/select-company-page.js';
import '../../../../apps/frontend/ui/pages/join-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/gate-page-titles.png';
const TITLE = 'Choose a company';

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

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

describe('gate page titles', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [previewInviteOp, acceptInviteOp] });
        seedFrontend();
        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, {}, { source: 'system' });
        await loadTokens();
        await setViewport({ width: 1600, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выбор компании и приглашение стоят тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;width:420px;height:220px;">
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

        const island = metrics(titleOf('#island'));
        const companies = metrics(titleOf('#companies'));
        const join = metrics(titleOf('#join'));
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
