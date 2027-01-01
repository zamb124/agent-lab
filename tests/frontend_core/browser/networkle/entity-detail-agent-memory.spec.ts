/**
 * Страница детали memory-сущности — полный экран наблюдения в банке памяти.
 *
 * Глазами обычного пользователя: из ленты или графа памяти пользователь
 * открывает наблюдение — и видит полную страницу, как у любой рабочей
 * сущности компании: человеческое имя, тип, описание, атрибуты и цепочку
 * доказательств — какие факты подтверждают наблюдение и какое старое
 * наблюдение оно заменило. Никакого отдельного «экрана памяти» нет —
 * та же страница детали NetWorkle, что у клиента или сделки.
 */

import { expectControlSpacing, expectToolbarGeometry } from '../helpers/control-geometry.js';
import { expectRecordNavigation } from './record-navigation.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-work-item-modal.js';
import { workItem } from '../../helpers/work-item.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import {
    entitiesResource,
    entitiesListResource,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
    entityCardOp,
    entityUpdateOp,
    entityCreateForm,
    entityEditForm,
    entitySearchOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { namespacesReflectOp } from '../../../../apps/networkle/ui/events/resources/reflect.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { relationshipsResource } from '../../../../apps/networkle/ui/events/resources/relationships.resource.js';
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import {
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { grantsListOp } from '../../../../apps/networkle/ui/events/resources/grants.resource.js';
import { relatedEntitiesOp, influenceGraphOp } from '../../../../apps/networkle/ui/events/resources/graph.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import '../../../../apps/networkle/ui/pages/entities-page.js';
import { ensureTokensLoaded, qs, shadow, settleAnimations, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-entity-detail-agent-memory.png';
const realRequest = platformWs.request;

const FACTORIES = [
    ...worktrackerWorkItemFactories,
    entitiesResource,
    entitiesListResource,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
    namespacesReflectOp,
    entityCardOp,
    entityUpdateOp,
    entityCreateForm,
    entityEditForm,
    entitySearchOp,
    entityTypesResource,
    relationshipsResource,
    relationshipTypesResource,
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
    grantsListOp,
    relatedEntitiesOp,
    influenceGraphOp,
    graphViewSlice,
];

const ENTITY = {
    entity_id: 'obs-new-1',
    name: 'Quarterly target moved to 420 units',
    description: 'Confirmed in two consecutive ops syncs: client expanded the quarterly commitment from 380 to 420 units.',
    status: 'active',
    namespace: 'agent-brain',
    entity_type: 'observation',
    entity_subtype: '',
    attributes: {
        confidence_note: 'Supported by the signed expansion letter of intent.',
    },
    tags: ['q4-plan'],
};

const CARD_BUNDLE = {
    entity: ENTITY,
    relationships: [
        {
            relationship_id: 'r-sup',
            source_entity_id: 'obs-new-1',
            target_entity_id: 'obs-old-1',
            relationship_type: 'supersedes',
            confidence: 0.95,
        },
        {
            relationship_id: 'r-sup-fact',
            source_entity_id: 'obs-new-1',
            target_entity_id: 'fact-1',
            relationship_type: 'supports',
            confidence: 0.92,
        },
    ],
    related_entities: [
        {
            entity_id: 'obs-old-1',
            name: 'Quarterly target was 380 units',
            entity_type: 'observation',
            namespace: 'agent-brain',
        },
        {
            entity_id: 'fact-1',
            name: 'Client signed the expansion letter of intent',
            entity_type: 'fact',
            namespace: 'agent-brain',
        },
    ],
    attachments: [],
};

const ENTITY_TYPES = [
    {
        type_id: 'observation',
        list_entity_type: 'observation',
        name: 'Observation',
        icon: 'sparkle',
        color: '#7c3aed',
        namespace: 'agent-brain',
        required_fields: {},
        optional_fields: {
            confidence_note: { type: 'text', label: 'Confidence rationale' },
        },
    },
    {
        type_id: 'fact',
        list_entity_type: 'fact',
        name: 'Fact',
        icon: 'pin',
        color: '#0f766e',
        namespace: 'agent-brain',
        required_fields: {},
        optional_fields: {},
    },
];


const INFLUENCE_GRAPH = {
    root_entity_id: 'obs-new-1',
    nodes: [
        { entity_id: 'obs-new-1', name: 'Quarterly target moved to 420 units', entity_type: 'observation', level: 0 },
        { entity_id: 'obs-old-1', name: 'Quarterly target was 380 units', entity_type: 'observation', level: 1 },
        { entity_id: 'fact-1', name: 'Client signed the expansion letter of intent', entity_type: 'fact', level: 1 },
        { entity_id: 'mm-1', name: 'How Ivan verifies numbers', entity_type: 'mental_model', level: 1 },
    ],
    edges: [
        { source_entity_id: 'obs-new-1', target_entity_id: 'obs-old-1', relationship_type: 'supersedes', weight: 1 },
        { source_entity_id: 'obs-new-1', target_entity_id: 'fact-1', relationship_type: 'supports', weight: 1 },
        { source_entity_id: 'mm-1', target_entity_id: 'obs-new-1', relationship_type: 'supports', weight: 1 },
    ],
};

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

describe('networkle entity detail — memory observation page', function () {
    this.timeout(20_000);

    let graphRequests: number;
    let relationshipRequests: number;
    beforeEach(async () => {
        graphRequests = 0;
        relationshipRequests = 0;
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve(ENTITY);
            }
            if (opts.type === 'networkle/entities/card_requested') {
                return Promise.resolve(CARD_BUNDLE);
            }
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: ENTITY_TYPES, total: ENTITY_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/entities/influence_graph_requested') {
                graphRequests++;
                return Promise.resolve(INFLUENCE_GRAPH);
            }
            if (opts.type === 'networkle/relationship_types/list_requested') {
                relationshipRequests++;
                return Promise.resolve({ items: REL_TYPES, total: REL_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 1100 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('retains one embedded card across breakpoints and restores its caller on Escape and system Back', async () => {
        const realFetch = window.fetch;
        const request = platformWs.request;
        let reads = 0;
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/card_requested') reads++;
            return request(opts);
        };
        window.fetch = (input, init) => {
            const url = input instanceof Request ? input.url : String(input);
            if (!url.includes('/networkle/api/v1/entities/query')) return realFetch(input, init);
            return Promise.resolve(Response.json({ items: [ENTITY, {
                ...ENTITY, entity_id: 'note-1', entity_type: 'note', name: 'Weekly notes',
            }], next_cursor: null, has_more: false }));
        };
        try {
            const page = await fixture<TestEl>(html`<networkle-entities-page style="height:100dvh"></networkle-entities-page>`);
            const root = shadow(page);
            await waitUntil(() => root.querySelector('.row-action') && !root.querySelector('.list-results[inert]'));
            const note = qs(root, '.row-action[data-entity-id="note-1"]');
            expectRecordNavigation(() => note.click(), 'note', 'note-1');
            expect(root.querySelector('.detail-panel')).to.equal(null);
            const trigger = qs(root, '.row-action[data-entity-id="obs-new-1"]');
            trigger.focus();
            await sendKeys({ press: 'Enter' });
            await waitUntil(() => root.querySelector('networkle-entity-detail-page')?.shadowRoot?.querySelector('networkle-entity-card'), 'embedded entity');
            const detail = qs(root, 'networkle-entity-detail-page');
            const card = qs(shadow(detail), 'networkle-entity-card');
            expect(root.activeElement).to.equal(qs(root, '.detail-panel'));
            expect(qs(root, '.list-panel').inert).to.be.true;
            expect(trigger.getAttribute('aria-expanded')).to.equal('true');
            await setViewport({ width: 390, height: 830 });
            await waitUntil(() => root.querySelector('.detail-panel.mobile-active') && !root.querySelector('.detail-backdrop'));
            expect(qs(root, 'networkle-entity-detail-page')).to.equal(detail);
            expect(qs(shadow(detail), 'networkle-entity-card')).to.equal(card);
            await setViewport({ width: 1280, height: 900 });
            await waitUntil(() => root.querySelector('.detail-backdrop'));
            expect(qs(shadow(detail), 'networkle-entity-card')).to.equal(card);
            expect(reads).to.equal(1);
            await sendKeys({ press: 'Escape' });
            await waitUntil(() => !root.querySelector('.detail-panel') && root.activeElement === trigger, 'focus returned');
            expect(qs(root, '.list-panel').inert).to.be.false;
            await setViewport({ width: 390, height: 830 });
            await sendKeys({ press: 'Space' });
            await waitUntil(() => root.querySelector('.detail-panel.mobile-active'));
            window.dispatchEvent(new Event('linnex-back'));
            await waitUntil(() => !root.querySelector('.detail-panel') && root.activeElement === trigger, 'system back');
        } finally {
            window.fetch = realFetch;
        }
    });

    async function linkedTask() {
        const request = platformWs.request;
        let reads = 0;
        const task = { ...ENTITY, entity_type: 'task', work_item_id: 'linked-1' };
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/item_requested') return Promise.resolve(task);
            if (opts.type === 'networkle/entities/card_requested') return Promise.resolve({ ...CARD_BUNDLE, entity: task });
            if (opts.type === 'worktracker/work_items/item_requested') {
                reads++;
                return Promise.resolve({ ...workItem('linked-1', 'Review contract'), state: 'open', priority: 'normal', kind: 'generic' });
            }
            return request(opts);
        };
        const bus = getPlatformBus();
        bus.dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'entity', params: { itemId: 'obs-new-1' }, pathname: '/networkle/entities/obs-new-1', search: '',
        }, { source: 'system' });
        const host = await fixture<TestEl>(html`<div>
            <networkle-entity-detail-page itemId="obs-new-1" style="height:100dvh"></networkle-entity-detail-page>
            <platform-modal-stack></platform-modal-stack>
        </div>`);
        const page = qs(host, 'networkle-entity-detail-page');
        const root = shadow(page);
        await waitUntil(() => root.querySelector('platform-work-item-badge')?.shadowRoot?.textContent?.includes('Review contract') === true);
        const badge = qs(root, 'platform-work-item-badge');
        return { page, root, badge, card: qs(root, 'networkle-entity-card'), reads: () => reads };
    }

    it('renders one Worktracker entry and makes one read for the whole card', async () => {
        const { reads, card } = await linkedTask();
        expect(shadow(card).querySelector('platform-work-item-badge')).to.equal(null);
        expect(reads()).to.equal(1);
    });

    it('returns from Worktracker to the same NETWORKLE draft and keyboard trigger', async () => {
        await setViewport({ width: 390, height: 844 });
        const { page, root, badge, card, reads } = await linkedTask();
        const header = shadow(qs(root, 'page-header'));
        const title = qs(header, '.title');
        await document.fonts.ready;
        expect(title.textContent).to.equal(ENTITY.name);
        expect(title.scrollHeight).to.be.at.most(title.clientHeight + 1);
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(qs(header, '.subtitle').textContent).to.contain('agent-brain');
        const name = qs(shadow(card), '.edit-name-status-row platform-field[type="string"]');
        name.dispatchEvent(new CustomEvent('change', { detail: { value: 'Draft before task' } }));
        await settleAnimations(page);
        const tags = qs(shadow(card), 'platform-field[type="array"]');
        expect(tags.querySelector('[slot="suffix"]')).to.equal(null);
        const editor = qs(shadow(qs(shadow(tags), 'platform-field-array')), 'tag-input');
        const row = qs(shadow(editor), '.tag-container');
        const chip = qs(shadow(editor), '.tag');
        expect(row.offsetHeight).to.be.at.most(chip.offsetHeight + 8);
        const trigger = qs(shadow(badge), 'button');
        trigger.focus();
        trigger.click();
        const modal = () => document.querySelector('platform-work-item-modal');
        await waitUntil(() => modal()?.shadowRoot?.querySelector('platform-work-item-detail')?.shadowRoot?.querySelector('.title-block platform-field'));
        expect(reads()).to.equal(2);
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !modal() && shadow(badge).activeElement === trigger);
        expect(qs(root, 'networkle-entity-card')).to.equal(card);
        expect(name.value).to.equal('Draft before task');
        expect(entityEditForm.selectors.slice(getPlatformBus().getState()).draft.name).to.equal('Draft before task');
    });

    it('dismisses the linked inspector when the active company changes', async () => {
        const { badge } = await linkedTask();
        qs(shadow(badge), 'button').click();
        const modal = () => document.querySelector('platform-work-item-modal');
        await waitUntil(() => modal()?.shadowRoot?.querySelector('platform-work-item-detail')?.shadowRoot?.querySelector('.title-block platform-field'));
        getPlatformBus().dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' });
        await waitUntil(() => !modal(), 'old company inspector dismissed');
    });

    it('keeps relationship results in view and retries a failed link without retyping', async () => {
        await setViewport({ width: 390, height: 720 });
        const request = platformWs.request;
        const target = { ...ENTITY, entity_id: 'obs-3', name: 'Updated forecast' };
        const attempts: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type === 'networkle/entities/query_requested') return { items: [target] };
            if (opts.type === 'networkle/relationships/create_requested') {
                attempts.push(opts.payload);
                if (attempts.length === 1) throw new WsTransportError('Unavailable', 'unavailable');
                return { relationship_id: 'r-new' };
            }
            return request(opts);
        };
        const page = await fixture<TestEl>(html`
            <networkle-entity-detail-page itemId="obs-new-1" style="height:100dvh"></networkle-entity-detail-page>
        `);
        const root = shadow(page);
        await waitUntil(() => root.querySelector('networkle-entity-card')?.shadowRoot?.querySelector('.btn-add-rel-pill'));
        const card = shadow(qs(root, 'networkle-entity-card'));
        qs(card, '.btn-add-rel-pill').click();
        await waitUntil(() => card.querySelector('.rel-add'));
        const fields = card.querySelectorAll('.rel-add platform-field');
        fields[1]!.dispatchEvent(new CustomEvent('change', { detail: { value: 'supports' } }));
        fields[2]!.dispatchEvent(new CustomEvent('change', { detail: { value: 'forecast' } }));
        await waitUntil(() => card.querySelector('.search-result'), 'relationship target', { timeout: 5000 });
        const result = qs(card, '.search-result');
        const rect = result.getBoundingClientRect();
        expect(rect.top).to.be.greaterThan(0);
        expect(rect.bottom).to.be.at.most(innerHeight);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-relation-search-390.png' });
        result.click();
        const submit = qs<HTMLButtonElement>(card, '.rel-add .btn-primary');
        await waitUntil(() => !submit.disabled);
        submit.click();
        await waitUntil(() => attempts.length === 1 && submit.isConnected && !submit.disabled);
        expect(qs(card, '.rel-add platform-field[type="string"]').value).to.equal(target.name);
        submit.click();
        await waitUntil(() => !card.querySelector('.rel-add'));
        expect(attempts).to.have.length(2);
        expect(attempts[1]).to.deep.equal(attempts[0]);
    });

    it('edits a single card directly, keeps the draft across rotation and tabs, cancels in place', async () => {
        const request = platformWs.request;
        let loads = 0;
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/card_requested') loads++;
            return request(opts);
        };
        getPlatformBus().dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'entity', params: { itemId: 'obs-new-1' }, pathname: '/networkle/entities/obs-new-1', search: '',
        }, { source: 'system' });
        const page = await fixture<TestEl>(html`
            <networkle-entity-detail-page itemId="obs-new-1" style="height:100dvh"></networkle-entity-detail-page>
        `);
        const root = shadow(page);
        const submit = () => root.querySelector('platform-button[icon="check"]')?.shadowRoot?.querySelector('button');
        await waitUntil(() => root.querySelector('networkle-entity-card')?.shadowRoot?.querySelector('.edit-name-status-row'));
        const card = qs(root, 'networkle-entity-card');
        expect(submit()).not.to.exist;
        const name = qs(shadow(card), '.edit-name-status-row platform-field[type="string"]');
        name.dispatchEvent(new CustomEvent('change', { detail: { value: 'Draft before graph' } }));
        await waitUntil(() => submit()?.disabled === false, 'save after first change');
        for (const width of [320, 740, 1120]) {
            await setViewport({ width, height: width === 740 ? 360 : 700 });
            await document.fonts.ready;
            await settleAnimations(page);
            await waitUntil(() => {
                const rect = submit()?.getBoundingClientRect();
                return rect && rect.width > 0 && rect.left >= 0 && rect.right <= innerWidth && rect.bottom <= innerHeight;
            }, `save fits at ${width}px`);
            await executeServerCommand('review-screenshot', { path: `/tmp/networkle-entity-direct-${width}.png` });
            expect(qs(root, 'networkle-entity-card')).to.equal(card);
            expect(submit()?.getAttribute('aria-label')).to.equal(page.t('entity_modal.action_save'));
        }
        const group = shadow(qs(root, '.tabs platform-segmented-control'));
        const tabs = group.querySelectorAll('button');
        tabs[2]!.click();
        await waitUntil(() => root.querySelector('networkle-mini-graph'), 'graph mounted');
        expect(qs(root, 'networkle-entity-card')).to.equal(card);
        tabs[0]!.click();
        await waitUntil(() => !root.querySelector('networkle-mini-graph'), 'card visible again');
        expect(name.value).to.equal('Draft before graph');
        expect(entityEditForm.selectors.slice(getPlatformBus().getState()).draft.name).to.equal('Draft before graph');
        qs(root, 'platform-button[icon="close"]').click();
        await waitUntil(() => name.value === ENTITY.name && !submit(), 'reverted without navigation');
        expect(loads).to.equal(1);
    });

    it('saves in the list panel and preserves typing during the request and a failed refresh', async () => {
        const request = platformWs.request;
        let done!: () => void;
        let saves = 0;
        let reads = 0;
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/update_requested') {
                saves++;
                return new Promise(resolve => { done = () => resolve({ ...ENTITY, name: 'Saved' }); });
            }
            if (opts.type === 'networkle/entities/card_requested' && ++reads > 1) {
                return Promise.reject(new WsTransportError('load_failed', 'unavailable'));
            }
            return request(opts);
        };
        const panel = await fixture<TestEl>(html`
            <networkle-entity-detail-page embedded itemId="obs-new-1" style="width:420px;height:760px"></networkle-entity-detail-page>
        `);
        const root = shadow(panel);
        await waitUntil(() => root.querySelector('networkle-entity-card')?.shadowRoot?.querySelector('.edit-name-status-row'));
        const card = qs(root, 'networkle-entity-card');
        const name = qs(shadow(card), '.edit-name-status-row platform-field[type="string"]');
        const type = (value: string) => name.dispatchEvent(new CustomEvent('change', { detail: { value } }));
        type('Saved ');
        await waitUntil(() => root.querySelector('platform-button[icon="check"]'));
        const save = qs(shadow(qs(root, 'platform-button[icon="check"]')), 'button');
        save.click();
        await waitUntil(() => saves === 1 && save.disabled);
        type('Still typing');
        done();
        await waitUntil(() => reads === 2 && !save.disabled);
        expect(name.value).to.equal('Still typing');
        expect(qs(root, 'networkle-entity-card')).to.equal(card);
        qs(root, 'platform-button[icon="close"]').click();
        await waitUntil(() => name.value === 'Saved' && !root.querySelector('platform-button[icon="check"]'));
        expect(saves).to.equal(1);
    });

    it('показывает локализованную подсказку при отказе загрузки карточки', async () => {
        const request = platformWs.request;
        platformWs.request = opts => opts.type === 'networkle/entities/card_requested'
            ? Promise.reject(new WsTransportError('load_failed', 'unavailable'))
            : request(opts);
        const page = await fixture<TestEl>(html`<networkle-entity-detail-page itemId="obs-new-1"></networkle-entity-detail-page>`);
        seedNetworkle();
        const hint = () => page.shadowRoot?.querySelector('platform-empty-state[icon="warning"]')?.getAttribute('hint');
        await waitUntil(() => Boolean(hint()));
        expect(hint()).to.equal(networkleEn.entity_modal.load_failed);
    });

    it('страница наблюдения показывает убеждение, тип и цепочку доказательств человеческими именами', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <networkle-entity-detail-page itemId="obs-new-1" style="display:block;"></networkle-entity-detail-page>
            </div>
        `);
        void stage;
        seedNetworkle();

        const headerTitle = () => {
            const page = document.querySelector('networkle-entity-detail-page');
            if (!(page instanceof HTMLElement) || !page.shadowRoot) return '';
            const header = page.shadowRoot.querySelector('page-header');
            return header instanceof HTMLElement ? (header as unknown as { title: string }).title ?? '' : '';
        };

        await waitUntil(() => {
            return headerTitle().includes('Quarterly target moved to 420 units');
        }, 'memory observation detail rendered', { timeout: 8000 });
        seedNetworkle();

        const page = document.querySelector('networkle-entity-detail-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('detail page required');

        // Убеждение — заголовком страницы человеческим именем
        expect(headerTitle()).to.include('Quarterly target moved to 420 units');

        // Доказательства цепочки рендерит встроенная networkle-entity-card — имена
        // строк связей проверяем по innerHTML карточки: часть контента живёт
        // во вложенных shadow-компонентах строк, невидимых для textContent
        // Строки связей — отдельные компоненты networkle-related-entity-cards со своими
        // shadow root: ни textContent, ни innerHTML карточки их не видят.
        // Рекурсивный deep-text проходит все вложенные shadow — канонический
        // приём harness для составных компонентов платформы.
        const deepText = (root: ParentNode): string => {
            let text = root.textContent ?? '';
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) text += ' ' + deepText(el.shadowRoot);
            }
            return text;
        };
        const cardDeepText = () => {
            const cards = [...(page.shadowRoot?.querySelectorAll('networkle-entity-card') ?? [])];
            return cards
                .map((card) => (card instanceof HTMLElement && card.shadowRoot ? deepText(card.shadowRoot) : ''))
                .join('\n');
        };
        await waitUntil(() => {
            return cardDeepText().includes('Quarterly target was 380 units');
        }, 'superseded evidence rendered', { timeout: 6000 });
        expect(cardDeepText()).to.include('Quarterly target was 380 units');
        expect(cardDeepText()).to.include('Client signed the expansion letter of intent');
        const card = qs(shadow(page), 'networkle-entity-card');
        const neighbors = shadow(qs(shadow(card), 'networkle-related-neighbor-rows'));
        expectRecordNavigation(() => qs(neighbors, '.related-card').click(), 'entity', 'obs-old-1');
        const box = page.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, innerWidth - Math.max(0, box.x)),
            height: Math.min(box.height, 1050),
        });
    });

    it('таб Graph показывает окрестность памяти графом с типовыми цветами', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);height:1000px;display:flex;flex-direction:column;">
                <networkle-entity-detail-page itemId="obs-new-1" style="display:block;flex:1;min-height:0;"></networkle-entity-detail-page>
            </div>
        `);
        void stage;
        seedNetworkle();

        await waitUntil(() => {
            const page = document.querySelector('networkle-entity-detail-page');
            if (!(page instanceof HTMLElement) || !page.shadowRoot) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? (header as unknown as { title: string }).title ?? '' : '';
            return title.includes('Quarterly target moved to 420 units');
        }, 'detail rendered before graph tab', { timeout: 8000 });

        const page = document.querySelector('networkle-entity-detail-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('detail page required');

        // Клик по табу Graph — как обычный пользователь
        const graphTab = [...shadow(qs(page.shadowRoot, '.tabs platform-segmented-control')).querySelectorAll('button')]
            .find((el) => el.textContent?.trim() === 'Graph');
        if (!(graphTab instanceof HTMLElement)) throw new Error('Graph tab required');
        graphTab.click();

        // Мини-граф загружает окрестность и рисует узлы памяти
        await waitUntil(() => {
            const mini = page.shadowRoot?.querySelector('networkle-mini-graph');
            if (!(mini instanceof HTMLElement) || !mini.shadowRoot) return false;
            const canvas = mini.shadowRoot.querySelector('networkle-mindmap-canvas');
            return canvas instanceof HTMLElement;
        }, 'mini graph mounted with mindmap', { timeout: 8000 });
        seedNetworkle();

        expect(relationshipRequests, 'карточка и граф используют один справочник связей').to.equal(1);
        expect(graphRequests, 'один запрос графа при открытии вкладки').to.equal(1);
        const mini = qs(shadow(page), 'networkle-mini-graph');
        const canvas = qs(shadow(mini), 'networkle-mindmap-canvas');
        const target = qs(shadow(canvas), '.node-hit[aria-label*="380"]');
        expectRecordNavigation(() => target.dispatchEvent(new MouseEvent('click', { bubbles: true })), 'entity', 'obs-old-1');
        expectRecordNavigation(() => target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' })), 'entity', 'obs-old-1');
        const host = page.shadowRoot.querySelector('.entity-graph-preview-host');
        if (!(host instanceof HTMLElement)) throw new Error('graph host required');
        const box = host.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-entity-detail-memory-graph-tab.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: box.width,
            height: box.height,
        });
        const graph = shadow(canvas);
        const labels = graph.querySelectorAll('.mm-edge-label');
        const faces = graph.querySelectorAll('.node-face');
        expect(labels.length).to.be.greaterThan(0);
        expect(faces.length).to.be.greaterThan(1);
        for (const label of labels) {
            for (const face of faces) expectControlSpacing([label, face], 3);
        }

        const bar = qs(shadow(mini), '.mini-tools');
        const mode = shadow(qs(bar, 'platform-segmented-control'));
        for (const width of [600, 390, 320]) {
            mini.style.width = `${width}px`;
            await waitUntil(() => {
                const svg = graph.querySelector<SVGSVGElement>('svg.mindmap-svg.portrait');
                return svg !== null && Math.abs(svg.viewBox.baseVal.width - qs(graph, '.viewport').clientWidth) < 1;
            });
            expect(bar.clientWidth).to.be.at.most(width);
            expect(bar.scrollWidth).to.equal(bar.clientWidth);
            const groups = [...bar.querySelectorAll('.mini-pair, .mini-open-full'), qs(mode, '.root')];
            expectToolbarGeometry(groups);
            expectControlSpacing(groups, 8);
            const buttons = [...bar.querySelectorAll('.mini-pair button'), ...mode.querySelectorAll('button')];
            expectToolbarGeometry(buttons);
            expectControlSpacing(buttons, 4);
            for (const label of graph.querySelectorAll<SVGTextElement>('.mm-edge-label')) {
                const scale = label.getScreenCTM()?.a ?? 0;
                expect(scale * parseFloat(getComputedStyle(label).fontSize)).to.be.at.least(11);
                for (const face of graph.querySelectorAll('.node-face')) expectControlSpacing([label, face], 3);
            }
            if (width === 320) {
                const rect = mini.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/networkle-entity-detail-memory-graph-narrow.png', x: rect.x, y: rect.y, width: rect.width, height: rect.height,
                });
            }
        }
    });

    it('таб Relations показывает цепочку доказательств памяти строками с человеческими типами и confidence', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <networkle-entity-detail-page itemId="obs-new-1" style="display:block;"></networkle-entity-detail-page>
            </div>
        `);
        void stage;
        seedNetworkle();

        await waitUntil(() => {
            const page = document.querySelector('networkle-entity-detail-page');
            if (!(page instanceof HTMLElement) || !page.shadowRoot) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? (header as unknown as { title: string }).title ?? '' : '';
            return title.includes('Quarterly target moved to 420 units');
        }, 'detail rendered before relations tab', { timeout: 8000 });
        seedNetworkle();

        const page = document.querySelector('networkle-entity-detail-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('detail page required');

        // Клик по табу Relations — как обычный пользователь
        const relationsTab = [...shadow(qs(page.shadowRoot, '.tabs platform-segmented-control')).querySelectorAll('button')]
            .find((el) => el.textContent?.trim() === 'Relations');
        if (!(relationsTab instanceof HTMLElement)) throw new Error('Relations tab required');
        relationsTab.click();

        const deepText = (root: ParentNode): string => {
            let text = root.textContent ?? '';
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) text += ' ' + deepText(el.shadowRoot);
            }
            return text;
        };
        const rowsText = () => {
            const rows = page.shadowRoot?.querySelector('networkle-related-neighbor-rows');
            return rows instanceof HTMLElement && rows.shadowRoot ? deepText(rows.shadowRoot) : '';
        };

        // Обе строки цепочки доказательств — человеческими именами
        // Гонка async bootstrap i18n: поздний ответ эффекта перезаписывает бандл
        // и строки связей показывают сырые ключи neighbor_row.* — пересеиваем на каждом полле
        await waitUntil(() => {
            seedNetworkle();
            return rowsText().includes('Quarterly target was 380 units');
        }, 'superseded neighbor row rendered', { timeout: 8000 });
        expect(rowsText()).to.include('Quarterly target was 380 units');
        expect(rowsText()).to.include('Client signed the expansion letter of intent');
        // Типы связей человеческими словами — не машинными supports/supersedes
        expect(rowsText()).to.include('Supersedes');
        expect(rowsText()).to.include('Supports');
        // Типы сущностей человеческими именами каталога — не машинными type_id
        expect(rowsText()).to.include('Observation');
        expect(rowsText()).to.include('Fact');
        // Confidence процентами — пользователь видит силу убеждения
        expect(rowsText()).to.match(/9[0-9]\s*%/);

        const section = page.shadowRoot.querySelector('.card-section');
        if (!(section instanceof HTMLElement)) throw new Error('relations section required');
        const box = section.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-entity-detail-memory-relations-tab.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, innerWidth - Math.max(0, box.x)),
            height: Math.min(box.height + 80, 700),
        });
    });
});
