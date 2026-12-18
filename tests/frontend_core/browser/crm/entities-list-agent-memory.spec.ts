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

import { searchControl } from '../helpers/dom.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import {
    entitiesResource,
    entitiesListResource,
    entityAggregateOp,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
} from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import { namespacesReflectOp } from '../../../../apps/crm/ui/events/resources/reflect.resource.js';
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import '../../../../apps/crm/ui/pages/entities-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/crm-entities-list-agent-memory.png';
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

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn, platform: platformEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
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

describe('crm entities list — agent memory namespace', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        queryBodies.length = 0;

        // HTTP cursor-лента entities: POST /crm/api/v1/entities/query
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/crm/api/v1/entities/query')) {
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
                const rows = q.length === 0
                    ? MEMORY_ROWS
                    : MEMORY_ROWS.filter((row) => q.split(/\s+/).some((word) =>
                        `${row.name} ${row.description}`.toLowerCase().includes(word)));
                return Promise.resolve(
                    jsonResponse({ items: rows, next_cursor: null, has_more: false }),
                );
            }
            if (url.includes('/crm/api/v1/entities/aggregate')) {
                return Promise.resolve(jsonResponse({ total: MEMORY_ROWS.length, by_type: {}, by_status: {} }));
            }
            // Всё не-API — настоящее: SVG-иконки, i18n, ассеты грузятся реальные,
            // мокируется только backend API ленты.
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            if (opts.type === 'crm/entity_types/list_requested') {
                return Promise.resolve({ items: MEMORY_TYPES, total: 3, limit: 200, offset: 0 });
            }
            if (opts.type === 'crm/entities/aggregate_requested') {
                return Promise.resolve({ total: 3, by_type: {}, by_status: {} });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };

        bootstrapTestBus({
            factories: [entitiesResource, entitiesListResource, entityTypesResource, entityAggregateOp, entityBulkDeleteOp, entityBulkUpdateOp, namespacesReflectOp],
        });
        seedCrm();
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
    });

    it('лента пространства «Agent brain» показывает факты, наблюдения и ментальную модель обычным списком', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <crm-entities-page style="display:block;height:100%;"></crm-entities-page>
            </div>
        `);
        seedCrm();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        await waitUntil(() => {
            const page = document.querySelector('crm-entities-page');
            const text = page instanceof HTMLElement ? page.shadowRoot?.textContent ?? '' : '';
            return text.includes('Ivan prefers concise Friday reports');
        }, 'memory rows rendered', { timeout: 8000 });

        const page = document.querySelector('crm-entities-page');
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
                <crm-entities-page style="display:block;height:100%;"></crm-entities-page>
            </div>
        `);
        void stage;
        seedCrm();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('crm-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');

        // Список памяти отрендерился — recall начинается с обычного списка
        await waitUntil(() => {
            seedCrm();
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

        // Пользователь открывает панель фильтров кнопкой-adjustment — режимы поиска
        // живут там; клик в скрытую панель был бы нечестным взаимодействием
        const panelToggle = page.shadowRoot?.querySelector(
            'page-header platform-button:has(platform-icon[name="adjustment"])',
        )?.shadowRoot?.querySelector('button');
        if (!(panelToggle instanceof HTMLButtonElement)) throw new Error('filters panel toggle required');
        expect(panelToggle.getBoundingClientRect().height).to.be.greaterThan(0);
        panelToggle.click();
        await waitUntil(() => {
            const panel = page.shadowRoot!.querySelector('.filters-collapsible');
            return panel instanceof HTMLElement && panel.classList.contains('open');
        }, 'filters panel opened', { timeout: 4000 });
        // анимация раскрытия 300ms — даём панели раскрыться полностью перед кадром
        await new Promise((resolve) => setTimeout(resolve, 400));

        // Пользователь переключает режим на semantic — чистый смысловой recall.
        // i18n-гонка: до ресеидирования текст кнопки — сырой ключ, ждём человеческий
        let semanticButton: HTMLButtonElement | undefined;
        await waitUntil(() => {
            seedCrm();
            const buttons = [...page.shadowRoot!.querySelectorAll('.search-mode-btn')]
                .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement);
            semanticButton = buttons.find((b) => (b.textContent ?? '').trim().toLowerCase() === 'semantic');
            return semanticButton instanceof HTMLButtonElement;
        }, 'semantic mode button human', { timeout: 6000 });
        if (!(semanticButton instanceof HTMLButtonElement)) throw new Error('semantic mode button required');
        // кнопка реально видна пользователю, а не зажата в свёрнутой панели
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
            path: '/tmp/crm-entities-recall-memory.png',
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
                <crm-entities-page style="display:block;height:100%;"></crm-entities-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('crm-entities-page');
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
            seedCrm();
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
            path: '/tmp/crm-entities-recall-empty.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1360),
            height: Math.min(box.height, 860),
        });
    });

});
