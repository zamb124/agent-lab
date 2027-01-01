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

import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import { expectRecordNavigation } from './record-navigation.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import { entitiesLookupOp, entitySearchOp } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import {
    personEntitySelfOp,
    overviewGraphOp,
    influenceGraphOp,
    relatedEntitiesOp,
    entityRelationshipsOp,
    shortestPathOp,
    timelineBoundsOp,
} from '../../../../apps/networkle/ui/events/resources/graph.resource.js';
import { graphUiSlice } from '../../../../apps/networkle/ui/events/resources/graph-ui.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import '../../../../apps/networkle/ui/components/networkle-graph-workspace.js';
import '@platform/lib/components/layout/platform-island.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-graph-workspace-agent-memory.png';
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

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const prevEn = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...prevEn, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

async function waitForPhoneGraph(root: ShadowRoot): Promise<void> {
    await waitUntil(() => {
        const canvas = root.querySelector('networkle-mindmap-canvas')?.shadowRoot;
        const target = canvas?.querySelector('.node-hit');
        return !!root.querySelector('.mobile-controls') && !!target && target.getBoundingClientRect().height >= 48;
    }, 'mobile graph controls and full-size node target', { timeout: 4000 });
}

describe('networkle graph workspace — agent memory space', function () {
    this.timeout(25_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/person_self_requested') {
                return Promise.resolve({ entity_id: 'person-1', name: 'Ivan Petrov' });
            }
            if (opts.type === 'networkle/entities/timeline_bounds_requested') {
                return Promise.resolve({ min: null, max: null });
            }
            if (opts.type === 'networkle/entities/query_requested') {
                return Promise.resolve({ items: MEMORY_ENTITIES, total: MEMORY_ENTITIES.length, limit: 120, offset: 0 });
            }
            if (opts.type === 'networkle/entities/overview_graph_requested') {
                return Promise.resolve(OVERVIEW_GRAPH);
            }
            if (opts.type === 'networkle/entities/influence_graph_requested') {
                return Promise.resolve({ root_entity_id: 'person-1', ...OVERVIEW_GRAPH });
            }
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: ENTITY_TYPES, total: ENTITY_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/relationship_types/list_requested') {
                return Promise.resolve({ items: REL_TYPES, total: REL_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedNetworkle();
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

    it('держит поиск и статистику в одном ряду и переносит фильтры в меню без потери значений', async () => {
        const stage = await fixture<TestEl>(html`<networkle-graph-workspace style="height:760px"></networkle-graph-workspace>`);
        seedNetworkle();
        const root = shadow(stage);
        await waitUntil(() => !!root.querySelector('networkle-graph-timeline'));
        const row = qs(root, '.top-row');
        const meta = qs(row, '.overlay-meta');
        const search = shadow(qs(row, 'networkle-graph-search-pill'));
        const field = qs(search, 'platform-modal-search-field');
        const actions = qs(search, 'networkle-graph-actions');
        const menu = shadow(actions);
        const more = qs(menu, '.more');
        const filters = Array.from(actions.children);
        const [viewGroup, searchGroup, scoreGroup] = filters;
        if (!viewGroup || !searchGroup || !scoreGroup) throw new Error('graph filters required');
        const checkRow = () => {
            const box = row.getBoundingClientRect();
            const check = (node: Element) => {
                const rect = node.getBoundingClientRect();
                expect(rect.top + rect.height / 2).to.be.closeTo(box.top + box.height / 2, 1);
                expect(rect.right).to.be.at.most(meta.getBoundingClientRect().left);
            };
            check(field);
            expectToolbarGeometry([
                qs(shadow(qs(field, 'platform-price-chip')), 'button'),
                qs(field, '.graph-action'),
            ]);
            for (const filter of filters) if (filter.slot === 'actions') check(filter);
            if (!more.hidden) {
                check(more);
                expect(getComputedStyle(more).borderRadius).to.equal('9999px');
                expect(more.offsetWidth).to.equal(more.offsetHeight);
            }
            expect(meta.getBoundingClientRect().height).to.equal(box.height);
            expect(row.scrollWidth).to.be.at.most(row.clientWidth);
        };

        await waitUntil(() => more.hidden && filters.every(el => el.slot === 'actions'));
        checkRow();
        // Меняем только ширину самого графа. Вьюпорт остаётся широким.
        stage.style.width = '920px';
        await waitUntil(() => !more.hidden && searchGroup.slot === 'overflow');
        checkRow();
        more.focus();
        await sendKeys({ press: 'Enter' });
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true');
        const searchMode = qs(searchGroup, 'platform-segmented-control');
        const text = qs(shadow(searchMode), 'button');
        expect(scoreGroup.slot).to.equal('overflow');
        const slider = qs<HTMLInputElement>(scoreGroup, 'input');
        expect(text.getBoundingClientRect().width).to.be.greaterThan(0);
        await executeServerCommand('activate-button', { name: 'Text', touch: navigator.maxTouchPoints > 0 });
        slider.focus();
        await sendKeys({ press: 'ArrowRight' });
        await waitUntil(() => text.getAttribute('aria-pressed') === 'true' && slider.value === '0.05');
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => more.getAttribute('aria-expanded') === 'false');
        expect(menu.activeElement).to.equal(more);

        const collapse = qs(meta, '.meta-collapse-btn');
        collapse.click();
        await waitUntil(() => collapse.getAttribute('aria-expanded') === 'false' && viewGroup.slot === 'actions');
        checkRow();
        collapse.click();
        await waitUntil(() => searchGroup.slot === 'overflow');
        more.click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true');
        stage.style.width = '100%';
        await waitUntil(() => more.hidden && more.getAttribute('aria-expanded') === 'false');
        expect(filters.every(el => el.slot === 'actions')).to.equal(true);
        expect(qs(actions, 'input')).to.equal(slider);
        expect(slider.value).to.equal('0.05');
        expect(text.getAttribute('aria-pressed')).to.equal('true');
        checkRow();
    });

    it('показывает все команды узла у нижнего края окна', async () => {
        const stage = await fixture<TestEl>(html`<networkle-graph-workspace style="height:100vh"></networkle-graph-workspace>`);
        seedNetworkle();
        const root = shadow(stage);
        await waitUntil(() => !!root.querySelector('networkle-mindmap-canvas')?.shadowRoot?.querySelector('.node-hit'));
        const canvas = shadow(qs(root, 'networkle-mindmap-canvas'));
        qs(canvas, '.node-hit').dispatchEvent(new MouseEvent('contextmenu', {
            clientX: innerWidth - 4, clientY: innerHeight - 4, bubbles: true, cancelable: true,
        }));
        await waitUntil(() => !!root.querySelector('networkle-graph-context-menu')?.clientHeight);
        const menu = shadow(qs(root, 'networkle-graph-context-menu'));
        const last = qs(menu, 'button:last-of-type').getBoundingClientRect();
        expect(last.bottom).to.be.at.most(innerHeight);
        expect(last.right).to.be.at.most(innerWidth);
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !root.querySelector('networkle-graph-context-menu'));
    });

    it('opens a note from the phone graph without fetching an entity form', async () => {
        const request = platformWs.request;
        const note = { entity_id: 'note-1', entity_type: 'note', name: 'Follow-up notes', level: 1 };
        const graph = {
            root_entity_id: 'person-1', nodes: [...OVERVIEW_GRAPH.nodes, note],
            edges: [...OVERVIEW_GRAPH.edges, {
                source_entity_id: 'person-1', target_entity_id: note.entity_id, relationship_type: 'supports', weight: 1,
            }],
        };
        platformWs.request = opts => ['networkle/entities/overview_graph_requested', 'networkle/entities/influence_graph_requested']
            .includes(opts.type) ? Promise.resolve(graph) : request(opts);
        await setViewport({ width: 390, height: 760 });
        const stage = await fixture<TestEl>(html`<networkle-graph-workspace style="height:720px"></networkle-graph-workspace>`);
        seedNetworkle();
        const root = shadow(stage);
        await waitForPhoneGraph(root);
        const canvas = qs(root, 'networkle-mindmap-canvas');
        const open = qs(shadow(canvas), '.mm-open platform-button[aria-label*="Follow-up"]');
        expectRecordNavigation(() => qs(shadow(open), 'button').click(), 'note', note.entity_id);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-graph-note-390.png' });
    });

    it('телефон оставляет полотно свободным, раскрывает одну панель и сохраняет десктопный вид', async () => {
        await setViewport({ width: 390, height: 660 });
        const stage = await fixture<TestEl>(html`<networkle-graph-workspace style="height:570px"></networkle-graph-workspace>`);
        seedNetworkle();
        const root = shadow(stage);
        await waitForPhoneGraph(root);
        const canvas = qs(root, 'networkle-mindmap-canvas');
        const deck = qs(root, '#graph-panels');
        expect(deck.getBoundingClientRect().height).to.equal(0);
        expect(canvas.clientHeight).to.be.greaterThan(390);
        const fit = qs(root, '.mobile-controls button[aria-pressed]');
        fit.click();
        await waitUntil(() => fit.getAttribute('aria-pressed') === 'true');
        expect(shadow(canvas).querySelector('.mm-open')).to.equal(null);
        fit.click();
        await waitUntil(() => fit.getAttribute('aria-pressed') === 'false');
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-mobile-graph.png' });
        const open = qs(shadow(canvas), '.mm-open platform-button[aria-label*="Ivan Petrov"]');
        const target = qs(shadow(open), 'button');
        expect(target.getBoundingClientRect().width).to.be.at.least(48);
        expect(target.getBoundingClientRect().height).to.be.at.least(48);
        expectRecordNavigation(() => target.click(), 'entity', 'person-1');
        for (const [panel, selector] of [
            ['tools', 'networkle-graph-toolbar'], ['timeline', 'networkle-graph-timeline'],
            ['info', 'networkle-graph-legend'], ['search', 'networkle-graph-search-pill'],
        ] as const) {
            const trigger = qs(root, `[data-panel="${panel}"]`);
            trigger.click();
            await waitUntil(() => trigger.getAttribute('aria-expanded') === 'true');
            expect(root.querySelectorAll('[aria-expanded=true]')).to.have.length(1);
            expect(qs(deck, selector).clientHeight).to.be.greaterThan(0);
            expect(deck.scrollWidth).to.be.at.most(deck.clientWidth);
            expect(deck.getBoundingClientRect().bottom).to.be.at.most(canvas.getBoundingClientRect().top + 1);
            await executeServerCommand('review-screenshot', { path: `/tmp/networkle-mobile-${panel}.png` });
        }
        stage.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await waitUntil(() => deck.clientHeight === 0);
        expect(root.activeElement).to.equal(qs(root, '[data-panel=search]'));
        await setViewport({ width: 1024, height: 768 });
        await waitUntil(() => !root.querySelector('.mobile-controls')
            && !!root.querySelector('networkle-graph-timeline'), 'desktop workspace after resize', { timeout: 4000 });
        expect(qs(root, 'networkle-graph-toolbar').clientWidth).to.be.greaterThan(0);
        expect(qs(root, 'networkle-graph-legend').clientWidth).to.be.greaterThan(0);
        expect(qs(root, 'networkle-graph-timeline').clientWidth).to.be.greaterThan(0);
        stage.style.width = '660px';
        await waitUntil(() => !!root.querySelector('.mobile-controls'), 'compact workspace after resize', { timeout: 4000 });
        expect(deck.clientHeight).to.equal(0);
        qs(root, '[data-panel=timeline]').click();
        await waitUntil(() => !!root.querySelector('networkle-graph-timeline'));
        const timeline = qs(root, 'networkle-graph-timeline');
        expect(getComputedStyle(timeline).display).to.equal('grid');
        expect(deck.getBoundingClientRect().bottom).to.be.at.most(canvas.getBoundingClientRect().top + 1);
    });

    it('узкий экран сохраняет читаемые узлы, связи и полноразмерные кнопки', async () => {
        await setViewport({ width: 320, height: 568 });
        const stage = await fixture<TestEl>(html`<networkle-graph-workspace style="height:484px"></networkle-graph-workspace>`);
        const bus = getPlatformBus();
        const ru = bus.getState().i18n.translations.ru;
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { ...ru, networkle: networkleRu } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'networkle' });
        const root = shadow(stage);
        await waitForPhoneGraph(root);
        const canvas = shadow(qs(root, 'networkle-mindmap-canvas'));
        const viewport = qs(canvas, '.viewport');
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-graph-narrow.png' });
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
                <networkle-graph-workspace></networkle-graph-workspace>
            </platform-island>
        `);
        seedNetworkle();

        await waitUntil(() => {
            const ws = document.querySelector('networkle-graph-workspace');
            if (!(ws instanceof HTMLElement) || !ws.shadowRoot) return false;
            const canvas = ws.shadowRoot.querySelector('networkle-mindmap-canvas');
            if (!(canvas instanceof HTMLElement) || !canvas.shadowRoot) return false;
            return !!ws.shadowRoot.querySelector('networkle-graph-timeline')
                && !!ws.shadowRoot.querySelector('networkle-graph-toolbar')
                && canvas.shadowRoot.innerHTML.includes('Ivan prefers concise Friday reports');
        }, 'memory mindmap rendered inside workspace', { timeout: 10000 });
        seedNetworkle();

        const ws = document.querySelector('networkle-graph-workspace');
        if (!(ws instanceof HTMLElement) || !ws.shadowRoot) throw new Error('workspace required');
        const canvas = qs(ws.shadowRoot, 'networkle-mindmap-canvas');
        for (const layer of [ws, qs(ws.shadowRoot, '.canvas-stage'), canvas]) {
            expect(getComputedStyle(layer).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        }
        const timeline = qs(ws.shadowRoot, 'networkle-graph-timeline').getBoundingClientRect();
        const toolbar = qs(ws.shadowRoot, 'networkle-graph-toolbar').getBoundingClientRect();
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
