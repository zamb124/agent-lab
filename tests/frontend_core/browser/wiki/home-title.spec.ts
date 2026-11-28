/**
 * Стартовый экран wiki: тот же заголовок и тот же отступ, что у острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import { wikiPagesResource, wikiPageCreateOp } from '../../../../apps/wiki/ui/events/resources/pages.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/wiki/ui/pages/wiki-home-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/wiki-home-title.png';
const TITLE = 'Knowledge base';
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

function seedWiki() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, wiki: wikiEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'wiki' },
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

function inset(title: HTMLElement, islandSelector: string): number {
    const island = document.querySelector(islandSelector);
    if (!(island instanceof HTMLElement)) throw new Error(`${islandSelector} required`);
    return Math.round(title.getBoundingClientRect().left - island.getBoundingClientRect().left);
}

describe('wiki home title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.reject(new Error(`unexpected command ${opts.type}`));
        };
        bootstrapTestBus({ factories: [wikiPagesResource, wikiPageCreateOp] });
        seedWiki();
        await loadTokens();
        await setViewport({ width: 1400, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('база знаний стоит тем же заголовком и с тем же отступом, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="island" style="display:block;width:520px;height:280px;">
                    <page-header id="header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="home-island" padding="none" style="display:block;width:520px;height:420px;">
                    <wiki-home-page id="home"></wiki-home-page>
                </platform-island>
            </div>
        `);
        seedWiki();
        await waitUntil(
            () => titleOf('#header').textContent === TITLE && titleOf('#home').textContent === TITLE,
            'titles ready',
            { timeout: 4000 },
        );
        seedWiki();

        const header = metrics(titleOf('#header'));
        const home = metrics(titleOf('#home'));
        expect(home.size).to.equal(header.size);
        expect(home.weight).to.equal(header.weight);
        expect(home.tracking).to.equal(header.tracking);
        expect(inset(titleOf('#home'), '#home-island')).to.equal(inset(titleOf('#header'), '#island'));
        expect(inset(titleOf('#home'), '#home-island')).to.be.greaterThan(0);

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
