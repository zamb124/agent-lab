/**
 * Рождение заметки — нулевой шаг захвата памяти агента: пользователь пишет
 * новую заметку о встрече с клиентом и сохраняет её. Для обычного человека
 * это просто «записать, что было на встрече».
 *
 * Что доказывает тест на уровне wire:
 *   - рождение заметки — это ОБЫЧНОЕ создание сущности графа NetWorkle:
 *     уходит networkle/entities/create_requested с entity_type=note и namespace
 *     банка памяти — никакого memory-only пути записи не существует даже
 *     в самом первом действии пользователя;
 *   - форма — тот же редактор карточки, которым правятся клиенты и сделки.
 */
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import {
    entitiesResource,
    entityUpdateOp,
    entitySearchOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import { noteComposeSlice } from '../../../../apps/networkle/ui/events/resources/note-compose.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '../../../../apps/networkle/ui/components/note-card-view.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/entity-delete-modal.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-note-create-memory.png';
const realRequest = platformWs.request;
const createPayloads: Array<Record<string, unknown>> = [];

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const state = bus.getState() as { i18n?: { bundle?: Record<string, unknown> } };
    const previous = state.i18n?.bundle ?? {};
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

describe('networkle note create — memory capture zero step', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        createPayloads.length = 0;
        platformWs.request = (opts) => {
            const type = opts.type;
            if (type === 'networkle/entities/create_requested') {
                createPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({
                    entity_id: 'note-new-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: (opts.payload as { name?: string }).name ?? '',
                });
            }
            if (type === 'networkle/namespaces/list_requested') {
                return Promise.resolve({
                    items: [
                        { namespace: 'agent-brain', name: 'Agent brain', networkle_settings: { agent_memory_bank: true } },
                    ],
                    total: 1,
                    limit: 100,
                    offset: 0,
                });
            }
            if (type === 'networkle/entities/query_requested') {
                const q = String((opts.payload as { query?: string } | undefined)?.query ?? '');
                if (q.toLowerCase().includes('ivan')) {
                    return Promise.resolve({
                        items: [
                            { entity_id: 'person-ivan', name: 'Ivan Petrov', entity_type: 'person', namespace: 'agent-brain' },
                        ],
                        total: 1,
                        limit: 10,
                        offset: 0,
                    });
                }
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        bootstrapTestBus({
            factories: [
                entitiesResource,
                entityTypesResource,
                namespacesResource,
                entityUpdateOp,
                entitySearchOp,
                attachmentUploadOp,
                attachmentDeleteOp,
                platformFileCreateOp,
                graphViewSlice,
                noteComposeSlice,
            ],
        });
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 950 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
        // Модали порталятся в document.body ВНЕ дерева fixture — переживают
        // cleanup и протекают в кадры следующих тестов (поймано скриншотным
        // ревью: модаль забывания с wiped-стейтом видна в кадре правки).
        // Уносим явно — harness обязан быть честным о своих границах
        for (const modal of Array.from(document.querySelectorAll('networkle-entity-delete-modal'))) {
            modal.remove();
        }
    });

    it('пользователь пишет заметку о встрече — рождение уходит обычным созданием сущности графа', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Форма новой заметки открылась: поле заголовка ждёт слов пользователя
        await waitUntil(() => {
            seedNetworkle();
            return view.shadowRoot!.querySelector('input.title-input') instanceof HTMLInputElement;
        }, 'create form title input rendered', { timeout: 8000 });

        // Кадр пустой формы до ввода — человек видит чистый лист новой заметки
        const boxEmpty = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-create-empty.png',
            x: Math.max(0, boxEmpty.x),
            y: Math.max(0, boxEmpty.y),
            width: Math.min(boxEmpty.width, 1200),
            height: Math.min(boxEmpty.height, 900),
        });

        // Пользователь пишет заголовок заметки словами встречи
        const titleInput = view.shadowRoot!.querySelector('input.title-input');
        if (!(titleInput instanceof HTMLInputElement)) throw new Error('title input required');
        titleInput.value = 'Met Ivan Petrov: quarterly target pressure is growing';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // И тело заметки в markdown-редактор — суть разговора своими словами
        const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
        if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
        await waitUntil(() => editor.shadowRoot?.querySelector('.cm-content') instanceof HTMLElement,
            'editor body rendered', { timeout: 6000 });
        const editorBody = editor.shadowRoot!.querySelector('.cm-content');
        if (!(editorBody instanceof HTMLElement)) throw new Error('editor body required');
        editorBody.textContent = 'He confirmed 430 units as the real internal goal and asked to keep it between us.';
        editorBody.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await new Promise((resolve) => setTimeout(resolve, 300));

        // Кадр заполненной формы перед сохранением
        const box = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.x + box.width, 1400) - Math.max(0, box.x),
            height: Math.min(box.height, 900),
        });

        // Пользователь сохраняет заметку — кнопка с иконкой save в шапке
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Уходит ОБЫЧНАЯ команда создания сущности графа: заметка рождается
        // тем же entities/create, что клиент или сделка — entity_type=note,
        // namespace банка памяти, слова пользователя в name
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(payload.namespace).to.equal('agent-brain');
        expect(payload.name).to.equal('Met Ivan Petrov: quarterly target pressure is growing');
        // Тело заметки тоже уходит в граф словами пользователя — память хранит суть
        expect(String(payload.description)).to.include('430 units as the real internal goal');
    });
    it('пользователь ставит дату и метки памяти — они уходят обычными полями сущности графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: заметка о встрече была вчера — ставлю
        // дату; хочу найти потом по метке — пишу «client-priority». Дата и метки
        // памяти это не memory-only поля: они уезжают в граф теми же note_date
        // и tags, что у любой сущности NetWorkle — временная ось и категоризация
        // бесплатны от единства.
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Пользователь пишет заголовок — как в основном тесте рождения
        await waitUntil(() => {
            seedNetworkle();
            return view.shadowRoot!.querySelector('input.title-input') instanceof HTMLInputElement;
        }, 'create form rendered', { timeout: 8000 });
        const titleInput = view.shadowRoot!.querySelector('input.title-input');
        if (!(titleInput instanceof HTMLInputElement)) throw new Error('title input required');
        titleInput.value = 'Follow-up: quarterly target confirmed';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Пользователь ставит дату памяти — открывает календарь date-поля.
        // Глубокий обход shadow: platform-field → виджет → пикер
        const deepQuery = (root: ParentNode, selector: string): Element | null => {
            const direct = root.querySelector(selector);
            if (direct !== null) return direct;
            for (const el of root.querySelectorAll('*')) {
                if (el instanceof HTMLElement && el.shadowRoot) {
                    const found = deepQuery(el.shadowRoot, selector);
                    if (found !== null) return found;
                }
            }
            return null;
        };
        await waitUntil(() => deepQuery(view.shadowRoot!, '.trigger') instanceof HTMLElement,
            'date trigger rendered', { timeout: 6000 });
        const trigger = deepQuery(view.shadowRoot!, '.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('date trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = deepQuery(view.shadowRoot!, '.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'date calendar opened', { timeout: 4000 });

        // Кадр календаря даты памяти в composer — попап живёт в портале
        // document.body поверх формы, снимать надо полным viewport, иначе
        // кроп компонента отрезает раскрытый календарь
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-date-calendar.png',
            x: 0,
            y: 0,
            width: 1400,
            height: 950,
        });

        // Пользователь кликает день — вчерашняя встреча
        const dayButtons = [...(deepQuery(view.shadowRoot!, '.dp-portal-popup') as HTMLElement)
            .querySelectorAll('button.day-btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement
                && !b.classList.contains('muted'));
        const dayButton = dayButtons[9];
        if (!(dayButton instanceof HTMLButtonElement)) throw new Error('day cell required');
        dayButton.click();
        // выбор применяется — ждём закрытия попапа или смены значения
        await new Promise((resolve) => setTimeout(resolve, 400));

        // Пользователь добавляет метку: печатает слово и жмёт Enter — pill рождается
        await waitUntil(() => deepQuery(view.shadowRoot!, 'tag-input') instanceof HTMLElement,
            'tag input rendered', { timeout: 6000 });
        // input живёт в shadow хоста tag-input — составной селектор границу не пересекает
        const tagHost = deepQuery(view.shadowRoot!, 'tag-input');
        if (!(tagHost instanceof HTMLElement) || !tagHost.shadowRoot) throw new Error('tag input host required');
        const tagInputInner = tagHost.shadowRoot.querySelector('input.tag-input');
        if (!(tagInputInner instanceof HTMLInputElement)) throw new Error('tag input required');
        tagInputInner.value = 'client-priority';
        tagInputInner.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        tagInputInner.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', bubbles: true, composed: true,
        }));
        await new Promise((resolve) => setTimeout(resolve, 300));

        // Кадр формы с датой и меткой перед сохранением
        const box = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-date-tags.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1200),
            height: Math.min(box.height, 900),
        });

        // Сохранение — обычная команда создания сущности графа
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Wire: дата и метки уходят ТЕМИ ЖЕ полями сущности, что у клиента или
        // сделки — note_date и tags в обычном create графа
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(typeof payload.note_date).to.equal('string');
        expect(String(payload.note_date)).to.match(/^\d{4}-\d{2}-\d{2}$/);
        expect(payload.tags).to.deep.equal(['client-priority']);
    });

    it('пользователь связывает память с человеком через @mention — ребро графа рождается в момент написания', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: пишешь «Met @Ivan…» — и память сама
        // предлагает Ивана Петрова из графа. Выбранный человек вшивается в
        // заметку связью: воспоминание рождается уже прикреплённым к тому,
        // о ком оно. Это то, чего нет у плоской памяти: граф растёт рёбрами
        // прямо в момент захвата. mention-поиск — обычный query графа,
        // событие mention-query — публичный контракт редактора; вся цепочка
        // после него — честный путь пользователя кликами.
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        await waitUntil(() => {
            seedNetworkle();
            return view.shadowRoot!.querySelector('platform-markdown-editor') instanceof HTMLElement;
        }, 'editor rendered', { timeout: 8000 });

        // Пользователь напечатал «Met @ivan» — редактор поднял mention-query
        // (его детект — механика редактора, покрытая на уровне компонента)
        const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
        if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
        editor.dispatchEvent(new CustomEvent('mention-query', {
            detail: { query: 'ivan', from: 4, to: 9, rect: null },
            bubbles: true,
            composed: true,
        }));

        // Popover открылся и показал Ивана Петрова человеческим именем —
        // дебаунс 200ms + ответ обычного query графа
        await waitUntil(() => {
            seedNetworkle();
            const rows = view.shadowRoot!.querySelectorAll('.mention-row');
            return rows.length > 0 && (view.shadowRoot!.textContent ?? '').includes('Ivan Petrov');
        }, 'mention popover with Ivan rendered', { timeout: 6000 });

        // Кадр: память предлагает связать заметку с человеком из графа
        const boxPop = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-mention-popover.png',
            x: Math.max(0, boxPop.x),
            y: Math.max(0, boxPop.y),
            width: Math.min(boxPop.width, 1200),
            height: Math.min(boxPop.height, 900),
        });

        // Пользователь выбирает Ивана — mention вшивается в текст связью
        const row = view.shadowRoot!.querySelector('.mention-row');
        if (!(row instanceof HTMLButtonElement)) throw new Error('mention row required');
        row.click();
        await new Promise((resolve) => setTimeout(resolve, 300));

        // Заголовок — чтобы форма валидно сохранилась
        const titleInput = view.shadowRoot!.querySelector('input.title-input');
        if (!(titleInput instanceof HTMLInputElement)) throw new Error('title input required');
        titleInput.value = 'Met Ivan: target confirmed';
        titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

        // Сохранение — обычная команда создания сущности графа
        const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
            .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
        if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
        saveButton.click();

        // Wire: ребро память→человек уходит обычным полем mentioned_entity_ids
        // в том же create графа — граф растёт рёбрами при захвате
        await waitUntil(() => createPayloads.length > 0, 'create command emitted', { timeout: 6000 });
        const payload = createPayloads[0];
        if (payload === undefined) throw new Error('create payload required');
        expect(payload.entity_type).to.equal('note');
        expect(payload.mentioned_entity_ids).to.deep.equal(['person-ivan']);
        expect(String(payload.description)).to.include('@[Ivan Petrov](person-ivan)');
    });

    it('чтение памяти связанно: mention в тексте заметки — живой чип, ведущий к человеку графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: перечитываешь заметку — и имя Ивана
        // в ней не мёртвый текст, а живая ссылка. Нажал — и ты в карточке
        // человека со всем, что память знает о нём. Память читается как граф:
        // из воспоминания — в сущность, из сущности — в другое воспоминание.
        // Петля mentions замкнута: захват пишет ребро, чтение ходит по нему.
        const NOTE_WITH_MENTION = {
            entity_id: 'note-mention-1',
            entity_type: 'note',
            namespace: 'agent-brain',
            name: 'Met Ivan: target confirmed',
            description: 'Met @[Ivan Petrov](person-ivan) after the meeting: he confirmed 430 units as the real target.',
            note_date: '2026-01-01',
            tags: [],
        };
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);max-width:860px;">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="view"
                    .note=${NOTE_WITH_MENTION}
                ></networkle-note-card-view>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Имя Ивана в тексте — живой чип, а не буквы: память знает, о ком она
        await waitUntil(() => {
            seedNetworkle();
            const chip = view.shadowRoot!.querySelector('.mention-chip');
            return chip instanceof HTMLElement && (chip.textContent ?? '').includes('Ivan Petrov');
        }, 'mention chip rendered in view', { timeout: 8000 });

        // Кадр чтения: связанная память — чип человека внутри текста заметки
        const box = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-view-mention.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1200),
            height: Math.min(box.height, 900),
        });

        // Пользователь жмёт чип — уходит событие открытия сущности графа:
        // из воспоминания прямо в карточку человека
        const openEvents: Array<Record<string, unknown>> = [];
        view.addEventListener('entity-open', (e) => {
            openEvents.push((e as CustomEvent).detail as Record<string, unknown>);
        });
        const chip = view.shadowRoot!.querySelector('.mention-chip');
        if (!(chip instanceof HTMLElement)) throw new Error('mention chip required');
        chip.click();

        await waitUntil(() => openEvents.length > 0, 'entity open emitted', { timeout: 4000 });
        const detail = openEvents[0];
        if (detail === undefined) throw new Error('open detail required');
        expect(detail.entityId).to.equal('person-ivan');
    });

    it('AI-рефлексия заметки: память рассказывает себя человеческим языком и ссылается на граф', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: открываешь заметку, а система уже
        // прочитала её за тебя — короткая сводка человеческим языком: что
        // главное в этой памяти. Имена в сводке живые — нажал, и ты в карточке
        // человека. Рефлексия хранится не в боковом memory-хранилище, а в
        // ОБЫЧНЫХ атрибутах сущности графа: ai_summary, ai_summary_entities —
        // те же attributes, что несут любое поле клиента или сделки.
        const NOTE_WITH_SUMMARY = {
            entity_id: 'note-summary-1',
            entity_type: 'note',
            namespace: 'agent-brain',
            name: 'Met Ivan: target confirmed',
            description: 'Met @[Ivan Petrov](person-ivan) after the meeting: he confirmed 430 units as the real target.',
            note_date: '2026-01-01',
            tags: [],
            attributes: {
                ai_summary: 'Ivan confirmed the real quarterly target of 430 units. Pressure on him is growing — a follow-up meeting matters.',
                ai_summary_generated_at: '2026-01-01T12:00:00Z',
                ai_summary_entities: ['Ivan Petrov'],
            },
        };
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);max-width:860px;">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="view"
                    .note=${NOTE_WITH_SUMMARY}
                ></networkle-note-card-view>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Сводка читается человеческим языком из атрибутов сущности
        await waitUntil(() => {
            seedNetworkle();
            const panel = view.shadowRoot!.querySelector('.summary-card');
            return panel instanceof HTMLElement && (panel.textContent ?? '').includes('430 units');
        }, 'ai summary rendered from entity attributes', { timeout: 8000 });

        const panel = view.shadowRoot!.querySelector('.summary-card');
        if (!(panel instanceof HTMLElement)) throw new Error('summary panel required');
        // Честный штамп времени — память не притворяется свежей
        expect(panel.textContent ?? '').to.include('Generated');

        // Кнопка пересборки живая: пользователь просит рефлексию заново —
        // уходит событие refresh-summary родителю (анализ сам покрыт wire'ом
        // networkle/notes/analyze в daily-notes спеке — та же команда)
        const refreshEvents: number[] = [];
        view.addEventListener('refresh-summary', () => refreshEvents.push(1));
        const refreshBtn = panel.querySelector('button.round-btn');
        if (!(refreshBtn instanceof HTMLButtonElement)) throw new Error('refresh button required');
        expect(refreshBtn.disabled).to.equal(false);
        refreshBtn.click();
        expect(refreshEvents.length).to.equal(1);

        // Кадр рефлексии: память рассказывает себя
        const box = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-note-ai-summary.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1200),
            height: Math.min(box.height, 900),
        });
    });

    it('забывание: пользователь стирает память — обычным удалением сущности графа, с человеческим подтверждением', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: воспоминание устарело или было записано
        // ошибочно — память должна уметь забывать. Жмёшь корзину, система
        // спрашивает по-человечески, показывая ЧТО именно будет забыто (имя
        // заметки, её тип), — и только после явного «Delete» память стирается.
        // На wire: та же команда networkle/entities/remove_requested, которой удаляют
        // клиента или сделку, — забывание не memory-only операция, а обычное
        // удаление сущности графа. Плюс подтверждение деструктивное по дизайну:
        // кнопка btn-danger — забывание необратимо, и интерфейс честно краснеет.
        const removePayloads: Array<Record<string, unknown>> = [];
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/remove_requested') {
                removePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ entity_id: 'note-forget-1', deleted: true });
            }
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve({
                    entity_id: 'note-forget-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: 'Outdated note: old pricing from the spring meeting',
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;

        try {
            seedNetworkle();
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
                kind: 'networkle.entity_delete',
                props: { entityId: 'note-forget-1', redirectRoute: 'notes', skipEnterMotion: true },
            });
            await elementUpdated(stack);
            await waitUntil(() => !!document.querySelector('networkle-entity-delete-modal'), 'delete modal opened');
            const modal = document.querySelector('networkle-entity-delete-modal');
            if (!(modal instanceof HTMLElement) || !modal.shadowRoot) throw new Error('delete modal required');

            // Система показывает ЧТО будет забыто — человеческое имя заметки,
            // а не голый идентификатор: решение осознанное
            await waitUntil(() => {
                seedNetworkle();
                return (modal.shadowRoot!.textContent ?? '').includes('Outdated note');
            }, 'entity human name in confirmation', { timeout: 8000 });

            const bodyText = modal.shadowRoot!.textContent ?? '';
            expect(bodyText).to.include('note');

            // Кадр забывания: деструктивное подтверждение с человеческим контекстом
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-memory-forget-confirm.png',
                x: 0,
                y: 0,
                width: 1200,
                height: 800,
            });

            // Пользователь подтверждает — память стирается обычной командой графа
            const confirmBtn = modal.shadowRoot!.querySelector('button.btn-danger');
            if (!(confirmBtn instanceof HTMLButtonElement)) throw new Error('danger confirm required');
            expect(confirmBtn.disabled).to.equal(false);
            confirmBtn.click();

            await waitUntil(() => removePayloads.length > 0, 'remove wire sent', { timeout: 4000 });
            const wire = removePayloads[0];
            if (wire === undefined) throw new Error('remove payload required');
            expect(wire.entity_id).to.equal('note-forget-1');
            await waitUntil(() => !modal.isConnected, 'confirmation closed after deletion');
        } finally {
            platformWs.request = baseRequest;
        }
    });

    it('исправление памяти: пользователь правит воспоминание — обычным update сущности графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: перечитал заметку — и понял, что число
        // записано неверно. Память, которую нельзя исправить, — не память, а
        // приговор. Открываешь на редактирование, правишь слова, сохраняешь.
        // На wire: та же команда networkle/entities/update_requested, которой правят
        // телефон клиента или сумму сделки — entity_id заметки и новые слова.
        // Исправление памяти не memory-only операция, а обычный update графа.
        const updatePayloads: Array<Record<string, unknown>> = [];
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/update_requested') {
                updatePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ entity_id: 'note-edit-1' });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;

        try {
            const EXISTING = {
                entity_id: 'note-edit-1',
                entity_type: 'note',
                namespace: 'agent-brain',
                name: 'Met Ivan: target confirmed',
                description: 'He confirmed 430 units.',
                note_date: '2026-01-01',
                tags: [],
            };
            const stage = await fixture<TestEl>(html`
                <div style="height:100%;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view
                        style="display:block;height:100%;"
                        mode="edit"
                        .note=${EXISTING}
                    ></networkle-note-card-view>
                </div>
            `);
            void stage;
            seedNetworkle();
            seedCompanyNamespaceSelection('c-test', 'agent-brain');

            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

            // Форма открылась с УЖЕ записанными словами памяти — правим, не переписывая с нуля
            const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
            if (!(editor instanceof HTMLElement)) throw new Error('markdown editor required');
            await waitUntil(() => editor.shadowRoot?.querySelector('.cm-content') instanceof HTMLElement,
                'editor body rendered', { timeout: 6000 });

            // Пользователь исправляет число — переписывает тело своими словами
            const editorBody = editor.shadowRoot!.querySelector('.cm-content');
            if (!(editorBody instanceof HTMLElement)) throw new Error('editor body required');
            editorBody.textContent = 'He confirmed 530 units, not 430 — corrected after checking the document.';
            editorBody.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            await new Promise((resolve) => setTimeout(resolve, 300));

            // Кадр правки: память в момент исправления
            const box = view.getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-note-edit-correction.png',
                x: Math.max(0, box.x),
                y: Math.max(0, box.y),
                width: Math.min(box.width, 1200),
                height: Math.min(box.height, 900),
            });

            // Сохраняем — той же кнопкой save
            const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
            if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save button required');
            saveButton.click();

            // Wire: обычный update графа — entity_id заметки и исправленные слова
            await waitUntil(() => updatePayloads.length > 0, 'update command emitted', { timeout: 6000 });
            const payload = updatePayloads[0];
            if (payload === undefined) throw new Error('update payload required');
            expect(payload.entity_id).to.equal('note-edit-1');
            expect(String(payload.description)).to.include('530 units');
            // Никакого entity_type/namespace в update — сущность уже есть, правится содержимое
        } finally {
            platformWs.request = realReq;
        }
    });




    it('сбой сохранения честен: слова пользователя не теряются, система говорит о проблеме', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: написал заметку, сохранил — а сеть
        // отвалилась. Если слова пропали — доверие мертво. Форма показывает
        // сообщение о сбое (composer берёт message FAILED-исхода транспорта),
        // а написанное остаётся в полях — можно сохранить ещё раз.
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string }) => {
            if (opts.type === 'networkle/entities/create_requested') {
                return new Promise((_res, reject) => {
                    setTimeout(() => reject(new WsTransportError('Could not save the note', 'unavailable')), 300);
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;
        try {
            await fixture<TestEl>(html`
                <div style="height:100%;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view style="display:block;height:100%;" mode="edit"
                        .note=${null} defaultNamespace="agent-brain"></networkle-note-card-view>
                </div>`);
            seedNetworkle();
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('view required');
            await waitUntil(() => view.shadowRoot!.querySelector('input.title-input') instanceof HTMLInputElement,
                'title ready', { timeout: 6000 });
            const titleInput = view.shadowRoot!.querySelector('input.title-input');
            if (!(titleInput instanceof HTMLInputElement)) throw new Error('title required');
            titleInput.value = 'Met Ivan: fragile but important';
            titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            const saveButton = [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);
            if (!(saveButton instanceof HTMLButtonElement)) throw new Error('save required');
            saveButton.click();
            await waitUntil(() => {
                seedNetworkle();
                return (view.shadowRoot!.textContent ?? '').includes('Could not save the note');
            }, 'honest failure message', { timeout: 9000 });
            expect(titleInput.value).to.equal('Met Ivan: fragile but important');
            const box = view.getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-note-save-failure.png',
                x: Math.max(0, box.x), y: Math.max(0, box.y),
                width: Math.min(box.width, 1200), height: Math.min(box.height, 900),
            });
        } finally {
            platformWs.request = realReq;
        }
    });

    it('восстановление после сбоя: сеть ожила — второй клик сохраняет память без потери слов', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: сохранил — сбой — но слова на месте.
        // Что дальше? Жмёшь ещё раз — и на этот раз память рождается. Дуга
        // восстановления замкнута: сбой не тупик, а пауза. Mock честно
        // эмулирует ожившую сеть: первый вызов рвётся, второй проходит.
        let createAttempts = 0;
        const createPayloads: Array<Record<string, unknown>> = [];
        const realReq = platformWs.request;
        const baseRequest = platformWs.request;
        platformWs.request = ((opts: { type: string; payload?: unknown }) => {
            if (opts.type === 'networkle/entities/create_requested') {
                createAttempts += 1;
                createPayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                if (createAttempts === 1) {
                    return new Promise((_res, reject) => {
                        setTimeout(() => reject(new WsTransportError('Could not save the note', 'unavailable')), 200);
                    });
                }
                return Promise.resolve({
                    entity_id: 'note-retry-1',
                    entity_type: 'note',
                    namespace: 'agent-brain',
                    name: ((opts.payload ?? {}) as Record<string, unknown>).name,
                });
            }
            return baseRequest(opts as never);
        }) as typeof platformWs.request;
        try {
            await fixture<TestEl>(html`
                <div style="height:100%;padding:var(--space-4);max-width:860px;">
                    <networkle-note-card-view style="display:block;height:100%;" mode="edit"
                        .note=${null} defaultNamespace="agent-brain"></networkle-note-card-view>
                </div>`);
            seedNetworkle();
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const view = document.querySelector('networkle-note-card-view');
            if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('view required');
            await waitUntil(() => view.shadowRoot!.querySelector('input.title-input') instanceof HTMLInputElement,
                'title ready', { timeout: 6000 });
            const titleInput = view.shadowRoot!.querySelector('input.title-input');
            if (!(titleInput instanceof HTMLInputElement)) throw new Error('title required');
            titleInput.value = 'Met Ivan: fragile but important';
            titleInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            const saveButton = () => [...view.shadowRoot!.querySelectorAll('button.pill-btn')]
                .find((b) => b instanceof HTMLButtonElement && b.querySelector('platform-icon[name="save"]') !== null);

            // Первый клик — сеть мертва, честный баннер
            const first = saveButton();
            if (!(first instanceof HTMLButtonElement)) throw new Error('save required');
            first.click();
            await waitUntil(() => {
                seedNetworkle();
                return (view.shadowRoot!.textContent ?? '').includes('Could not save the note');
            }, 'failure visible', { timeout: 9000 });

            // Сеть ожила — пользователь жмёт ещё раз, ничего не переписывая
            const second = saveButton();
            if (!(second instanceof HTMLButtonElement)) throw new Error('save required');
            second.click();
            await waitUntil(() => createAttempts >= 2, 'retry attempted', { timeout: 6000 });

            // Второй уходящий wire несёт ТЕ ЖЕ слова — ничего не потеряно между кликами
            const retryPayload = createPayloads[1];
            if (retryPayload === undefined) throw new Error('retry payload required');
            expect(retryPayload.name).to.equal('Met Ivan: fragile but important');
            expect(retryPayload.entity_type).to.equal('note');
            expect(retryPayload.namespace).to.equal('agent-brain');

            // Кадр восстановления: память спасена вторым кликом
            const box = view.getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-note-retry-success.png',
                x: Math.max(0, box.x), y: Math.max(0, box.y),
                width: Math.min(box.width, 1200), height: Math.min(box.height, 900),
            });
        } finally {
            platformWs.request = realReq;
        }
    });


});
