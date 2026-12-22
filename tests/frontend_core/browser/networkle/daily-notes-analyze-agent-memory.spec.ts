/**
 * Daily notes — точка входа захвата памяти агента: пользователь читает свою
 * заметку о встрече с клиентом и нажимает кнопку AI-анализа на карточке
 * заметки. Для обычного пользователя это выглядит как «разобрать заметку».
 *
 * Что доказывает тест на уровне wire:
 *   - заметки лежат в том же графе NetWorkle — список грузится обычным
 *     networkle/entities/query_requested, заметка сама сущность с entity_id;
 *   - клик анализа запускает ОБЫЧНУЮ команду networkle/notes/analyze_requested с
 *     note_id — единый конвейер, никакого memory-only контура захвата;
 *   - поверх открывается HITL-модаль ai-analysis (её жизнь покрыта в
 *     analysis-draft-agent-memory.spec.ts) — петля от слов к графу неразрывна.
 */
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
    noteLatestRangeOp,
    noteSearchOp,
    noteAnalyzeStartOp,
    entityCardsBulkOp,
    notesListResource,
} from '../../../../apps/networkle/ui/events/resources/notes.resource.js';
import {
    entitiesResource,
    entityUpdateOp,
    entitySearchOp,
} from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { namespacesResource } from '../../../../apps/networkle/ui/events/resources/namespaces.resource.js';
import {
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../../../../apps/networkle/ui/events/resources/attachments.resource.js';
import { graphViewSlice } from '../../../../apps/networkle/ui/events/resources/graph-view.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { dailySummaryOp, periodSummaryOp } from '../../../../apps/networkle/ui/events/resources/summaries.resource.js';
import {
    tasksResource,
    taskDailySummaryStartOp,
    taskPeriodSummaryStartOp,
} from '../../../../apps/networkle/ui/events/resources/tasks.resource.js';
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { dailyNotesUiSlice } from '../../../../apps/networkle/ui/events/resources/daily-notes-ui.resource.js';
import { noteComposeSlice } from '../../../../apps/networkle/ui/events/resources/note-compose.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/daily-notes-page.js';
import '../../../../apps/networkle/ui/components/note-card-view.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-daily-notes-analyze-memory.png';
const realRequest = platformWs.request;
const realFetch = window.fetch;

function jsonResponse(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
    });
}
const analyzePayloads: Array<Record<string, unknown>> = [];
const feedBodies: Array<Record<string, unknown>> = [];
const periodSummaryPayloads: Array<Record<string, unknown>> = [];

// Пустой банк памяти: тест первого запуска включает, остальные живут с данными
let emptyBank = false;

const NOTE = {
    entity_id: 'note-meeting-1',
    entity_type: 'note',
    namespace: 'agent-brain',
    name: 'Met Ivan Petrov: quarterly target pressure is growing, he confirmed 430 units as the real internal goal.',
    created_at: '2026-01-01T09:30:00Z',
    updated_at: '2026-01-01T09:30:00Z',
    user_id: 'u-1',
};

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

describe('networkle daily notes analyze entry point', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        emptyBank = false;
        analyzePayloads.length = 0;
        feedBodies.length = 0;
        periodSummaryPayloads.length = 0;
        // HTTP cursor-лента заметок: POST /networkle/api/v1/entities/query — заметки
        // лежат в том же графе NetWorkle, лента ходит REST-зеркалом той же команды
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/networkle/api/v1/entities/query')) {
                try {
                    feedBodies.push(JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>);
                } catch {
                    feedBodies.push({});
                }
                return Promise.resolve(
                    jsonResponse({ items: emptyBank ? [] : [NOTE], next_cursor: null, has_more: false }),
                );
            }
            // Всё не-API — настоящее: SVG-иконки, i18n, ассеты грузятся реальные
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            const type = opts.type;
            if (type === 'networkle/entities/query_requested') {
                return Promise.resolve({
                    items: emptyBank ? [] : [NOTE],
                    total: emptyBank ? 0 : 1,
                    limit: 50,
                    offset: 0,
                    cursor: null,
                });
            }
            if (type === 'networkle/entities/cards_bulk_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            if (type === 'networkle/entities/period_summary_requested') {
                const p = (opts.payload ?? {}) as Record<string, unknown>;
                periodSummaryPayloads.push(p);
                // Честная эмуляция платформы: рефлексия — тяжёлая задача, команда
                // лишь принимается, а результат приезжает PUSH'ем
                // networkle/period_summary/updated — как настоящий конвейер событий
                // Пустой банк памяти: сводить нечего — рефлексия молчит, панель
                // честно остаётся в исходном состоянии (как реальный сервер на
                // периоде без единой заметки)
                if (!emptyBank) {
                    setTimeout(() => {
                        getPlatformBus().dispatch('networkle/period_summary/updated' as never, {
                            date_from: p.date_from,
                            date_to: p.date_to,
                            namespace: p.namespace,
                            state: {
                                summary: 'Ivan Petrov confirmed 430 units as the real quarterly target. Pressure on him is growing.',
                                entities: ['Ivan Petrov'],
                                entity_links: [],
                                generated_at: '2026-01-01T12:00:00Z',
                            },
                        }, { source: 'system' });
                    }, 60);
                }
                return Promise.resolve({ status: 'accepted' });
            }
            if (type === 'networkle/notes/analyze_requested') {
                analyzePayloads.push((opts.payload ?? {}) as Record<string, unknown>);
                return Promise.resolve({ task_id: 'task-analyze-1', note_id: 'note-meeting-1' });
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        bootstrapTestBus({
            factories: [
                noteLatestRangeOp,
                noteSearchOp,
                noteAnalyzeStartOp,
                entityCardsBulkOp,
                dailySummaryOp,
                periodSummaryOp,
                tasksResource,
                taskDailySummaryStartOp,
                taskPeriodSummaryStartOp,
                entityTypesResource,
                dailyNotesUiSlice,
                noteComposeSlice,
                notesListResource,
                entitiesResource,
                namespacesResource,
                entityUpdateOp,
                entitySearchOp,
                attachmentUploadOp,
                attachmentDeleteOp,
                platformFileCreateOp,
                graphViewSlice,
            ],
        });
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        await ensureTokensLoaded();
        await setViewport({ width: 1500, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('пользователь запускает AI-анализ заметки — захват памяти уходит штатной командой', async function () {
        this.timeout(15_000);
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
            </div>
        `);
        void stage;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');

        const page = document.querySelector('networkle-daily-notes-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('daily notes page required');

        // Пользователь видит свою заметку словами встречи — не id, не сырые ключи
        await waitUntil(() => {
            seedNetworkle();
            const deepText = (root: ParentNode): string => {
                let t = root.textContent ?? '';
                for (const el of root.querySelectorAll('*')) {
                    if (el instanceof HTMLElement && el.shadowRoot) t += ' ' + deepText(el.shadowRoot);
                }
                return t;
            };
            return deepText(page.shadowRoot!).includes('quarterly target pressure is growing');
        }, 'note card rendered with user words', { timeout: 8000 });

        // Кадр точки входа: список заметок с кнопкой анализа на карточке
        const box = page.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1500),
            height: Math.min(box.height, 900),
        });

        // Пользователь нажимает «разобрать заметку» на карточке
        await waitUntil(() => page.shadowRoot!.querySelector('.analyze-btn') instanceof HTMLButtonElement,
            'analyze button rendered', { timeout: 6000 });
        const analyzeButton = page.shadowRoot!.querySelector('.analyze-btn');
        if (!(analyzeButton instanceof HTMLButtonElement)) throw new Error('analyze button required');
        analyzeButton.click();

        // Уходит ОБЫЧНАЯ команда анализа заметки — голова конвейера памяти
        await waitUntil(() => analyzePayloads.length > 0, 'analyze command emitted', { timeout: 6000 });
        const payload = analyzePayloads[0];
        if (payload === undefined) throw new Error('analyze payload required');
        expect(payload.note_id).to.equal('note-meeting-1');
    });
    it('пользователь листает захват памяти по времени — диапазон дат уходит обычными фильтрами графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: «покажи заметки за ту неделю» —
        // кликает в поле даты, выбирает начало и конец периода в календаре,
        // лента перечитывается. Навигация памяти по времени это не
        // memory-only механизм: в запрос графа уходят обычные фильтры
        // note_date >= / <= — те же операторы, что у фильтров клиентов.
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('networkle-daily-notes-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('daily notes page required');

        // Лента загрузилась — заметка видна
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('Met Ivan Petrov');
        }, 'note feed rendered', { timeout: 6000 });
        const initialFeedCalls = feedBodies.length;
        expect(initialFeedCalls).to.be.greaterThan(0);

        // Пользователь кликает в поле даты — календарь раскрывается
        const picker = page.shadowRoot!.querySelector('platform-date-picker.date-input');
        if (!(picker instanceof HTMLElement) || !picker.shadowRoot) throw new Error('date picker required');
        const trigger = picker.shadowRoot.querySelector('.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('picker trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = picker.shadowRoot!.querySelector('.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'calendar popup opened', { timeout: 4000 });

        // Кадр календаря в РЕАЛЬНОЙ поверхности захвата — не изолированный
        // компонент, а поле в тулбаре ленты заметок
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-daily-notes-calendar.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 900,
        });

        // Месяц и год из шапки календаря — строим ожидаемые ISO-даты выбора
        const monthLabel = (picker.shadowRoot.querySelector('.month-label')?.textContent ?? '').trim();
        const monthMatch = monthLabel.match(/^(\w+) (\d{4})$/);
        if (monthMatch === null) throw new Error(`month label unreadable: ${monthLabel}`);
        const monthIndex = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
            'August', 'September', 'October', 'November', 'December'].indexOf(monthMatch[1] ?? '');
        if (monthIndex < 0) throw new Error(`month unknown: ${monthLabel}`);
        const year = Number(monthMatch[2]);
        const iso = (day: number) => `${year}-${String(monthIndex + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;

        // Пользователь кликает начало периода, затем конец — подсказки ведут
        const dayButtons = [...picker.shadowRoot.querySelectorAll('button.day-btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement
                && !b.classList.contains('muted'));
        const startButton = dayButtons[4];
        const endButton = dayButtons[11];
        if (!(startButton instanceof HTMLButtonElement) || !(endButton instanceof HTMLButtonElement)) {
            throw new Error('range day cells required');
        }
        const startIso = iso(Number((startButton.textContent ?? '').trim()));
        const endIso = iso(Number((endButton.textContent ?? '').trim()));
        startButton.click();
        endButton.click();

        // Лента перечиталась: новый запрос графа несёт фильтры периода —
        // обычные операторы note_date $gte/$lte, те же что у любых сущностей
        await waitUntil(() => feedBodies.length > initialFeedCalls, 'range refetch emitted', { timeout: 6000 });
        const lastBody = JSON.stringify(feedBodies[feedBodies.length - 1] ?? {});
        expect(lastBody).to.include('note_date');
        expect(lastBody).to.include(startIso);
        expect(lastBody).to.include(endIso);

        // Кадр ленты после выбора периода — заметки выбранных дней
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-daily-notes-ranged.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 900,
        });
    });

    it('пользователь спрашивает рефлексию памяти — сводка периода собирается штатной командой графа', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: «напомни, что было на той неделе» —
        // выбирает период и нажимает обновить в панели сводки. Платформа
        // перечитывает воспоминания периода и отвечает человеческой сводкой
        // с именами людей. Это рефлексия памяти — но не memory-only механизм:
        // сводка собирается из обычных сущностей графа штатной командой,
        // а имена в ней кликабельны обратно в граф.
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('networkle-daily-notes-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('daily notes page required');

        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('Met Ivan Petrov');
        }, 'note feed rendered', { timeout: 6000 });

        // Пользователь выбирает период — как в тесте навигации по времени
        const picker = page.shadowRoot!.querySelector('platform-date-picker.date-input');
        if (!(picker instanceof HTMLElement) || !picker.shadowRoot) throw new Error('date picker required');
        const trigger = picker.shadowRoot.querySelector('.trigger');
        if (!(trigger instanceof HTMLElement)) throw new Error('picker trigger required');
        trigger.click();
        await waitUntil(() => {
            const popup = picker.shadowRoot!.querySelector('.dp-portal-popup');
            return popup instanceof HTMLElement && popup.getBoundingClientRect().height > 100;
        }, 'calendar popup opened', { timeout: 4000 });
        const dayButtons = [...picker.shadowRoot.querySelectorAll('button.day-btn')]
            .filter((b): b is HTMLButtonElement => b instanceof HTMLButtonElement
                && !b.classList.contains('muted'));
        const startButton = dayButtons[4];
        const endButton = dayButtons[11];
        if (!(startButton instanceof HTMLButtonElement) || !(endButton instanceof HTMLButtonElement)) {
            throw new Error('range day cells required');
        }
        startButton.click();
        endButton.click();

        // Панель периода появилась — ждём кнопку обновления сводки.
        // Автозагрузка после выбора периода держит кнопку выключенной —
        // честный пользователь ждёт, пока она оживёт, прежде чем нажать
        await waitUntil(() => {
            seedNetworkle();
            const btn = page.shadowRoot!.querySelector('.summary-refresh-btn');
            return btn instanceof HTMLButtonElement && !btn.disabled;
        }, 'summary refresh button enabled', { timeout: 6000 });
        periodSummaryPayloads.length = 0;

        // Пользователь просит пересобрать рефлексию периода. Кнопка живёт
        // в ритме автозагрузок: оживает и гаснет — честный клик в момент,
        // когда она доступна, как пальцем живой человек
        await waitUntil(() => {
            const btn = page.shadowRoot!.querySelector('.summary-refresh-btn');
            if (btn instanceof HTMLButtonElement && !btn.disabled) {
                btn.click();
                return true;
            }
            return false;
        }, 'refresh clicked while enabled', { timeout: 6000 });

        // Wire: штатная команда сводки с периодом и force_rebuild — обычные
        // поля запроса графа, никакого memory-only контура рефлексии
        await waitUntil(() => periodSummaryPayloads.length > 0, 'period rebuild emitted', { timeout: 6000 });
        const payload = periodSummaryPayloads[0];
        if (payload === undefined) throw new Error('period payload required');
        expect(payload.force_rebuild).to.equal(true);
        expect(payload.namespace).to.equal('agent-brain');
        expect(typeof payload.date_from).to.equal('string');
        expect(typeof payload.date_to).to.equal('string');

        // Панель отвечает человеческой сводкой с именем человека из графа
        await waitUntil(() => {
            seedNetworkle();
            return (page.shadowRoot!.textContent ?? '').includes('real quarterly target');
        }, 'reflection rendered', { timeout: 6000 });
        const panelText = page.shadowRoot!.textContent ?? '';
        expect(panelText).to.include('Ivan Petrov');

        // Кадр рефлексии памяти: человеческая сводка периода с чипом сущности
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-daily-notes-reflection.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 900,
        });
    });

    it('пользователь надиктовывает память голосом — слова сами становятся черновиком заметки', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: идёшь после встречи и наговариваешь
        // память голосом — не надо печатать. Слова сами ложатся в черновик
        // заметки, остаётся проверить и сохранить. Механика STT живёт внутри
        // платформенного компонента (покрыта его спекой); здесь доказывается
        // памятная цепочка целиком: распознанные слова → срез черновика →
        // composer с готовым текстом. Никакого memory-only голосового пути —
        // диктовка это тот же захват сущности графа.
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('networkle-daily-notes-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('daily notes page required');

        // Голосовая кнопка живёт в тулбаре ленты с человеческой подсказкой
        await waitUntil(() => {
            seedNetworkle();
            return page.shadowRoot!.querySelector('platform-voice-dictation') instanceof HTMLElement;
        }, 'voice dictation rendered', { timeout: 6000 });
        const voiceHost = page.shadowRoot!.querySelector('.toolbar-voice');
        expect((voiceHost?.getAttribute('title') ?? '').length).to.be.greaterThan(0);

        // Диктовка завершилась — компонент отдал распознанные слова памяти
        const voice = page.shadowRoot!.querySelector('platform-voice-dictation');
        if (!(voice instanceof HTMLElement)) throw new Error('voice dictation required');
        const dictated = 'Met Ivan Petrov after the meeting: he confirmed 430 units as the real quarterly target.';
        voice.dispatchEvent(new CustomEvent('transcribed', {
            detail: { text: dictated, provider: 'test-stt' },
            bubbles: true,
            composed: true,
        }));

        // Слова легли в срез черновика — честная передача в composer
        await waitUntil(() => {
            const state = getPlatformBus().getState() as {
                resources?: Record<string, { value?: { description?: string } }>;
            };
            const slices = state as unknown as Record<string, unknown>;
            void slices;
            const compose = (state as { networkle_note_compose?: { description?: string } });
            void compose;
            return JSON.stringify(state).includes(dictated.slice(0, 30));
        }, 'dictated words seeded into compose slice', { timeout: 6000 });

        // Пользователь оказывается в composer — монтируем его как после навигации:
        // продиктованные слова уже ждут в редакторе готовой заметкой
        const composer = await fixture<TestEl>(html`
            <div style="height:100%;padding:var(--space-4);max-width:860px;">
                <networkle-note-card-view
                    style="display:block;height:100%;"
                    mode="edit"
                    defaultNamespace="agent-brain"
                ></networkle-note-card-view>
            </div>
        `);
        void composer;
        seedNetworkle();
        seedCompanyNamespaceSelection('c-test', 'agent-brain');
        const view = document.querySelector('networkle-note-card-view');
        if (!(view instanceof HTMLElement) || !view.shadowRoot) throw new Error('note card view required');

        // Продиктованное видно в редакторе человеческими словами
        await waitUntil(() => {
            seedNetworkle();
            const editor = view.shadowRoot!.querySelector('platform-markdown-editor');
            const body = editor?.shadowRoot?.querySelector('.cm-content');
            return body instanceof HTMLElement && (body.textContent ?? '').includes('430 units');
        }, 'dictated memory visible in composer', { timeout: 8000 });

        // Кадр: голос стал черновиком памяти — слова пользователя в редакторе
        const box = view.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-voice-memory-composer.png',
            x: Math.max(0, box.x),
            y: Math.max(0, box.y),
            width: Math.min(box.width, 1200),
            height: Math.min(box.height, 900),
        });
    });

    it('первый запуск: пустой банк памяти встречает понятной подсказкой, а не чистым листом', async function () {
        this.timeout(15_000);
        // Глазами обычного пользователя: вы только подключили память агента.
        // Заметок ещё нет ни одной. Страшный момент любого продукта — чистый
        // лист: непонятно, сломалось или так задумано. Здесь пустой банк
        // встречает человеческим объяснением: заметок за период нет, вот что
        // можно сделать — расширить диапазон, включить все пространства,
        // воспользоваться поиском. Пользователь понимает: система жива,
        // просто память ещё пуста — и знает первый шаг.
        emptyBank = true;
        const stage = await fixture<TestEl>(html`
            <div style="height:100%;">
                <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
            </div>
        `);
        void stage;

        const page = document.querySelector('networkle-daily-notes-page');
        if (!(page instanceof HTMLElement) || !page.shadowRoot) throw new Error('daily notes page required');

        // Ждём человеческий текст пустого состояния (i18n reseed каждый полл —
        // урок гонки локали). Текст в shadow пустого состояния — глубокий обход
        const humanText = (): string => {
            seedNetworkle();
            const collect = (root: Node | ShadowRoot, acc: string[]): string => {
                const walker = (n: Node): void => {
                    if (n.nodeType === Node.TEXT_NODE) {
                        acc.push((n.textContent ?? '').trim());
                        return;
                    }
                    const el = n as HTMLElement;
                    if (el.shadowRoot) walker(el.shadowRoot as unknown as Node);
                    for (const c of Array.from(el.childNodes ?? [])) walker(c);
                };
                walker(root as Node);
                return acc.join(' ');
            };
            return collect(page.shadowRoot!, []);
        };
        await waitUntil(
            () => humanText().includes('No notes for the selected period'),
            'empty state human text',
            { timeout: 9000 },
        );

        const text = humanText();
        // Заголовок объясняет ЧТО, подсказка объясняет ЧТО ДЕЛАТЬ — обе части
        expect(text).to.include('Change the date range or search your notes.');

        // Никаких призрачных карточек: ни одной заметки в ленте пустого банка
        const cards = page.shadowRoot.querySelectorAll('.note-card, networkle-note-card-view');
        expect(cards.length).to.equal(0);

        // Кадр первого запуска: как память встречает нового пользователя
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-memory-empty-first-run.png',
            x: 0,
            y: 0,
            width: 1500,
            height: 900,
        });
    });

});
