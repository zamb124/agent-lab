/**
 * Лента сущностей пространства памяти агента — обычный список NetWorkle.
 *
 * Глазами обычного пользователя: открываешь пространство «Agent brain» в разделе
 * Entities — и видишь всё, что агент запомнил, привычным списком, как клиентов
 * или сделки: каждая строка с человеческим именем, типом (факт, наблюдение,
 * ментальная модель) и статусом. Нет никакого отдельного «экрана памяти» —
 * память читается тем же списком сущностей, что и любое рабочее пространство
 * компании. Ментальная модель в списке — такая же строка графа, а не запись
 * в стороннем хранилище.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { isI18nBundleReady } from '@platform/lib/events/effects/i18n.effect.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-work-item-modal.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { workItem } from '../../helpers/work-item.js';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import {
    entitiesResource,
    entitiesListResource,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { namespacesReflectOp } from '../../../../apps/networkle/ui/events/resources/reflect.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import '../../../../apps/networkle/ui/pages/entities-page.js';
import { readNetworkleListViewMode, writeNetworkleListViewMode } from '../../../../apps/networkle/ui/_helpers/networkle-list-view-mode-preference.js';
import { ensureTokensLoaded, qs, shadow, searchControl, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-entities-list-agent-memory.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

const MEMORY_ROWS = [
    {
        entity_id: 'fact-target',
        name: 'Ivan quarterly target moved to 420 units',
        entity_type: 'fact',
        entity_subtype: null,
        status: 'active',
        description: 'Квартальная цель Ивана выросла до 420 единиц.',
        namespace: 'agent-brain',
    },
    {
        entity_id: 'fact-1',
        name: 'Ivan prefers concise Friday reports',
        entity_type: 'fact',
        entity_subtype: null,
        status: 'active',
        description: 'Иван предпочитает короткие отчёты по пятницам.',
        namespace: 'agent-brain',
        attributes: { kind: 'world' },
        tags: [],
        created_at: '2026-01-02T10:00:00Z',
        updated_at: '2026-01-02T10:00:00Z',
    },
    {
        entity_id: 'obs-1',
        name: 'Ivan asked to keep the report to one page',
        entity_type: 'observation',
        entity_subtype: null,
        status: 'active',
        description: 'Иван попросил уместить отчёт в одну страницу.',
        namespace: 'agent-brain',
        attributes: {},
        tags: [],
        created_at: '2026-01-03T10:00:00Z',
        updated_at: '2026-01-03T10:00:00Z',
    },
    {
        entity_id: 'mm-1',
        name: 'Ivan evaluates risks before speed',
        entity_type: 'mental_model',
        entity_subtype: null,
        status: 'active',
        description: 'Иван принимает решения, сначала оценивая риски.',
        namespace: 'agent-brain',
        attributes: { question: 'Как Иван принимает решения?', answer: 'Сначала риски, потом скорость.' },
        tags: [],
        created_at: '2026-01-04T10:00:00Z',
        updated_at: '2026-01-04T10:00:00Z',
    },
];

const MEMORY_TYPES = [
    {
        type_id: 'fact',
        list_entity_type: 'fact',
        list_entity_subtype: null,
        parent_type_id: null,
        namespace: 'agent-brain',
        name: 'Fact',
        icon: 'pin',
        color: '#4ade80',
        is_system: true,
    },
    {
        type_id: 'observation',
        list_entity_type: 'observation',
        list_entity_subtype: null,
        parent_type_id: null,
        namespace: 'agent-brain',
        name: 'Observation',
        icon: 'sparkle',
        color: '#fbbf24',
        is_system: true,
    },
    {
        type_id: 'mental_model',
        list_entity_type: 'mental_model',
        list_entity_subtype: null,
        parent_type_id: null,
        namespace: 'agent-brain',
        name: 'Mental model',
        icon: 'book-open',
        color: '#2563eb',
        is_system: true,
    },
];

function seedNetworkle() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, networkle: networkleEn, platform: platformEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

const queryBodies: Array<Record<string, unknown>> = [];

function jsonResponse(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
    });
}

describe('networkle entities list — agent memory namespace', function () {
    this.timeout(20_000);
    let rows: Record<string, unknown>[];
    let originalView: string;

    beforeEach(async () => {
        originalView = readNetworkleListViewMode('entities', 'cards');
        writeNetworkleListViewMode('entities', 'cards');
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        queryBodies.length = 0;
        rows = MEMORY_ROWS;

        // HTTP cursor-лента entities: POST /networkle/api/v1/entities/query
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/networkle/api/v1/entities/query')) {
                try {
                    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : {};
                    queryBodies.push(body as Record<string, unknown>);
                } catch {
                    queryBodies.push({});
                }
                // Честная фильтрация по словам запроса: recall показывает пользователю
                // именно те факты памяти, что отвечают его словам, — не весь банк скопом
                const lastBody = queryBodies[queryBodies.length - 1] ?? {};
                const q = typeof lastBody.query === 'string' ? lastBody.query.trim().toLowerCase() : '';
                const matches = q.length === 0
                    ? rows
                    : rows.filter((row) => q.split(/\s+/).some((word) =>
                        `${row.name} ${row.description}`.toLowerCase().includes(word)));
                return Promise.resolve(
                    jsonResponse({ items: matches, next_cursor: null, has_more: false }),
                );
            }
            // Всё не-API — настоящее: SVG-иконки, i18n, ассеты грузятся реальные,
            // мокируется только backend API ленты.
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: MEMORY_TYPES, total: 3, limit: 200, offset: 0 });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };

        bootstrapTestBus({
            factories: [...worktrackerWorkItemFactories, entitiesResource, entitiesListResource, entityTypesResource, entityBulkDeleteOp, entityBulkUpdateOp, namespacesReflectOp],
        });
        await waitUntil(() => isI18nBundleReady(getPlatformBus().getState().i18n), 'initial translations', { timeout: 15_000 });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 900 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
        writeNetworkleListViewMode('entities', originalView);
    });

    async function renderList() {
        const page = await fixture<TestEl>(html`<networkle-entities-page style="height:100dvh"></networkle-entities-page>`);
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        const root = shadow(page);
        await waitUntil(() => root.querySelector('.row-action') && !root.querySelector('.list-results[inert]'));
        return root;
    }

    async function openMenu(root: ShadowRoot, trigger: HTMLElement) {
        trigger.focus();
        await sendKeys({ press: 'Enter' });
        await waitUntil(() => root.querySelector('.list-panel platform-menu')?.shadowRoot?.activeElement);
        return shadow(qs(root, '.list-panel platform-menu'));
    }

    it('keeps the namespace and status on the next page of a filtered list', async () => {
        const root = await renderList();
        const request = window.fetch;
        const pages: Record<string, unknown>[] = [];
        window.fetch = (input, init) => {
            if (typeof init?.body !== 'string' || !String(input).includes('/entities/query')) return request(input, init);
            const body = JSON.parse(init.body);
            pages.push(body);
            const first = pages.length === 1;
            return Promise.resolve(jsonResponse({
                items: [MEMORY_ROWS[first ? 0 : 1]], has_more: first, next_cursor: first ? 'more' : null,
            }));
        };
        await setViewport({ width: 1280, height: 1000 });
        qs(root, '.quick-filters .filter-group > button.filter-tag:nth-last-child(2)').click();
        await waitUntil(() => pages.length >= 2 && root.querySelectorAll('.row-action').length === 2, 'next page');
        expect(pages[0]).to.deep.include({ namespace: 'agent-brain', filters: { field: 'status', op: '$eq', value: 'active' } });
        expect(pages[1]).to.deep.equal({ ...pages[0], cursor: 'more' });
    });

    it('retains only failed IDs and retries a partial status change once', async () => {
        const requests: unknown[] = [];
        const notices: unknown[] = [];
        const request = platformWs.request;
        platformWs.request = opts => {
            if (opts.type !== 'networkle/entities/bulk_update_requested') return request(opts);
            requests.push(opts.payload);
            return Promise.resolve({
                updated: [{ ...MEMORY_ROWS[requests.length - 1], status: 'archived' }],
                errors: requests.length === 1 ? [{ index: 1, entity_id: 'fact-1', error: 'conflict' }] : [],
            });
        };
        const root = await renderList();
        qs(root, '.quick-filters .filter-group > button.filter-tag:nth-last-child(2)').click();
        await waitUntil(() => queryBodies.at(-1)?.filters && !root.querySelector('.list-results[inert]'));
        const stop = getPlatformBus().subscribeType(CoreEvents.UI_TOAST_SHOW, event => notices.push(event.payload));
        try {
            for (const row of [...root.querySelectorAll('.entity-card-item')].slice(0, 2)) {
                const menu = await openMenu(root, qs(row, '.row-commands'));
                qs(menu, '[data-menu-item="select"]').click();
                await waitUntil(() => row.classList.contains('selected'));
            }
            const archive = async () => {
                const menu = await openMenu(root, qs(shadow(qs(root, '.bulk-status')), 'button'));
                expect([...menu.querySelectorAll('.label')].map(item => item.textContent?.trim()))
                    .to.deep.equal(['Active', 'Archived', 'Draft', 'Completed']);
                qs(menu, '[data-menu-item="archived"]').click();
            };
            await archive();
            await waitUntil(() => root.querySelectorAll('.entity-card-item.selected').length === 1, 'partial selection');
            expect(root.querySelector('[data-entity-id="fact-target"]')).to.equal(null);
            expect(qs(root, '.selected .row-action').dataset.entityId).to.equal('fact-1');
            expect(notices).to.have.length(1);
            expect(notices[0]).to.include({ type: 'warning', i18n_key: 'networkle:toast.entity.bulk_partial' });
            await archive();
            await waitUntil(() => !root.querySelector('.bulk-actions'), 'retry succeeded');
            expect(notices).to.have.length(2);
            expect(notices[1]).to.include({ type: 'success', i18n_key: 'networkle:toast.entity.bulk_updated' });
            const update = (entity_id: string) => ({ entity_id, updates: { status: 'archived' } });
            expect(requests).to.deep.equal([
                { items: [update('fact-target'), update('fact-1')] },
                { items: [update('fact-1')] },
            ]);
        } finally {
            stop();
        }
    });

    it('keeps commands independent from the card and table hit areas', async () => {
        rows = [{ ...MEMORY_ROWS[0], user_id: 'u-test' }, ...MEMORY_ROWS.slice(1)];
        const root = await renderList();
        const menu = await openMenu(root, qs(root, '.row-commands'));
        expect(menu.querySelector('[data-menu-item="delete"]')).to.exist;
        qs(menu, '[data-menu-item="merge"]').click();
        await waitUntil(() => root.querySelector('.merge-mark'));
        expect(root.querySelector('networkle-entity-detail-page')).to.equal(null);
        const views = shadow(qs(root, 'page-header platform-segmented-control'));
        qs(views, '.segment-wrap:last-child button').click();
        await waitUntil(() => root.querySelector('tbody tr .merge-mark'));
        const row = qs(root, 'tbody tr:nth-child(2)');
        const more = qs(row, '.row-commands');
        const radius = getComputedStyle(more).borderRadius;
        const other = await openMenu(root, more);
        expect(getComputedStyle(more).borderRadius).to.equal(radius);
        expect(other.querySelector('[data-menu-item="delete"]')).to.equal(null);
        expect(qs(other, '[data-menu-item="merge"]').textContent).to.include('Merge with marked entity');
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => more.matches(':focus'));
        const open = qs(row, '.row-action');
        const rect = row.getBoundingClientRect();
        const point: [number, number] = [Math.round(rect.x + rect.width / 2), Math.round(rect.y + rect.height / 2)];
        expect(root.elementFromPoint(...point)).to.equal(open);
        await sendMouse({ type: 'move', position: point });
        await sendMouse({ type: 'down' });
        try {
            expect(open.matches(':active')).to.be.true;
            expect(getComputedStyle(open).boxShadow).not.to.equal('none');
            expect(root.querySelector('networkle-entity-detail-page')).to.equal(null);
            await sendMouse({ type: 'move', position: [1, 1] });
        } finally {
            await sendMouse({ type: 'up' });
        }
        expect(root.querySelector('networkle-entity-detail-page')).to.equal(null);
        expect(root.querySelectorAll('tbody .row-action')).to.have.length(MEMORY_ROWS.length);
    });

    it('opens the shared bulk menu above the list and returns focus on Escape', async () => {
        await setViewport({ width: 320, height: 640 });
        const root = await renderList();
        qs(root, '.entity-card-item .row-action').dispatchEvent(new MouseEvent('click', { ctrlKey: true, bubbles: true }));
        await waitUntil(() => root.querySelector('.bulk-status'));
        const button = qs(shadow(qs(root, '.bulk-status')), 'button');
        const menu = await openMenu(root, button);
        await waitUntil(() => menu.activeElement?.getAttribute('data-menu-item') === 'active', 'first status');
        const bounds = menu.activeElement!.getBoundingClientRect();
        expect(bounds.left).to.be.at.least(0);
        expect(bounds.right).to.be.at.most(innerWidth);
        await sendKeys({ press: 'ArrowDown' });
        await waitUntil(() => menu.activeElement?.getAttribute('data-menu-item') === 'archived');
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => button.matches(':focus') && button.getAttribute('aria-expanded') === 'false', 'return to trigger');
        expect(root.querySelectorAll('.entity-card-item.selected')).to.have.length(1);
        seedCompanyNamespaceSelection('c-test', 'another-space');
        await waitUntil(() => queryBodies.at(-1)?.namespace === 'another-space', 'new namespace request');
        await waitUntil(() => !root.querySelector('.bulk-actions, .entity-card-item.selected'), 'old selection cleared');
    });

    it('preserves tag filters and focus through task inspection, then resets one pending query', async () => {
        await setViewport({ width: 320, height: 640 });
        rows = [
            { ...MEMORY_ROWS[0], entity_type: 'task', work_item_id: 'task-1', tags: ['Q4-Plan'] },
            ...MEMORY_ROWS.slice(1),
            { ...MEMORY_ROWS[1], entity_id: 'fact-2' },
        ];
        const request = platformWs.request;
        platformWs.request = opts => opts.type === 'worktracker/work_items/item_requested'
            ? Promise.resolve({ ...workItem('task-1', 'Review contract'), state: 'open', kind: 'generic', priority: 'normal' })
            : request(opts);
        getPlatformBus().dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        const host = await fixture<TestEl>(html`<div>
            <networkle-entities-page style="height:100dvh"></networkle-entities-page>
            <platform-modal-stack></platform-modal-stack>
        </div>`);
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        const root = shadow(qs(host, 'networkle-entities-page'));
        await waitUntil(() => root.querySelector('platform-work-item-badge')?.shadowRoot?.textContent?.includes('Review contract') === true, 'linked task');
        const bar = qs(root, 'platform-filter-bar');
        const toggle = qs(shadow(bar), 'button');
        expect(toggle.getAttribute('aria-expanded')).to.equal('false');
        toggle.click();
        await waitUntil(() => toggle.getAttribute('aria-expanded') === 'true');
        const field = qs(bar, 'platform-field[type="array"]');
        const tags = shadow(qs(shadow(qs(shadow(field), 'platform-field-array')), 'tag-input'));
        const input = qs<HTMLInputElement>(tags, 'input');
        const addTag = () => {
            input.value = 'Q4-Plan';
            input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, composed: true }));
        };
        addTag();
        addTag();
        await waitUntil(() => queryBodies.some(body => body.filters != null), 'tag request');
        expect(queryBodies.at(-1)?.filters).to.deep.equal({ field: 'tags', op: '$contains', value: 'Q4-Plan' });
        expect(input.value).to.equal('');
        expect(tags.querySelectorAll('.tag')).to.have.length(1);
        if (matchMedia('(pointer: fine) and (hover: hover)').matches) {
            expect(field.offsetHeight).to.equal(qs(bar, 'platform-date-picker').offsetHeight);
        }
        expect(bar.activeCount).to.equal(1);
        toggle.click();
        await waitUntil(() => field.offsetHeight === 0);
        const list = qs(root, '.cards-scroll');
        const listTags = qs(root, '.cards-grid platform-field[type="array"]');
        expect(shadow(qs(shadow(listTags), 'platform-field-array')).textContent).to.include('Q4-Plan');
        const badge = qs(root, 'platform-work-item-badge');
        const trigger = qs(shadow(badge), 'button');
        await waitUntil(() => list.scrollHeight > list.clientHeight && !list.querySelector('[aria-busy="true"]'));
        list.scrollTop = 64;
        trigger.focus({ preventScroll: true });
        const scroll = list.scrollTop;
        expect(scroll).to.be.greaterThan(0);
        trigger.click();
        const dialog = () => document.querySelector('platform-work-item-modal');
        await waitUntil(() => dialog()?.shadowRoot?.querySelector('platform-work-item-detail')?.shadowRoot?.querySelector('.title-block platform-field'));
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !dialog() && shadow(badge).activeElement === trigger);
        expect(root.querySelector('networkle-entity-detail-page')).to.equal(null);
        expect(list.scrollTop).to.equal(scroll);
        expect(bar.activeCount).to.equal(1);
        const typeAppearance = () => {
            const type = qs(root, '.entity-type-badge');
            const style = getComputedStyle(type);
            return [type.textContent, type.offsetHeight, style.borderRadius, style.backgroundColor, style.color];
        };
        const cardType = typeAppearance();
        expect(cardType[1]).to.equal(20);
        const mobileView = qs(shadow(qs(root, 'page-header platform-button[icon-only]:nth-of-type(2)')), 'button');
        mobileView.click();
        await waitUntil(() => root.querySelector('.entities-table platform-work-item-badge')?.shadowRoot?.textContent?.includes('Review contract'));
        expect(typeAppearance()).to.deep.equal(cardType);
        const tableBadge = qs(root, '.entities-table platform-work-item-badge');
        const tableTrigger = qs(shadow(tableBadge), 'button');
        tableTrigger.focus();
        await sendKeys({ press: 'Enter' });
        await waitUntil(() => dialog()?.shadowRoot?.querySelector('platform-work-item-detail'));
        expect(root.querySelector('networkle-entity-detail-page')).to.equal(null);
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !dialog() && shadow(tableBadge).activeElement === tableTrigger);
        expect(bar.activeCount).to.equal(1);
        expect(list.scrollWidth).to.be.at.most(list.clientWidth);
        mobileView.click();
        await waitUntil(() => root.querySelector('.cards-grid'));
        const search = searchControl(qs(bar, '.search-box'))!;
        search.value = 'pending query';
        search.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        const reset = qs(shadow(qs(root, '.clear-filters-btn')), 'button');
        expect(reset.getBoundingClientRect().right).to.be.at.most(innerWidth);
        const reads = queryBodies.length;
        reset.click();
        await waitUntil(() => queryBodies.length > reads, 'reset requested');
        expect(queryBodies.at(-1)).not.to.have.property('filters');
        expect(queryBodies.at(-1)).not.to.have.property('query');
        expect(search.matches(':focus')).to.be.true;
        expect(tags.querySelector('.tag')).to.equal(null);
        await new Promise(resolve => setTimeout(resolve, 400));
        expect(queryBodies.length).to.equal(reads + 1);
    });

    it('лента пространства «Agent brain» показывает факты, наблюдения и ментальную модель обычным списком', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <networkle-entities-page style="display:block;height:100%;"></networkle-entities-page>
            </div>
        `);
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        await waitUntil(() => {
            const page = document.querySelector('networkle-entities-page');
            const text = page instanceof HTMLElement ? page.shadowRoot?.textContent ?? '' : '';
            return text.includes('Ivan prefers concise Friday reports');
        }, 'memory rows rendered', { timeout: 8000 });

        const page = document.querySelector('networkle-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');
        const text = page.shadowRoot.textContent ?? '';

        // Человек видит память агента обычным списком сущностей: имена человеческие
        expect(text).to.include('Ivan prefers concise Friday reports');
        expect(text).to.include('Ivan asked to keep the report to one page');
        expect(text).to.include('Ivan evaluates risks before speed');
        // Типы строк — словами каталога, не техническими id
        expect(text).to.match(/fact/i);
        expect(text).to.match(/observation/i);
        expect(text).to.match(/mental model/i);

        const box = page.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(100);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1360),
            height: Math.min(box.height, 860),
        });
        void stage;
    });
    it('пользователь спрашивает память словами — recall уходит семантическим поиском в тот же граф', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-entities-page style="display:block;height:100%;"></networkle-entities-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');

        // Список памяти отрендерился — recall начинается с обычного списка
        await waitUntil(() => {
            seedNetworkle();
            return searchControl(page.shadowRoot?.querySelector('platform-modal-search-field.search-box')) instanceof HTMLInputElement;
        }, 'search input rendered', { timeout: 8000 });

        // Пользователь спрашивает память своими словами: «что я знаю про цели Ивана?»
        const searchInput = searchControl(page.shadowRoot?.querySelector('platform-modal-search-field.search-box'));
        if (!(searchInput instanceof HTMLInputElement)) throw new Error('search input required');
        searchInput.value = 'quarterly target';
        searchInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // После дебаунса уходит запрос в ТОТ ЖЕ графовый query — со словами recall.
        // Никакого memory-only контура чтения: память отвечает обычным поиском NetWorkle
        await waitUntil(() => queryBodies.some((b) => typeof b.query === 'string' && b.query.includes('quarterly target')),
            'recall query emitted', { timeout: 6000 });
        const recallBody = queryBodies.find((b) => typeof b.query === 'string' && b.query.includes('quarterly target'));
        if (recallBody === undefined) throw new Error('recall body required');
        expect(recallBody.namespace).to.equal('agent-brain');
        expect(recallBody.search_mode).to.equal('hybrid');

        const bar = page.shadowRoot.querySelector('platform-filter-bar');
        if (!bar) throw new Error('filter bar required');
        const modes = qs(bar, 'platform-segmented-control');
        const searchPrice = qs(bar, 'platform-price-chip[action="retrieval"]');
        expect(searchPrice).to.have.deep.property('retrieval', {semantic: true, rerank: true});
        // Пользователь переключает режим на semantic — чистый смысловой recall.
        // i18n-гонка: до ресеидирования текст кнопки — сырой ключ, ждём человеческий
        let semanticButton: HTMLButtonElement | undefined;
        await waitUntil(() => {
            seedNetworkle();
            const buttons = [...shadow(modes).querySelectorAll('button')]
                .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
            semanticButton = buttons.find((b) => (b.textContent ?? '').trim().toLowerCase() === 'semantic');
            return semanticButton instanceof HTMLButtonElement;
        }, 'semantic mode button human', { timeout: 6000 });
        if (!(semanticButton instanceof HTMLButtonElement)) throw new Error('semantic mode button required');
        expect(semanticButton.getBoundingClientRect().height).to.be.greaterThan(0);
        semanticButton.click();

        await waitUntil(() => queryBodies.some((b) => b.search_mode === 'semantic'),
            'semantic recall emitted', { timeout: 6000 });
        const semanticBody = queryBodies.filter((b) => b.search_mode === 'semantic').pop();
        if (semanticBody === undefined) throw new Error('semantic body required');
        expect(semanticBody.query).to.equal('quarterly target');

        // Кадр recall-момента: слова пользователя в строке поиска поверх списка памяти
        const box = page.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-entities-recall-memory.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1400),
            height: Math.min(box.height, 900),
        });
    });

    it('память честно говорит «не знаю»: recall без совпадений показывает пустое состояние вместо выдуманных фактов', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: спрашиваешь память о том, чего в ней нет —
        // и она ЧЕСТНО показывает пустоту человеческими словами, а не притворяется,
        // что что-то нашла. Доверие к памяти держится на этом «не знаю».
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-entities-page style="display:block;height:100%;"></networkle-entities-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('networkle-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');
        await waitUntil(() => {
            const input = searchControl(page.shadowRoot?.querySelector('platform-modal-search-field.search-box'));
            return input instanceof HTMLInputElement;
        }, 'search input rendered', { timeout: 6000 });

        // Пользователь спрашивает то, чего память не знает — про маркетинговый
        // бюджет в банке ни одного факта
        const input = searchControl(page.shadowRoot?.querySelector('platform-modal-search-field.search-box'));
        if (!(input instanceof HTMLInputElement)) throw new Error('search input required');
        input.value = 'marketing budget';
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // дебаунс поиска 300ms + запрос — ждём recall-тело с этими словами
        await waitUntil(() => queryBodies.some((b) => b.query === 'marketing budget'),
            'unknown recall query emitted', { timeout: 6000 });

        // Память отвечает честной пустотой: ни одной карточки, человеческое
        // «No entities» и подсказка, что делать дальше.
        // Текст пустого состояния живёт в shadow platform-empty-state — глубокий обход
        const deepText = (root: ParentNode): string => {
            let t = root.textContent ?? '';
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
            }
            return t;
        };
        await waitUntil(() => {
            seedNetworkle();
            return deepText(page.shadowRoot!).includes('No entities');
        }, 'honest empty state rendered', { timeout: 6000 });
        const text = deepText(page.shadowRoot!);
        expect(text).to.include('No entities');
        expect(text).to.include('Create one or adjust filters');
        // ни одного факта памяти не выдумано — карточек нет
        expect(text).to.not.include('Ivan prefers concise');
        expect(text).to.not.include('quarterly target');

        const box = page.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-entities-recall-empty.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1360),
            height: Math.min(box.height, 860),
        });
    });

});
