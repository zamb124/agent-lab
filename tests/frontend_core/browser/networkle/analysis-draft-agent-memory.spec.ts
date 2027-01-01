/**
 * Черновик AI-анализа заметки в банке памяти — рождение памяти из слов пользователя.
 *
 * Глазами обычного пользователя: после разговора с клиентом пользователь
 * записал заметку в пространство памяти — как пишет любую заметку в любое
 * рабочее пространство. Платформа разобрала текст и предлагает черновик:
 * из слов пользователя родились факт, наблюдение и ментальная модель — с
 * человеческими именами, типами и связью «подтверждает». Пользователь видит
 * будущую память до её сохранения и управляет ей: принять, поправить, отсеять.
 * Никакого отдельного «ввода памяти» не существует — та же заметка, тот же
 * конвейер анализа NetWorkle, что в любом пространстве.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { expectModalActions } from '../helpers/control-geometry.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { entitiesResource } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { tasksResource } from '../../../../apps/networkle/ui/events/resources/tasks.resource.js';
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import {
    noteAnalysisDraftDiscardOp,
    noteAnalysisDraftRepairOp,
    noteAnalysisDraftSaveOp,
    noteAnalysisErrorDismissOp,
    noteAnalyzeStartOp,
} from '../../../../apps/networkle/ui/events/resources/notes.resource.js';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/ai-analysis-modal.js';
import { qs, shadow, ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-analysis-draft-agent-memory.png';
const NOTE_ID = 'note-memory-capture';

const NOTE = {
    entity_id: NOTE_ID,
    name: 'Звонок с Иваном',
    namespace: 'agent-brain',
    entity_type: 'note',
    description: 'Иван рассказал, как готовится к квартальному отчёту.',
    attributes: {
        ai_analysis_draft: {
            draft_version: 1,
            note: {
                draft_entity_id: 'draft-note',
                description:
                    'Иван просит присылать квартальный отчёт заранее, в четверг вечером. ' +
                    'Начинает подготовку всегда с раздела рисков — так он делал и в прошлом, ' +
                    'и в позапрошлом квартале. К цифрам выручки относится скептически, ' +
                    'перепроверяет их по первичным документам.',
            },
            entities: [
                {
                    draft_entity_id: 'draft-fact',
                    entity_type: 'fact',
                    name: 'Иван просит квартальный отчёт в четверг вечером',
                    attributes: {},
                },
                {
                    draft_entity_id: 'draft-observation',
                    entity_type: 'observation',
                    name: 'Иван начинает подготовку с раздела рисков',
                    attributes: { confidence: 0.86 },
                },
                {
                    draft_entity_id: 'draft-model',
                    entity_type: 'mental_model',
                    name: 'Как Иван проверяет цифры',
                    attributes: {
                        question: 'Как Иван относится к цифрам выручки в отчётах?',
                        answer: 'Скептически: перепроверяет по первичным документам, не доверяет сводным.',
                    },
                },
            ],
            relationships: [
                {
                    draft_relationship_id: 'draft-rel-supports',
                    source_draft_entity_id: 'draft-observation',
                    target_draft_entity_id: 'draft-fact',
                    relationship_type: 'supports',
                    weight: 1,
                },
            ],
        },
    },
};

const ENTITY_TYPES = [
    { namespace: 'agent-brain', type_id: 'fact', name: 'Fact', list_entity_type: 'fact', icon: 'pin', color: '#4ade80' },
    { namespace: 'agent-brain', type_id: 'observation', name: 'Observation', list_entity_type: 'observation', icon: 'sparkle', color: '#fbbf24' },
    {
        namespace: 'agent-brain',
        type_id: 'mental_model',
        name: 'Mental model',
        list_entity_type: 'mental_model',
        icon: 'book-open',
        color: '#2563eb',
        required_fields: { question: { type: 'text', label: 'Вопрос' } },
        optional_fields: { answer: { type: 'text', label: 'Ответ' } },
    },
    { namespace: 'agent-brain', type_id: 'note', name: 'Note', list_entity_type: 'note', icon: 'file-text', color: '#9ca3af' },
];

const REL_TYPES = [
    { namespace: 'agent-brain', type_id: 'supports', name: 'Supports' },
    { namespace: 'agent-brain', type_id: 'supersedes', name: 'Supersedes' },
    { namespace: 'agent-brain', type_id: 'derived_from', name: 'Derived from' },
];

const FACTORIES = [
    entitiesResource,
    entityTypesResource,
    relationshipTypesResource,
    tasksResource,
    noteAnalysisDraftSaveOp,
    noteAnalysisDraftDiscardOp,
    noteAnalysisErrorDismissOp,
    noteAnalysisDraftRepairOp,
    noteAnalyzeStartOp,
];

const realRequest = platformWs.request;

function seedNetworkleTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

function modalRoot(): TestEl {
    const modal = document.querySelector('networkle-ai-analysis-modal');
    if (!(modal instanceof HTMLElement)) {
        throw new Error('analysis modal required');
    }
    return modal as TestEl;
}

const analyzePayloads: Array<Record<string, unknown>> = [];

describe('networkle analysis draft — memory birth from a note', function () {
    this.timeout(20_000);
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve(NOTE);
            }
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: ENTITY_TYPES, total: ENTITY_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/relationship_types/list_requested') {
                return Promise.resolve({ items: REL_TYPES, total: REL_TYPES.length, limit: 200, offset: 0 });
            }
            if (opts.type === 'networkle/notes/analyze_requested') {
                analyzePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ task_id: 'task-apply-1', status: 'queued' });
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        analyzePayloads.length = 0;
        bootstrapTestBus({ factories: FACTORIES });
        seedNetworkleTranslations();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 1400 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('networkle-ai-analysis-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('из заметки рождаются факт, наблюдение и ментальная модель с человеческими именами и связями', async function () {
        this.timeout(15_000);
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.ai_analysis',
            props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);

        const rowNames = () =>
            [...shadow(modalRoot()).querySelectorAll('.item-row .name')]
                .map((node) => node.textContent ?? '');

        await waitUntil(() => {
            return rowNames().some((value) => value.includes('Иван начинает подготовку с раздела рисков'));
        }, 'memory entities rendered in the draft', { timeout: 6000 });
        seedNetworkleTranslations();

        expectModalActions(shadow(modalRoot()), 1);
        // Память рождается человеческими именами, не машинными id
        const names = rowNames();
        expect(names.some((value) => value.includes('Иван просит квартальный отчёт в четверг вечером'))).to.equal(true);
        expect(names.some((value) => value.includes('Иван начинает подготовку с раздела рисков'))).to.equal(true);
        expect(names.some((value) => value.includes('Как Иван проверяет цифры'))).to.equal(true);

        // Раскрываем строку ментальной модели: вопрос и ответ словами клиента —
        // структурное превосходство над плоскими opinions
        const modelRow = [...shadow(modalRoot()).querySelectorAll('.item-row')]
            .find((row) => row.textContent?.includes('Как Иван проверяет цифры'));
        if (!(modelRow instanceof HTMLElement)) throw new Error('mental model row required');
        const expandButton = [...modelRow.querySelectorAll('button.icon-btn')]
            .find((button) => button.querySelector('platform-icon')?.getAttribute('name') === 'chevron-down');
        if (!(expandButton instanceof HTMLButtonElement)) throw new Error('attrs expand button required');
        expandButton.click();
        await elementUpdated(modalRoot());
        seedNetworkleTranslations();
        await waitUntil(() => {
            return modelRow.querySelector('.attr-fields-editor platform-field') instanceof HTMLElement;
        }, 'mental model attribute fields visible after expand', { timeout: 4000 });

        // Ментальная модель несёт вопрос и ответ словами клиента — значения живут
        // в свойствах platform-field, не в textContent (shadow DOM полей)
        const fieldValues = [...modelRow.querySelectorAll('.attr-fields-editor platform-field')]
            .map((field) => (field as unknown as { value: unknown }).value)
            .filter((value) => typeof value === 'string');
        expect(fieldValues.some((value) => (value as string).includes('Как Иван относится к цифрам выручки'))).to.equal(true);
        expect(fieldValues.some((value) => (value as string).includes('Скептически: перепроверяет по первичным документам'))).to.equal(true);

        const panel = qs(shadow(modalRoot()), '.modal');
        const box = panel.getBoundingClientRect();
        if (box.width < 200 || box.height < 200) {
            throw new Error('analysis modal has no panel');
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: Math.min(box.height, 1330),
        });
    });
    it('Apply запускает рождение сущностей памяти обычной командой анализа — петля заметка → граф замыкается', async function () {
        this.timeout(15_000);
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.ai_analysis',
            props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);

        // Черновик загрузился — пользователь видит будущие сущности памяти
        await waitUntil(() => {
            return [...shadow(modalRoot()).querySelectorAll('.item-row .name')]
                .some((node) => (node.textContent ?? '').includes('Как Иван проверяет цифры'));
        }, 'draft rendered before apply', { timeout: 6000 });
        // Повторный seed после асинхронных догрузок локали — редьюсер заменяет
        // бандл целиком, поздние LOADED затирают ранний seed (канон harness)
        seedNetworkleTranslations();
        await waitUntil(() => {
            return [...shadow(modalRoot()).querySelectorAll('button')]
                .some((node) => (node.textContent ?? '').trim() === 'Apply');
        }, 'apply button translated', { timeout: 6000 });

        // Пользователь нажимает Apply — главное действие HITL-черновика
        const applyButton = [...shadow(modalRoot()).querySelectorAll('button.btn-primary')]
            .find((button) => button instanceof HTMLButtonElement && !button.disabled);
        if (!(applyButton instanceof HTMLButtonElement)) throw new Error('apply button required');
        applyButton.click();

        // Уходит ОБЫЧНАЯ команда анализа в режиме apply — backend создаст сущности
        // в графе NetWorkle штатно, никакого memory-only пути записи не существует
        await waitUntil(() => analyzePayloads.length > 0, 'analyze apply command emitted', { timeout: 6000 });
        const applyPayload = analyzePayloads[0];
        if (applyPayload === undefined) throw new Error('apply payload required');
        expect(applyPayload.note_id).to.equal(NOTE_ID);
        expect(applyPayload.mode).to.equal('apply');

        // Кадр после клика — пользователь видит реакцию модала на запуск применения
        seedNetworkleTranslations();
        await elementUpdated(modalRoot());
        await new Promise((resolve) => setTimeout(resolve, 300));
        const box = modalRoot().getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-analysis-draft-apply.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1200),
            height: Math.min(box.height, 1250),
        });
    });

});
