/**
 * Подсказки CRM не добавляют второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import {
    suggestsListOp,
    suggestResolveOp,
    suggestDismissOp,
} from '../../../../apps/crm/ui/events/resources/suggests.resource.js';
import { entitiesResource } from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/crm/ui/pages/suggests-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/crm-suggests-inset.png';
const TITLE = 'AI suggestions';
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

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
        { source: 'system' },
    );
}

function headerTitle(hostSelector: string): HTMLElement | null {
    const host = document.querySelector(hostSelector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) return null;
    const header = hostSelector === '#ref-header'
        ? host
        : host.shadowRoot.querySelector('page-header');
    if (!(header instanceof HTMLElement) || header.shadowRoot === null) return null;
    const title = header.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function inset(title: HTMLElement, islandSelector: string): number {
    const island = document.querySelector(islandSelector);
    if (!(island instanceof HTMLElement)) throw new Error(`${islandSelector} required`);
    return Math.round(title.getBoundingClientRect().left - island.getBoundingClientRect().left);
}

describe('crm suggests inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        bootstrapTestBus({
            factories: [suggestsListOp, suggestResolveOp, suggestDismissOp, entitiesResource],
        });
        seedCrm();
        await loadTokens();
        await setViewport({ width: 1500, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('подсказки начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:420px;height:220px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="suggests-island" style="display:block;width:720px;height:460px;">
                    <crm-suggests-page style="display:block;height:100%;"></crm-suggests-page>
                </platform-island>
            </div>
        `);
        seedCrm();
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('crm-suggests-page')?.textContent === TITLE
                && (document.querySelector('crm-suggests-page')?.shadowRoot?.textContent?.includes('Select a specific namespace') ?? false),
            'suggests ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const suggests = headerTitle('crm-suggests-page');
        if (reference === null || suggests === null) throw new Error('titles required');
        expect(inset(suggests, '#suggests-island')).to.equal(inset(reference, '#ref'));
        expect(inset(suggests, '#suggests-island')).to.be.greaterThan(0);

        const page = document.querySelector('crm-suggests-page');
        if (!(page instanceof HTMLElement) || page.shadowRoot === null) throw new Error('page required');
        const content = page.shadowRoot.querySelector('.content');
        const crumbs = page.shadowRoot.querySelector('.breadcrumbs-wrap');
        if (!(content instanceof HTMLElement) || !(crumbs instanceof HTMLElement)) throw new Error('layout required');
        expect(getComputedStyle(content).paddingLeft).to.equal('0px');
        expect(getComputedStyle(crumbs).paddingLeft).to.equal('0px');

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
