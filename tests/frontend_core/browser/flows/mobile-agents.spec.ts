import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import flows from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '../../../../apps/flows/ui/pages/chat-page.js';
import '../../../../apps/flows/ui/pages/flows-home-page.js';
import { FlowsApp } from '../../../../apps/flows/ui/app/flows-app.js';
import { billingQuotesOp } from '@platform/lib/events/resources/billing-quotes.resource.js';
import { workItemCountsOp } from '@platform/lib/events/resources/work-items.resource.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';

class AgentsApp extends FlowsApp {
    protected override launchAgent = 'lara';
}
customElements.define('test-agents-app', AgentsApp);

const originalUrl = location.href;
const originalViewport = { width: innerWidth, height: innerHeight };
const fetchPage = window.fetch;
const request = platformWs.request;
const user = { user_id: 'u', name: 'Tester', company_id: 'cmp', email: 'tester@example.test', can_admin: false };
let catalog: typeof items;
const items = [
    { flow_id: 'lara', name: 'Lara' },
    { flow_id: 'lawyer', name: 'Нейроюрист Linnex', description: 'Проверит договор и объяснит ваши права' },
    { flow_id: 'tutor', name: 'Репетитор', description: 'Поможет разобраться в сложной теме' },
    { flow_id: 'research', name: 'Аналитик', description: 'Соберёт источники и сравнит данные' },
    { flow_id: 'internal', name: 'Hidden', hidden: true },
];

describe('Linnex Agents mobile', function () {
    this.timeout(20_000);
    beforeEach(async () => {
        resetPlatformState();
        catalog = items;
        registerFactory(billingQuotesOp);
        registerFactory(workItemCountsOp);
        for (const factory of FlowsApp.factories) registerFactory(factory);
        await ensureTokensLoaded();
        document.documentElement.style.cssText = '--platform-safe-top:59px;--platform-safe-bottom:34px';
        document.documentElement.lang = 'ru';
        document.documentElement.dataset.theme = 'dark';
        document.body.style.cssText = 'margin:0;background:var(--bg-primary);font-family:var(--font-sans)';
        history.replaceState(null, '', '/flows/');
        platformWs.request = async ({ type }) => {
            if (type === 'worktracker/work_items/mine_summary_requested') return { assigned_open_count: 0, queue_inbox_count: 0 };
            const page = type === 'flows/flows/list_requested' ? catalog : [];
            return { items: page, total: page.length, limit: 100, offset: 0 };
        };
        window.fetch = async (input, init) => {
            const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
            if (path.endsWith('/i18n/ru')) return Response.json({ flows, platform });
            if (path.endsWith('/auth/me')) return Response.json(user);
            if (path.endsWith('/sessions/workspace')) return Response.json({
                projects: [], active_project_id: null, sessions: { items: [], offset: 0, limit: 30, total: 0 },
            });
            if (path.endsWith('/interface')) {
                const lawyer = path.includes('lawyer');
                return Response.json({
                    flow_id: lawyer ? 'lawyer' : 'lara', branch_id: 'default',
                    flow_identity: { title: lawyer ? 'Нейроюрист Linnex' : 'Lara', image_url: null },
                    viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
                    capabilities: { cancel: true, voice: true, files: true }, look: null,
                    document: { start_page_id: 'p', pages: [{ page_id: 'p', title: 'Chat', blocks: [
                        { type: 'conversation', block_id: 'conversation', settings: lawyer ? {
                            greeting: 'Пришлите спорный пункт договора или задайте вопрос по праву РФ. Разберём риски и проверим основания. Перед решением сверяйте ответ с юристом.',
                            suggested_prompts: ['Что проверить в договоре аренды офиса по п. 3 ст. 614 ГК РФ?', 'Как оплачивается сверхурочная работа по ст. 152 ТК РФ?'],
                        } : {} },
                    ] }] },
                });
            }
            return fetchPage(input, init);
        };
    });
    afterEach(async () => {
        fixtureCleanup();
        history.replaceState(null, '', originalUrl);
        window.fetch = fetchPage;
        platformWs.request = request;
        await setViewport(originalViewport);
    });

    it('не предлагает скрытую или недоступную Lara и не открывает её чат', async () => {
        catalog = items.filter(item => item.flow_id !== 'lara');
        await setViewport({ width: 360, height: 800 });
        const app = await fixture<TestEl>(html`<test-agents-app></test-agents-app>`);
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user });
        await waitUntil(() => Boolean(shadow(app).querySelector('flows-catalog-list')));
        const picker = shadow(qs(shadow(app), 'flows-catalog-list'));
        await waitUntil(() => picker.querySelectorAll('.agent-row').length === 3);
        expect(picker.querySelector('.featured')).to.equal(null);
        expect(shadow(app).querySelector('flows-chat-page')).to.equal(null);
        expect(location.pathname).to.equal('/flows/catalog/agents');
    });

    it('сохраняет адрес чата по прямой ссылке при запуске', async () => {
        history.replaceState(null, '', '/flows/lawyer/branch/main');
        await setViewport({ width: 360, height: 800 });
        const app = await fixture<TestEl>(html`<test-agents-app></test-agents-app>`);
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user });
        await waitUntil(() => Boolean(shadow(app).querySelector('flows-chat-page')));
        const chat = qs(shadow(app), 'flows-chat-page');
        expect(chat.flowId).to.equal('lawyer');
        expect(chat.branchId).to.equal('main');
    });

    it('сохраняет безопасные области при смене агента и скрытии вкладок', async () => {
        await setViewport({ width: 402, height: 874 });
        const app = await fixture<TestEl>(html`<test-agents-app style="--app-vh:874px;--platform-safe-top:59px;--platform-safe-bottom:34px"></test-agents-app>`);
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user });
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { flows, platform } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'flows' });

        await app.updateComplete;
        const root = shadow(app);

        const chat = () => shadow(qs(root, 'flows-chat-page'));
        await waitUntil(() => Boolean(root.querySelector('flows-chat-page')?.shadowRoot?.querySelector('.agent-switch')));
        const ui = qs(chat(), 'platform-flow-ui');
        const conversation = () => blockElement(ui, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot;
        await waitUntil(() => Boolean(conversation()?.querySelector('.greeting')));
        expect(ui.getAttribute('locale')).to.equal('ru');
        expect(qs(chat(), 'flow-ui-workspace').getAttribute('locale')).to.equal('ru');
        const name = qs(chat(), '.agent-switch');
        const workspace = shadow(qs(chat(), 'flow-ui-workspace'));
        for (const action of [qs(workspace, 'header .toggle'), qs(workspace, '[data-action="reset-context"]'), qs(workspace, '.tools')]) {
            const rect = action.getBoundingClientRect();
            expect(rect.top).to.be.at.least(59);
            expect(Math.min(rect.width, rect.height)).to.be.at.least(48);
        }
        expect(name.textContent?.trim()).to.equal('Lara');
        expect(name.getBoundingClientRect().top).to.be.at.least(59);
        const switchButton = qs(shadow(name), 'button');
        expect(getComputedStyle(switchButton).borderRadius).to.equal('9999px');
        expect(switchButton.offsetHeight).to.equal(qs(workspace, '.tools').offsetHeight);
        expect(switchButton.offsetHeight).to.be.at.least(48);
        const tools = qs(workspace, '.tools');
        tools.click();
        const utilities = qs(chat(), '.utilities');
        await waitUntil(() => utilities.getBoundingClientRect().height > 0);
        expect(tools.getAttribute('aria-expanded')).to.equal('true');
        const commands = utilities.querySelectorAll('platform-button');
        const price = qs(shadow(qs(utilities, 'platform-price-chip')), 'button');
        expect(price.offsetWidth).to.equal(price.offsetHeight);
        expect(price.offsetHeight).to.equal(switchButton.offsetHeight);
        expect(commands).to.have.length(3);
        for (const command of commands) {
            const face = qs(shadow(command), 'button');
            expect(getComputedStyle(face).borderRadius).to.equal('9999px');
            expect(face.offsetHeight).to.equal(price.offsetHeight);
            const rect = command.getBoundingClientRect();
            const icon = qs(command, 'platform-icon').getBoundingClientRect();
            expect(rect.top).to.be.closeTo(utilities.getBoundingClientRect().top, 1);
            expect(icon.x + icon.width / 2).to.be.closeTo(rect.x + rect.width / 2, 1);
        }
        await executeServerCommand('review-screenshot', { path: '/tmp/flows-mobile-actions.png' });
        qs(utilities, '.profile').dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Escape', composed: true, bubbles: true, cancelable: true,
        }));
        await waitUntil(() => utilities.getBoundingClientRect().height === 0);
        expect(tools.getAttribute('aria-expanded')).to.equal('false');
        expect(tools.matches(':focus-within')).to.equal(true);
        qs(workspace, 'header .toggle').click();
        await waitUntil(() => Boolean(workspace.querySelector('aside.overlay')));
        expect(qs(workspace, 'aside.overlay').getBoundingClientRect().top).to.be.at.least(59);
        qs(workspace, 'aside .toggle').click();
        await waitUntil(() => !workspace.querySelector('aside.overlay'));
        name.click();
        await waitUntil(() => Boolean(root.querySelector('flows-catalog-list')));
        const picker = shadow(qs(root, 'flows-catalog-list'));
        await waitUntil(() => picker.querySelectorAll('.agent-row').length === 4);
        expect(qs(root, 'platform-bottom-nav').getBoundingClientRect().bottom).to.be.at.most(840);
        expect(picker.textContent).not.to.contain('Hidden');
        expect(picker.textContent).not.to.contain('lawyer');
        const search = qs(picker, 'platform-modal-search-field');
        search.dispatchEvent(new CustomEvent('change', { detail: { value: 'юрист' } }));
        await waitUntil(() => picker.querySelectorAll('.agent-row').length === 1);
        qs(picker, '.agent-row').click();
        await waitUntil(() => Boolean(root.querySelector('flows-chat-page')?.shadowRoot?.querySelector('.agent-switch')));
        const lawyer = qs(chat(), 'platform-flow-ui');
        await waitUntil(() => Boolean(blockElement(lawyer, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot?.querySelector('.greeting')));
        await setViewport({ width: 874, height: 402 });
        app.style.setProperty('--app-vh', '402px');
        app.style.setProperty('--platform-safe-top', '0px');
        app.style.setProperty('--platform-safe-left', '59px');
        app.style.setProperty('--platform-safe-right', '59px');
        await waitUntil(() => Boolean(chat().querySelector('.chat-topbar')));
        const bar = qs(chat(), '.chat-topbar').getBoundingClientRect();
        const inset = matchMedia('(pointer: coarse)').matches ? 59 : 0;
        expect(bar.left).to.be.at.least(inset);
        expect(bar.right).to.be.at.most(innerWidth - inset);
        expect(qs(chat(), 'platform-flow-ui')).to.equal(lawyer);
        expect(lawyer.getBoundingClientRect().bottom).to.be.at.most(402);
        app.style.setProperty('--platform-safe-left', '0px');
        app.style.setProperty('--platform-safe-right', '0px');

        await setViewport({ width: 360, height: 800 });
        await waitUntil(() => Boolean(chat().querySelector('.agent-switch')));
        app.style.setProperty('--app-vh', '800px');
        app.style.setProperty('--platform-safe-top', '24px');
        app.style.setProperty('--platform-safe-bottom', '20px');
        document.documentElement.dataset.theme = 'light';
        expect(qs(chat(), '.agent-switch').getBoundingClientRect().top).to.be.at.least(24);
        expect(lawyer.getBoundingClientRect().bottom).to.be.at.most(780);
        expect(qs(chat(), '.agent-switch').textContent).to.contain('Нейроюрист');
        const longName = qs(shadow(qs(chat(), '.agent-switch')), 'button');
        const toolsButton = qs(shadow(qs(chat(), 'flow-ui-workspace')), '.tools');
        expect(longName.offsetHeight).to.equal(toolsButton.offsetHeight);
        await setViewport({ width: 320, height: 568 });
        app.style.setProperty('--app-vh', '568px');
        const surface = blockElement(lawyer, 'conversation')?.querySelector('flow-ui-conversation')?.shadowRoot;
        if (!surface) throw new Error('Missing chat');
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(qs(surface, '.task-feed').scrollTop).to.equal(0);
        expect(qs(surface, '.greeting-mark').getBoundingClientRect().top).to.be.at.least(qs(chat(), '.agent-switch').getBoundingClientRect().bottom);
        expect(app.scrollWidth).to.equal(320);
        app.style.setProperty('--app-vh', '450px');
        app.style.setProperty('--platform-safe-top', '24px');
        expect(qs(root, '.main').getBoundingClientRect().top).to.equal(24);
        expect(qs(root, '.main').getBoundingClientRect().bottom).to.equal(450);
        expect(qs(surface, '.composer').getBoundingClientRect().bottom).to.be.at.most(450);
        app.style.setProperty('--platform-safe-top', '0px');
        expect(qs(root, '.main').getBoundingClientRect().top).to.equal(0);
        await setViewport({ width: 402, height: 874 });
        app.style.setProperty('--app-vh', '874px');
        app.style.setProperty('--platform-safe-top', '59px');
        app.style.setProperty('--platform-safe-bottom', '34px');
        document.documentElement.dataset.theme = 'dark';
        bus.dispatch(CoreEvents.ROUTER_NAVIGATE_REQUESTED, { routeKey: 'list' });
        await waitUntil(() => Boolean(root.querySelector('flows-home-page')));
        const home = shadow(qs(root, 'flows-home-page'));
        await waitUntil(() => Boolean(home.querySelector('.flow-card')));
        expect(home.querySelectorAll('.flow-card')).to.have.length(4);
        expect(home.querySelector('.card-meta')).to.equal(null);
        expect(qs(home, 'page-header').getBoundingClientRect().top).to.equal(59);
    });
});
