/**
 * Полноэкранный graph workspace банка памяти — центральный дом графа NetWorkle.
 *
 * Глазами обычного пользователя: пользователь открывает пространство памяти
 * и переходит в полный экран графа — тот самый, где работают с клиентами
 * и сделками. Память лежит здесь так же: факты, наблюдения и ментальные
 * модели — узлами с типовыми цветами и иконками, связи — с человеческими
 * подписями, вокруг — полный хром платформы: тулбар, поиск, таймлайн,
 * переключатель mind map/3D. Никакого отдельного «экрана графа памяти»
 * не существует — один workspace для всех пространств.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmRu from '../../../../core/i18n/translations/ru/crm.json' with { type: 'json' };
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import { relationshipTypesResource } from '../../../../apps/crm/ui/events/resources/relationship-types.resource.js';
import { entitiesLookupOp, entitySearchOp } from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import {
    personEntitySelfOp,
    overviewGraphOp,
    influenceGraphOp,
    relatedEntitiesOp,
    entityRelationshipsOp,
    shortestPathOp,
    timelineBoundsOp,
} from '../../../../apps/crm/ui/events/resources/graph.resource.js';
import { graphUiSlice } from '../../../../apps/crm/ui/events/resources/graph-ui.resource.js';
import { graphViewSlice } from '../../../../apps/crm/ui/events/resources/graph-view.resource.js';
import '../../../../apps/crm/ui/components/crm-graph-workspace.js';
import '@platform/lib/components/layout/platform-island.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/crm-graph-workspace-agent-memory.png';
const realRequest = platformWs.request;

const FACTORIES = [
    graphUiSlice,
    graphViewSlice,
    entityTypesResource,
    relationshipTypesResource,
    timelineBoundsOp,
    entitiesLookupOp,
    personEntitySelfOp,
    overviewGraphOp,
    influenceGraphOp,
    relatedEntitiesOp,
    entityRelationshipsOp,
    shortestPathOp,
    entitySearchOp,
];

const MEMORY_ENTITIES = [
    { entity_id: 'person-1', name: 'Ivan Petrov', entity_type: 'person', namespace: 'agent-brain', status: 'active' },
    { entity_id: 'fact-1', name: 'Ivan prefers concise Friday reports', entity_type: 'fact', namespace: 'agent-brain', status: 'active' },
    { entity_id: 'obs-1', name: 'Ivan asked to keep the report to one page', entity_type: 'observation', namespace: 'agent-brain', status: 'active' },
    { entity_id: 'obs-2', name: 'Quarterly target moved to 420 units', entity_type: 'observation', namespace: 'agent-brain', status: 'active' },
    { entity_id: 'mm-1', name: 'How Ivan verifies numbers', entity_type: 'mental_model', namespace: 'agent-brain', status: 'active' },
];

const OVERVIEW_GRAPH = {
    nodes: [
        { entity_id: 'person-1', name: 'Ivan Petrov', entity_type: 'person', level: 0 },
        { entity_id: 'fact-1', name: 'Ivan prefers concise Friday reports', entity_type: 'fact', level: 1 },
        { entity_id: 'obs-1', name: 'Ivan asked to keep the report to one page', entity_type: 'observation', level: 1 },
        { entity_id: 'obs-2', name: 'Quarterly target moved to 420 units', entity_type: 'observation', level: 1 },
        { entity_id: 'mm-1', name: 'How Ivan verifies numbers', entity_type: 'mental_model', level: 2 },
    ],
    edges: [
        { source_entity_id: 'fact-1', target_entity_id: 'person-1', relationship_type: 'derived_from', weight: 1 },
        { source_entity_id: 'obs-1', target_entity_id: 'fact-1', relationship_type: 'supports', weight: 1 },
        { source_entity_id: 'obs-2', target_entity_id: 'fact-1', relationship_type: 'supports', weight: 1 },
        { source_entity_id: 'mm-1', target_entity_id: 'obs-2', relationship_type: 'supports', weight: 1 },
    ],
};

const ENTITY_TYPES = [
    { namespace: 'agent-brain', type_id: 'fact', name: 'Fact', list_entity_type: 'fact', icon: 'pin', color: '#4ade80', required_fields: {}, optional_fields: {} },
    { namespace: 'agent-brain', type_id: 'observation', name: 'Observation', list_entity_type: 'observation', icon: 'sparkle', color: '#fbbf24', required_fields: {}, optional_fields: {} },
    { namespace: 'agent-brain', type_id: 'mental_model', name: 'Mental model', list_entity_type: 'mental_model', icon: 'book-open', color: '#2563eb', required_fields: {}, optional_fields: {} },
    { namespace: 'agent-brain', type_id: 'person', name: 'Person', list_entity_type: 'person', icon: 'user', color: '#f472b6', required_fields: {}, optional_fields: {} },
    { namespace: 'agent-brain', type_id: 'note', name: 'Note', list_entity_type: 'note', icon: 'file-text', color: '#9ca3af', required_fields: {}, optional_fields: {} },
];

const REL_TYPES = [
    { namespace: 'agent-brain', type_id: 'supports', name: 'Supports' },
    { namespace: 'agent-brain', type_id: 'supersedes', name: 'Supersedes' },
    { namespace: 'agent-brain', type_id: 'derived_from', name: 'Derived from' },
];

function seedCrm(): void {
    const bus = getPlatformBus();
    const prevEn = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...prevEn, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
        { source: 'system' },
    );
}

async function waitForPhoneGraph(root: ShadowRoot): Promise<void> {
    await waitUntil(() => {
        const canvas = root.querySelector('crm-mindmap-canvas')?.shadowRoot;
        const target = canvas?.querySelector('.node-hit');
        return !!root.querySelector('.mobile-controls') && !!target && target.getBoundingClientRect().height >= 48;
    }, 'mobile graph controls and full-size node target', { timeout: 4000 });
}

describe('crm graph workspace — agent memory space', function () {
    this.timeout(25_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type === 'crm/entities/person_self_requested') {
                return Promise.resolve({ entity_id: 'person-1', name: 'Ivan Petrov' });
            }
            if (opts.type === 'crm/entities/timeline_bounds_requested') {
                return Promise.resolve({ min: null, max: null });
            }
            if (opts.type === 'crm/entities/query_requested') {
                return Promise.resolve({ items: MEMORY_ENTITIES, total: MEMORY_ENTITIES.length, limit: 120, offset: 0 });
            }
            if (opts.type === 'crm/entities/overview_graph_requested') {
                return Promise.resolve(OVERVIEW_GRAPH);
            }
            if (opts.type === 'crm/entities/influence_graph_requested') {
                return Promise.resolve({ root_entity_id: 'person-1', ...OVERVIEW_GRAPH });
            }
            if (opts.type === 'crm/entity_types/list_requested') {
                return Promise.resolve({ items: ENTITY_TYPES, total: ENTITY_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type === 'crm/relationship_types/list_requested') {
                return Promise.resolve({ items: REL_TYPES, total: REL_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedCrm();
        seedCompanyNamespaceSelection('company-test', 'agent-brain');
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 950 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('телефон оставляет полотно свободным, раскрывает одну панель и сохраняет десктопный вид', async () => {
        await setViewport({ width: 390, height: 660 });
        const stage = await fixture<TestEl>(html`<crm-graph-workspace style="height:570px"></crm-graph-workspace>`);
        seedCrm();
        const root = shadow(stage);
        await waitForPhoneGraph(root);
        const canvas = qs(root, 'crm-mindmap-canvas');
        const deck = qs(root, '#graph-panels');
        expect(deck.getBoundingClientRect().height).to.equal(0);
        expect(canvas.clientHeight).to.be.greaterThan(390);
        const fit = qs(root, '.mobile-controls button[aria-pressed]');
        fit.click();
        await waitUntil(() => fit.getAttribute('aria-pressed') === 'true');
        fit.click();
        await waitUntil(() => fit.getAttribute('aria-pressed') === 'false');
        await executeServerCommand('review-screenshot', { path: '/tmp/crm-mobile-graph.png' });
        for (const [panel, selector] of [
            ['tools', 'crm-graph-toolbar'], ['timeline', 'crm-graph-timeline'],
            ['info', 'crm-graph-legend'], ['search', 'crm-graph-search-pill'],
        ] as const) {
            const trigger = qs(root, `[data-panel="${panel}"]`);
            trigger.click();
            await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
            expect(root.querySelectorAll('[aria-expanded=true]')).to.have.length(1);
            expect(qs(deck, selector).clientHeight).to.be.greaterThan(0);
            expect(deck.scrollWidth).to.be.at.most(deck.clientWidth);
            expect(deck.getBoundingClientRect().bottom).to.be.at.most(canvas.getBoundingClientRect().top + 1);
            await executeServerCommand('review-screenshot', { path: `/tmp/crm-mobile-${panel}.png` });
        }
        stage.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await waitUntil(() => deck.clientHeight === 0);
        expect(root.activeElement).to.equal(qs(root, '[data-panel=search]'));
        await setViewport({ width: 1024, height: 768 });
        await waitUntil(() => !root.querySelector('.mobile-controls')
            && !!root.querySelector('crm-graph-timeline'), 'desktop workspace after resize', { timeout: 4000 });
        expect(qs(root, 'crm-graph-toolbar').clientWidth).to.be.greaterThan(0);
        expect(qs(root, 'crm-graph-legend').clientWidth).to.be.greaterThan(0);
        expect(qs(root, 'crm-graph-timeline').clientWidth).to.be.greaterThan(0);
        stage.style.width = '660px';
        await waitUntil(() => !!root.querySelector('.mobile-controls'), 'compact workspace after resize', { timeout: 4000 });
        expect(deck.clientHeight).to.equal(0);
        qs(root, '[data-panel=timeline]').click();
        await waitUntil(() => !!root.querySelector('crm-graph-timeline'));
        const timeline = qs(root, 'crm-graph-timeline');
        expect(getComputedStyle(timeline).display).to.equal('grid');
        expect(deck.getBoundingClientRect().bottom).to.be.at.most(canvas.getBoundingClientRect().top + 1);
    });

    it('узкий экран сохраняет читаемые узлы, связи и полноразмерные кнопки', async () => {
        await setViewport({ width: 320, height: 568 });
        const stage = await fixture<TestEl>(html`<crm-graph-workspace style="height:484px"></crm-graph-workspace>`);
        const bus = getPlatformBus();
        const ru = bus.getState().i18n.translations.ru;
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { ...ru, crm: crmRu } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'crm' });
        const root = shadow(stage);
        await waitForPhoneGraph(root);
        const canvas = shadow(qs(root, 'crm-mindmap-canvas'));
        const viewport = qs(canvas, '.viewport');
        await executeServerCommand('review-screenshot', { path: '/tmp/crm-graph-narrow.png' });
        expect(viewport.scrollWidth).to.be.at.most(viewport.clientWidth);
        expect(viewport.scrollHeight).to.be.greaterThan(viewport.clientHeight);
        expect(canvas.querySelectorAll('.edge-path')).to.have.length(4);
        const tools = qs(root, '.mobile-controls');
        expect(tools.scrollWidth).to.be.at.most(tools.clientWidth);
        for (const button of tools.querySelectorAll('button')) {
            expect(button.clientWidth).to.be.at.least(48);
            expect(button.clientHeight).to.be.at.least(48);
        }
    });

    it('полный экран графа памяти рендерит узлы типов памяти с хромом workspace', async () => {
        const stage = await fixture<TestEl>(html`
            <platform-island padding="none" content-no-scroll style="height:920px">
                <crm-graph-workspace></crm-graph-workspace>
            </platform-island>
        `);
        seedCrm();

        await waitUntil(() => {
            const ws = document.querySelector('crm-graph-workspace');
            if (!(ws instanceof HTMLElement) || !ws.shadowRoot) return false;
            const canvas = ws.shadowRoot.querySelector('crm-mindmap-canvas');
            if (!(canvas instanceof HTMLElement) || !canvas.shadowRoot) return false;
            return !!ws.shadowRoot.querySelector('crm-graph-timeline')
                && !!ws.shadowRoot.querySelector('crm-graph-toolbar')
                && canvas.shadowRoot.innerHTML.includes('Ivan prefers concise Friday reports');
        }, 'memory mindmap rendered inside workspace', { timeout: 10000 });
        seedCrm();

        const ws = document.querySelector('crm-graph-workspace');
        if (!(ws instanceof HTMLElement) || !ws.shadowRoot) throw new Error('workspace required');
        const canvas = qs(ws.shadowRoot, 'crm-mindmap-canvas');
        for (const layer of [ws, qs(ws.shadowRoot, '.canvas-stage'), canvas]) {
            expect(getComputedStyle(layer).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        }
        const timeline = qs(ws.shadowRoot, 'crm-graph-timeline').getBoundingClientRect();
        const toolbar = qs(ws.shadowRoot, 'crm-graph-toolbar').getBoundingClientRect();
        const nodes = shadow(canvas).querySelectorAll('.node-hit');
        expect(nodes.length).to.be.greaterThan(0);
        for (const node of nodes) {
            const rect = node.getBoundingClientRect();
            expect(rect.left).to.be.greaterThan(timeline.right);
            expect(rect.right).to.be.lessThan(toolbar.left);
        }
        const header = qs(ws.shadowRoot, 'page-header');
        expect(header.getBoundingClientRect().left - stage.getBoundingClientRect().left).to.equal(24);
        const box = ws.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(400);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: box.width,
            height: box.height,
        });
    });
});
