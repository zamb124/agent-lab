/**
 * «Спросить пространство» — reflect-панель на ленте сущностей.
 *
 * Глазами пользователя: открываешь пространство (банк памяти агента или обычные
 * продажи — без разницы), задаёшь вопрос своими словами в поле над списком — и
 * получаешь рассуждение с уверенностью, слоями evidence и цитатами. Цитата —
 * не текст в вакууме, а живая ссылка на сущность графа: имя, тип, дословная
 * выдержка. Панель не отдельный экран — часть той же ленты NetWorkle.
 */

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
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import { namespacesReflectOp } from '../../../../apps/crm/ui/events/resources/reflect.resource.js';
import '../../../../apps/crm/ui/pages/entities-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT_IDLE = '/tmp/crm-reflect-ask-idle.png';
const SHOT_ANSWER = '/tmp/crm-reflect-ask-answer.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

const REFLECT_RESPONSE = {
    answer: 'Ivan moved his quarterly target to 420 units after the March review. [1]',
    citations: [
        {
            entity_id: 'fact-target',
            entity_name: 'Ivan quarterly target moved to 420 units',
            entity_type: 'fact',
            quote: 'Квартальная цель Ивана выросла до 420 единиц.',
        },
        {
            entity_id: 'mm-1',
            entity_name: 'Ivan evaluates risks before speed',
            entity_type: 'mental_model',
            quote: 'Сначала риски, потом скорость.',
        },
    ],
    confidence: 0.86,
    insufficient_evidence: false,
    layers_used: ['mental_models', 'facts'],
    retrieved_count: 7,
    evidence_token_budget_spent: 1180,
};

const MEMORY_TYPES = [
    { type_id: 'fact', list_entity_type: 'fact', list_entity_subtype: null, parent_type_id: null, namespace: 'agent-brain', name: 'Fact', icon: 'pin', color: '#4ade80', is_system: true },
    { type_id: 'observation', list_entity_type: 'observation', list_entity_subtype: null, parent_type_id: null, namespace: 'agent-brain', name: 'Observation', icon: 'sparkle', color: '#fbbf24', is_system: true },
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

function jsonResponse(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
    });
}

const reflectCalls: Array<Record<string, unknown>> = [];

describe('crm entities — reflect ask panel', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        reflectCalls.length = 0;

        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/crm/api/v1/entities/query')) {
                return Promise.resolve(jsonResponse({ items: [], next_cursor: null, has_more: false }));
            }
            if (url.includes('/crm/api/v1/entities/aggregate')) {
                return Promise.resolve(jsonResponse({ total: 0, by_type: {}, by_status: {} }));
            }
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            if (opts.type === 'crm/entity_types/list_requested') {
                return Promise.resolve({ items: MEMORY_TYPES, total: 2, limit: 200, offset: 0 });
            }
            if (opts.type === 'crm/entities/aggregate_requested') {
                return Promise.resolve({ total: 0, by_type: {}, by_status: {} });
            }
            if (opts.type === 'crm/namespaces/reflect_requested') {
                reflectCalls.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve(REFLECT_RESPONSE);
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

    it('вопрос в панели возвращает рассуждение с живыми цитатами на сущности графа', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <crm-entities-page style="display:block;height:100%;"></crm-entities-page>
            </div>
        `);
        void stage;
        seedCrm();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('crm-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');

        // Панель «Спросить пространство» видна на ленте конкретного пространства
        await waitUntil(() => {
            seedCrm();
            return page.shadowRoot!.querySelector('crm-reflect-ask') instanceof HTMLElement;
        }, 'reflect ask panel rendered', { timeout: 8000 });

        const panel = page.shadowRoot!.querySelector('crm-reflect-ask') as HTMLElement;
        await waitUntil(() => panel.shadowRoot?.querySelector('input, textarea') instanceof HTMLElement, 'reflect input rendered', { timeout: 8000 });

        // Кадр 1: панель в исходном состоянии — заголовок, поле, кнопка
        const boxIdle = panel.getBoundingClientRect();
        expect(boxIdle.height).to.be.greaterThan(20);
        await executeServerCommand('review-screenshot', {
            path: SHOT_IDLE,
            x: Math.max(0, boxIdle.x),
            y: Math.max(0, boxIdle.y),
            width: Math.min(boxIdle.width, 1360),
            height: Math.min(boxIdle.height + 40, 300),
        });

        // Пользователь спрашивает своими словами и отправляет
        const input = panel.shadowRoot!.querySelector('input, textarea') as HTMLInputElement;
        input.value = 'what changed about Ivan targets?';
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        panel.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await new Promise((resolve) => setTimeout(resolve, 50));

        const submitBtn = panel.shadowRoot!.querySelector('button[type="submit"], button.submit, button');
        if (!(submitBtn instanceof HTMLButtonElement)) throw new Error('reflect submit button required');
        submitBtn.click();

        // Ответ с цитатами отрендерился
        await waitUntil(() => {
            const text = panel.shadowRoot?.textContent ?? '';
            return text.includes('quarterly target') && text.includes('420 units');
        }, 'reflect answer rendered', { timeout: 8000 });

        // Строго: вопрос ушёл в op с namespace пространства — никаких подставлений клиента
        expect(reflectCalls.length).to.be.greaterThan(0);
        expect(reflectCalls[0]!.namespace).to.equal('agent-brain');
        expect(String(reflectCalls[0]!.query)).to.include('Ivan');

        const answerText = panel.shadowRoot!.textContent ?? '';
        // Уверенность и слои evidence — человеческие, не технические
        expect(answerText).to.match(/confidence|уверенност/i);
        // Обе цитаты видны именами сущностей — живые ссылки в граф
        expect(answerText).to.include('Ivan quarterly target moved to 420 units');
        expect(answerText).to.include('Ivan evaluates risks before speed');

        // Кадр 2: ответ с цитатами — финальный осмотр стилей
        const boxAnswer = panel.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_ANSWER,
            x: Math.max(0, boxAnswer.x),
            y: Math.max(0, boxAnswer.y),
            width: Math.min(boxAnswer.width, 1360),
            height: Math.min(boxAnswer.height + 40, 700),
        });
    });
});
