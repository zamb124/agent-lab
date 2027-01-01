import { setViewport } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories } from '@platform/lib/events/factories/register.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs, WsConnectionError } from '@platform/lib/events/effects/ws.effect.js';
import { flowsResource, flowStoreBundlesOp } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import { sessionsResource } from '../../../../apps/flows/ui/events/resources/sessions.resource.js';
import { resourcesBundleResource } from '../../../../apps/flows/ui/events/resources/resources-bundle.resource.js';
import { mcpServersResource } from '../../../../apps/flows/ui/events/resources/mcp.resource.js';
import { toolsResource, toolsAllOp } from '../../../../apps/flows/ui/events/resources/tools.resource.js';
import { integrationsListOp } from '../../../../apps/flows/ui/events/resources/integrations.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { workItemCountsOp } from '@platform/lib/events/resources/work-items.resource.js';
import { agentSkillsResource } from '../../../../apps/flows/ui/events/resources/agent-skills.resource.js';
import '../../../../apps/flows/ui/pages/flows-home-page.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    flowsResource,
    flowStoreBundlesOp,
    sessionsResource,
    resourcesBundleResource,
    mcpServersResource,
    toolsResource,
    toolsAllOp,
    integrationsListOp,
    secretsVariablesResource,
    workItemCountsOp,
    agentSkillsResource,
];

function bootstrapHomeBus() {
    for (const factory of FACTORIES) {
        registerFactory(factory);
    }
    const collected = collectFactories(FACTORIES);
    return bootstrapTestBus({ slices: collected.slices, effects: collected.effects });
}

const EMPTY_PAGE = { items: [], total: 0, limit: 200, offset: 0 };

const HOME_WS_LISTS = new Set([
    'flows/flows/list_requested',
    'flows/sessions/list_requested',
    'flows/resources/list_requested',
    'flows/mcp_servers/list_requested',
    'flows/agent_skills/list_requested',
    'flows/tools/list_requested',
    'flows/flows/store_bundles_requested',
    'flows/integrations/credentials_list_requested',
    'secrets/variables/list_requested',
]);

describe('flows-home-page HITL / operator link to worktracker', () => {
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        resetPlatformState();
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (!opts || typeof opts.type !== 'string') {
                throw new Error('home ws stub: opts.type required');
            }
            if (opts.type === 'worktracker/work_items/mine_summary_requested') {
                return { assigned_open_count: 3, queue_inbox_count: 4 };
            }
            if (HOME_WS_LISTS.has(opts.type)) {
                return EMPTY_PAGE;
            }
            throw new Error(`unexpected ws: ${opts.type}`);
        };
    });

    afterEach(() => {
        platformWs.request = originalWsRequest;
        fixtureCleanup();
    });

    it('восстанавливает каталог, диалоги и счётчики на том же экране без ручного повтора', async () => {
        bootstrapHomeBus();
        const bus = getPlatformBus();
        const reply = platformWs.request;
        const recovered: string[] = [];
        let online = false;
        platformWs.request = async opts => {
            if (!online) throw new WsConnectionError('offline', 'ws_timeout');
            recovered.push(opts.type);
            if (opts.type === flowsResource.events.LIST_REQUESTED) {
                return { items: [{ flow_id: 'orders', name: 'Orders' }], total: 1 };
            }
            return reply(opts);
        };
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        const root = shadow(el);
        bus.dispatch(flowsResource.events.LIST_REQUESTED, null);
        await waitUntil(() => Boolean(el._sessions.error) && Boolean(root.querySelector('[data-action="retry"]')));
        online = true;
        bus.dispatch(CoreEvents.WS_CONNECTED, null, { source: 'ws' });
        await waitUntil(() => qsa(root, '.flow-card').length === 1 && el._workItemCounts.state.total_open_count === 7);
        expect(qsa(root, '[data-action="retry"]')).to.have.length(0);
        expect(el._sessions.error).to.equal(null);
        expect(qs(root, '.readiness-row-link .metric-value').textContent.trim()).to.equal('7');
        expect(recovered.sort()).to.deep.equal([...HOME_WS_LISTS, 'worktracker/work_items/mine_summary_requested'].sort());
    });

    it('loads the second page before reporting a completed catalog', async () => {
        bootstrapHomeBus();
        const offsets: number[] = [];
        const otherRequest = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flows/list_requested') return otherRequest(opts);
            if (!isPlainRecord(opts.payload)) throw new Error('page query required');
            const { offset, limit } = opts.payload;
            if (typeof offset !== 'number' || typeof limit !== 'number') throw new Error('page bounds required');
            offsets.push(offset);
            const items = Array.from({ length: Math.min(limit, 201 - offset) }, (_, index) => ({
                flow_id: `item_${offset + index}`, name: 'Agent', hidden: offset === 0,
            }));
            return { items, limit, offset, total: 201 };
        };
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        getPlatformBus().dispatch('flows/flows/list_requested', null);
        await waitUntil(() => el._flows.listTotal === 201, 'complete catalog');
        expect(offsets).to.deep.equal([0, 200]);
        expect(el._flows.items).to.have.length(201);
        expect(qsa(shadow(el), '.flow-card')).to.have.length(1);
    });

    it('puts usable chat and edit actions before statistics and keeps hidden agents out', async () => {
        bootstrapHomeBus();
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        const bus = getPlatformBus();
        const items = [
            { flow_id: 'garden', name: 'Помощник Зелёного сада', description: 'Отвечает на вопросы о растениях и уходе за ними.' },
            { flow_id: 'sales', name: 'Продажи', description: 'Собирает заявки с сайта и передаёт их менеджеру.' },
            { flow_id: 'support', name: 'Поддержка клиентов', description: null },
            { flow_id: 'internal', name: 'Internal', hidden: true },
        ];
        bus.dispatch('flows/flows/list_loaded', { items, total: items.length });
        await elementUpdated(el);
        const root = shadow(el);
        expect(qsa(root, '.flow-card')).to.have.length(3);
        expect(qsa(root, '[data-action="open-chat"]')).to.have.length(3);
        expect(qsa(root, '[data-action="edit-flow"]')).to.have.length(3);
        expect(qs(root, '.home-scroll > :first-child .flow-grid')).to.exist;
        const guides = qsa(root, 'a.catalog-card');
        expect(guides).to.have.length(4);
        expect(guides.map(link => link.getAttribute('href')?.split('/').at(-2))).to.deep.equal([
            'create-first-agent', 'connect-oauth-integrations', 'find-past-sessions', 'publish-and-operate',
        ]);
        expect(guides.every(link => link.getAttribute('target') === '_blank')).to.equal(true);
    });

    it('removes previously loaded cards and metrics when catalog access is revoked', async () => {
        bootstrapHomeBus();
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        const bus = getPlatformBus();
        const root = shadow(el);
        bus.dispatch('flows/flows/list_loaded', { items: [{ flow_id: 'orders', name: 'Orders' }], total: 1 });
        await elementUpdated(el);
        expect(qsa(root, '.flow-card')).to.have.length(1);
        expect(qs(root, '.catalog-cover').textContent?.trim()).to.equal('OR');
        bus.dispatch('flows/flows/list_failed', { message: 'No access', error_code: 'forbidden' });
        await elementUpdated(el);
        expect(qsa(root, '.flow-card,.metric-grid,[data-action=create-flow]')).to.have.length(0);
        expect(qsa(root, 'platform-empty-state[icon="lock"] [data-action="retry"]')).to.have.length(1);
    });

    it('does not report zero agents while loading or when the request fails', async () => {
        bootstrapHomeBus();
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        const bus = getPlatformBus();
        const root = shadow(el);
        expect(qsa(root, '.metric-grid')).to.have.length(0);
        bus.dispatch('flows/flows/list_failed', { message: 'offline' });
        await elementUpdated(el);
        expect(qsa(root, '.metric-grid')).to.have.length(0);
        qs(shadow(qs(root, '[data-action="retry"]')), 'button').click();
        await waitUntil(() => qsa(root, 'platform-empty-state[icon="workflow"]').length === 1, 'empty catalog');
        expect(qsa(root, '[data-action="retry"]')).to.have.length(0);
        expect(qsa(root, 'page-header [data-action=create-flow]')).to.have.length(1);
    });

    it('на 320 px действия каталога помещаются в одну строку и сохраняют доступные названия', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await ensureTokensLoaded();
            await setViewport({ width: 320, height: 680 });
            bootstrapHomeBus();
            const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
            getPlatformBus().dispatch('flows/flows/list_loaded', EMPTY_PAGE);
            await elementUpdated(el);
            const header = qs(shadow(el), 'page-header');
            const create = qs(header, '[data-action=create-flow]');
            expect(create.getAttribute('icon')).to.equal('plus');
            expect(create.hasAttribute('icon-only')).to.equal(true);
            expect(create.getAttribute('aria-label')).to.be.a('string').and.not.empty;
            expect(qsa(header, 'platform-button[data-action]')).to.have.length(3);
            await waitUntil(() => create.clientWidth > 0 && create.slot === 'actions');
            const first = create.getBoundingClientRect();
            expect(first.width).to.be.closeTo(first.height, 1);
            expect(first.width).to.be.at.most(48);
            const title = qs(shadow(header), 'h1').getBoundingClientRect();
            expect(first.top + first.height / 2).to.be.closeTo(title.top + title.height / 2, 2);
            for (const button of qsa(header, 'platform-button')) {
                expect(button.getAttribute('aria-label')).to.be.a('string').and.not.empty;
                if (button.slot === 'overflow') continue;
                const bounds = button.getBoundingClientRect();
                expect(bounds.height).to.be.closeTo(first.height, 1);
                expect(bounds.right).to.be.at.most(320);
            }
            const opened: string[] = [];
            el.openModal = (kind: string) => opened.push(kind);
            qs(shadow(create), 'button').click();
            expect(opened).to.deep.equal(['flows.flow_create']);
        } finally {
            await setViewport(viewport);
        }
    });

    it('quick action "operator" ведёт в worktracker inbox', async () => {
        bootstrapHomeBus();
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        await elementUpdated(el);

        expect(el._worktrackerInboxHref()).to.include('/worktracker');

        let openedHref = null;
        el._openOperatorInbox = () => {
            openedHref = el._worktrackerInboxHref();
        };

        getPlatformBus().dispatch('flows/flows/list_loaded', EMPTY_PAGE);
        await elementUpdated(el);
        qs(shadow(qs(shadow(el), '[data-action="operator"]')), 'button').click();
        expect(openedHref).to.include('/worktracker');
    });

    it('activity row показывает суммарный счётчик открытых задач из summary', async () => {
        bootstrapHomeBus();
        const el = await fixture<TestEl>(html`<flows-home-page></flows-home-page>`);
        await waitUntil(
            () => el._workItemCounts.state.total_open_count === 7,
            'work_item_counts summary should resolve to total 7',
        );
        await elementUpdated(el);

        const rows = qsa(shadow(el), '.readiness-row-link');
        expect(rows.length).to.equal(1);
        expect(qs(rows[0]!, '.metric-value').textContent.trim()).to.equal('7');
    });
});
