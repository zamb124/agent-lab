/**
 * «Спросить пространство» — reflect-панель на ленте сущностей.
 *
 * Глазами пользователя: открываешь пространство (банк памяти агента или обычные
 * продажи — без разницы), задаёшь вопрос своими словами в поле над списком — и
 * получаешь рассуждение с уверенностью, слоями evidence и цитатами. Цитата —
 * не текст в вакууме, а живая ссылка на сущность графа: имя, тип, дословная
 * выдержка. Панель не отдельный экран — часть той же ленты NetWorkle.
 */

import { expectRecordNavigation } from './record-navigation.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import {
    entitiesResource,
    entitiesListResource,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { namespacesReflectOp } from '../../../../apps/networkle/ui/events/resources/reflect.resource.js';
import '../../../../apps/networkle/ui/pages/entities-page.js';
import { ensureTokensLoaded, qs, searchControl, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_IDLE = '/tmp/networkle-reflect-ask-idle.png';
const SHOT_ANSWER = '/tmp/networkle-reflect-ask-answer.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

const REFLECT_RESPONSE = {
    namespace: 'agent-brain',
    answer: 'Ivan moved his quarterly target to 420 units after the March review. [1]',
    citations: [
        {
            entity_id: 'fact-target',
            entity_name: 'Ivan quarterly target moved to 420 units',
            entity_type: 'fact',
            quote: 'Квартальная цель Ивана выросла до 420 единиц.',
        },
        {
            entity_id: 'note-1',
            entity_name: 'Ivan evaluates risks before speed',
            entity_type: 'note',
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

function jsonResponse(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
    });
}

const reflectCalls: Array<Record<string, unknown>> = [];

describe('networkle entities — reflect ask panel', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        reflectCalls.length = 0;

        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/networkle/api/v1/entities/query')) {
                return Promise.resolve(jsonResponse({ items: [], next_cursor: null, has_more: false }));
            }
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: MEMORY_TYPES, total: 2, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/namespaces/reflect_requested') {
                reflectCalls.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve(REFLECT_RESPONSE);
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };

        bootstrapTestBus({
            factories: [entitiesResource, entitiesListResource, entityTypesResource, entityBulkDeleteOp, entityBulkUpdateOp, namespacesReflectOp],
        });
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
    });

    it('ignores composition and discards a late answer after switching away and back', async () => {
        await setViewport({ width: 320, height: 568 });
        let release!: (value: typeof REFLECT_RESPONSE) => void;
        const reply = new Promise<typeof REFLECT_RESPONSE>(resolve => { release = resolve; });
        const request = platformWs.request;
        let calls = 0;
        platformWs.request = opts => {
            if (opts.type !== 'networkle/namespaces/reflect_requested') return request(opts);
            calls++;
            return reply;
        };
        const panel = await fixture<TestEl>(html`<networkle-reflect-ask namespace="agent-brain"></networkle-reflect-ask>`);
        const root = shadow(panel);
        await waitUntil(() => searchControl(panel));
        const input = searchControl(panel)!;
        const button = qs<HTMLButtonElement>(shadow(qs(root, 'platform-button')), 'button');
        expect(button.disabled).to.be.true;
        input.value = 'Quarterly target';
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => !button.disabled);
        expect(button.getBoundingClientRect().right).to.be.at.most(innerWidth);
        const enter = (isComposing: boolean) => input.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', isComposing, cancelable: true, bubbles: true, composed: true,
        }));
        expect(enter(true)).to.be.true;
        await panel.updateComplete;
        expect(root.querySelector('.ask-thinking')).to.equal(null);
        expect(enter(false)).to.be.false;
        button.click();
        await waitUntil(() => button.getAttribute('aria-busy') === 'true' && calls === 1);
        panel.namespace = 'other';
        await waitUntil(() => input.value === '' && !input.disabled);
        panel.namespace = 'agent-brain';
        await panel.updateComplete;
        const delivered = new Promise<void>(resolve => {
            const stop = getPlatformBus().subscribeType(namespacesReflectOp.events.SUCCEEDED, () => {
                stop();
                resolve();
            });
        });
        release(REFLECT_RESPONSE);
        await delivered;
        await panel.updateComplete;
        expect(calls).to.equal(1);
        expect(root.querySelector('.ask-thinking, .ask-error, .ask-answer, .ask-citation')).to.equal(null);
        expect(input.value).to.equal('');
    });

    it('вопрос в панели возвращает рассуждение с живыми цитатами на сущности графа', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <networkle-entities-page style="display:block;height:100%;"></networkle-entities-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-entities-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('entities page required');

        // Панель «Спросить пространство» видна на ленте конкретного пространства
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('networkle-reflect-ask') instanceof HTMLElement;
        }, 'reflect ask panel rendered', { timeout: 8000 });

        const panel = page.shadowRoot!.querySelector('networkle-reflect-ask') as HTMLElement;
        await waitUntil(() => searchControl(panel), 'reflect input rendered', { timeout: 8000 });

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
        const input = searchControl(panel)!;
        input.value = 'what changed about Ivan targets?';
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        const submitBtn = qs<HTMLButtonElement>(shadow(qs(shadow(panel), 'platform-button')), 'button');
        await waitUntil(() => !submitBtn.disabled);
        submitBtn.click();

        // Ответ с цитатами отрендерился
        await waitUntil(() => {
            const text = panel.shadowRoot?.textContent ?? '';
            return text.includes('quarterly target') && text.includes('420 units');
        }, 'reflect answer rendered', { timeout: 8000 });

        // Строго: вопрос ушёл в op с namespace пространства — никаких подставлений клиента
        expect(reflectCalls).to.have.length(1);
        expect(reflectCalls[0]!.namespace).to.equal('agent-brain');
        expect(String(reflectCalls[0]!.query)).to.include('Ivan');

        const answerText = panel.shadowRoot!.textContent ?? '';
        // Уверенность и слои evidence — человеческие, не технические
        expect(answerText).to.match(/confidence|уверенност/i);
        // Обе цитаты видны именами сущностей — живые ссылки в граф
        expect(answerText).to.include('Ivan quarterly target moved to 420 units');
        expect(answerText).to.include('Ivan evaluates risks before speed');

        expectRecordNavigation(() => qs(shadow(panel), '.ask-citation:first-child').click(), 'entity', 'fact-target');
        expectRecordNavigation(() => qs(shadow(panel), '.ask-citation:last-child').click(), 'note', 'note-1');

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
