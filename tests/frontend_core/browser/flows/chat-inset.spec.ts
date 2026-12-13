/**
 * Верхняя полоса чата flow начинается с того же края, что и заголовок острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import { flowsResource } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/flows/ui/pages/chat-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/flow-chat-inset.png';
const TITLE = 'Lara';
function seedRouter() {
    const bus = getPlatformBus();
    bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, {
        routes: [
            { key: 'list', path: '', titleKey: 'routes.list' },
            { key: 'flow_chat', path: ':flowId', parent: 'list', titleKey: 'routes.flow_chat' },
        ],
    });
    bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
        routeKey: 'flow_chat',
        params: { flowId: 'lara' },
        pathname: '/lara',
        search: '',
    });
    bus.dispatch('flows/flows/list_loaded', {
        items: [{ flow_id: 'lara', name: TITLE }],
    });
}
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

function seedFlows() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function headerTitle(): HTMLElement | null {
    const header = document.querySelector('#ref-header');
    if (!(header instanceof HTMLElement) || header.shadowRoot === null) return null;
    const title = header.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function topbar(): HTMLElement | null {
    const page = document.querySelector('flows-chat-page');
    if (!(page instanceof HTMLElement) || page.shadowRoot === null) return null;
    const bar = page.shadowRoot.querySelector('.chat-topbar');
    return bar instanceof HTMLElement ? bar : null;
}

describe('flow chat inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        platformWs.request = () => Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        bootstrapTestBus({ factories: [flowsResource] });
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
            user: { user_id: 'u-chat', name: 'Chat', company_id: 'cmp-chat' },
        });
        seedFlows();
        seedRouter();
        await loadTokens();
        await setViewport({ width: 1600, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('полоса чата начинается с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:520px;height:180px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="chat-island" padding="none" style="display:block;width:920px;height:200px;">
                    <flows-chat-page flow-id="lara" style="display:block;height:100%;"></flows-chat-page>
                </platform-island>
            </div>
        `);
        seedFlows();
        seedRouter();
        await waitUntil(() => {
            const bar = topbar();
            const crumbs = bar?.querySelector('platform-breadcrumbs');
            return headerTitle()?.textContent === TITLE
                && crumbs instanceof HTMLElement
                && crumbs.getAttribute('current-label') === TITLE
                && bar?.querySelectorAll('platform-button').length === 2
                && bar.closest('flow-ui-workspace')?.shadowRoot?.querySelector('aside platform-button[data-action="reset-context"]') instanceof HTMLElement;
        }, 'chat bar ready', { timeout: 4000 });
        const title = headerTitle();
        const bar = topbar();
        const ref = document.querySelector('#ref');
        const chat = document.querySelector('#chat-island');
        if (title === null || bar === null || !(ref instanceof HTMLElement) || !(chat instanceof HTMLElement)) {
            throw new Error('inset nodes required');
        }
        const refContent = ref.shadowRoot?.querySelector('.island-content');
        if (!(refContent instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(bar).paddingLeft).to.equal(getComputedStyle(refContent).paddingLeft);
        const titleInset = Math.round(title.getBoundingClientRect().left - ref.getBoundingClientRect().left);
        const pane = bar.closest('flow-ui-workspace')?.shadowRoot?.querySelector('section');
        if (!(pane instanceof HTMLElement)) throw new Error('conversation pane required');
        const barInset = Math.round(bar.getBoundingClientRect().left + parseFloat(getComputedStyle(bar).paddingLeft) - pane.getBoundingClientRect().left);
        expect(barInset).to.equal(titleInset);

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
