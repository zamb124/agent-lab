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
import { calendarToday } from '@platform/lib/utils/format-platform-date.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { expectRecordNavigation } from './record-navigation.js';
import { notebookViewports, seedNetworkle } from './notebook-fixture.js';
import {
    noteLatestRangeOp,
    noteMarkdownFormatOp,
    noteAnalyzeStartOp,
    entityCardsBulkOp,
    notesListResource,
} from '../../../../apps/networkle/ui/events/resources/notes.resource.js';
import {
    entitiesResource,
    entityCardOp,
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
import { relationshipTypesResource } from '../../../../apps/networkle/ui/events/resources/relationship-types.resource.js';
import { relationshipsResource } from '../../../../apps/networkle/ui/events/resources/relationships.resource.js';
import { draftId, noteAuthor, readNoteDraft, writeNoteDraft } from '../../../../apps/networkle/ui/_helpers/note-draft.js';
import { noteComposeSlice } from '../../../../apps/networkle/ui/events/resources/note-compose.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/daily-notes-page.js';
import '../../../../apps/networkle/ui/pages/note-page.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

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

let journalRows: Record<string, unknown>[] = [NOTE];

describe('networkle daily notes analyze entry point', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        emptyBank = false;
        journalRows = [NOTE];
        analyzePayloads.length = 0;
        feedBodies.length = 0;
        periodSummaryPayloads.length = 0;
        // HTTP cursor-лента заметок: POST /networkle/api/v1/entities/query — заметки
        // лежат в том же графе NetWorkle, лента ходит REST-зеркалом той же команды
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (new URL(url, location.href).pathname === '/api/team/members') {
                return Promise.resolve(jsonResponse({ items: [] }));
            }
            if (url.includes('/networkle/api/v1/entities/query')) {
                if (typeof init?.body !== 'string') throw new Error('notes query must send JSON');
                const request: unknown = JSON.parse(init.body);
                if (!isPlainRecord(request)) throw new Error('notes query must send an object');
                feedBodies.push(request);
                if (request?.query === 'sketch') {
                    const more = !request.cursor;
                    const row = { ...NOTE, user_id: '', entity_id: more ? 'sketch-1' : 'sketch-2',
                        description: more ? 'Warm paper, charcoal and ink.' : 'Send the cover sketch to Ivan by Friday.',
                        score: more ? 0.94 : 0.86, name: more ? 'Paper samples' : 'Cover illustration',
                        note_date: more ? '2026-01-01' : '2026-02-01' };
                    return Promise.resolve(jsonResponse({ items: [row], next_cursor: more ? 'page-2' : null, has_more: more }));
                }
                return Promise.resolve(
                    jsonResponse({ items: emptyBank ? [] : journalRows, next_cursor: null, has_more: false }),
                );
            }
            // Всё не-API — настоящее: SVG-иконки, i18n, ассеты грузятся реальные
            return realFetch(input, init);
        };

        platformWs.request = (opts) => {
            const type = opts.type;
            if (type === 'networkle/entities/query_requested') {
                return Promise.resolve({
                    items: emptyBank ? [] : journalRows,
                    total: emptyBank ? 0 : journalRows.length,
                    limit: 50,
                    offset: 0,
                    cursor: null,
                });
            }
            if (type === 'networkle/entities/cards_bulk_requested') {
                const ids = isPlainRecord(opts.payload) ? opts.payload.entity_ids : undefined;
                if (Array.isArray(ids) && ids.includes('sketch-2')) {
                    return Promise.resolve({
                        'sketch-2': { related_entities: [{ entity_id: 'p1', entity_type: 'person', name: 'Ivan Petrov' }] },
                    });
                }
                return Promise.resolve({});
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
                                summary: journalRows.length > 1
                                    ? 'Иван пришлёт образцы бумаги в пятницу. На следующей неделе нужно отнести пробные оттиски в типографию.'
                                    : 'Ivan Petrov confirmed 430 units as the real quarterly target. Pressure on him is growing.',
                                entities: [journalRows.length > 1 ? 'Иван Петров' : 'Ivan Petrov'],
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
                noteMarkdownFormatOp,
                entityCardOp,
                relationshipTypesResource,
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
                relationshipsResource,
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
        delete document.documentElement.dataset.theme;
        platformWs.request = realRequest;
        window.fetch = realFetch;
        fixtureCleanup();
    });

    async function waitForJournalRail(root: ShadowRoot) {
        const rail = qs<HTMLDetailsElement>(root, '.context-rail');
        if (rail.open) {
            await waitUntil(() => getComputedStyle(rail, '::details-content').opacity === '1', 'summary fully visible');
        }
    }

    async function journalSearch(width = 1440) {
        await setViewport({ width, height: 900 });
        const page = await fixture<HTMLElement>(html`
            <networkle-daily-notes-page style="display:block;height:100dvh;padding:var(--space-3);box-sizing:border-box"></networkle-daily-notes-page>
        `);
        const root = shadow(page);
        await waitUntil(() => Boolean(root.querySelector('.note-open')), 'journal ready');
        const field = qs<HTMLElement>(root, '.search-box');
        field.focus();
        const type = (value: string) => field.dispatchEvent(new CustomEvent('change', { detail: { value } }));
        const enter = () => field.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', bubbles: true, cancelable: true, composed: true,
        }));
        return { root, type, enter };
    }

    for (const width of [390, 1280]) {
        it(`marks only a live arrival and its removal at ${width}px`, async () => {
            seedNetworkle('ru');
            const note_date = calendarToday().toString();
            journalRows = [{ ...NOTE, name: 'План доставки', description: 'Сверить накладные.', note_date }];
            const { root } = await journalSearch(width);
            expect(root.querySelector('[data-remote-change]')).to.equal(null);
            const note = { ...NOTE, entity_id: 'incoming', name: 'Встреча в четверг',
                description: 'Начало в 11 утра. Обсудим маршрут.', note_date };
            const payload = { note_id: note.entity_id, namespace: note.namespace, note_date };
            const bus = getPlatformBus();
            bus.dispatch('networkle/note/updated', { ...payload, action: 'created', note });
            await waitUntil(() => !!root.querySelector('[data-remote-change] [data-note-id="incoming"]'));
            expect(root.querySelectorAll('.note-card[data-remote-change]')).to.have.length(1);
            const capture = (step: string) => executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-live-${step}-${width}.png`, x: 0, y: 0, width, height: 900,
            });
            await capture('new');
            bus.dispatch('networkle/note/updated', { ...payload, action: 'deleted' });
            await waitUntil(() => !!root.querySelector('[data-list-removal]'));
            expect(root.querySelector('.note-card[data-remote-change]')).to.equal(null);
            expect(qs(root, '[data-list-removal]').textContent).to.contain('Убрано из списка');
            await capture('removed');
        });
    }

    it('marks a completed multi-part analysis without showing an error or starting another task', async () => {
        seedNetworkle('ru');
        journalRows = [{ ...NOTE, name: 'Платёжка', attributes: {
            ai_analysis_processing: { reason: 'output', parts: 8 },
        } }];
        const { root } = await journalSearch(390);
        await waitUntil(() => !!root.querySelector('.analysis-notice.compact'));
        expect(qs(root, '.analysis-notice').textContent).to.contain(networkleRu.note_view.analysis_split);
        expect(root.querySelector('.note-preview-error-detail')).to.equal(null);
        expect(analyzePayloads).to.have.length(0);
    });

    it('opens retry in the viewer language without resubmitting a failed note', async () => {
        seedNetworkle('ru');
        journalRows = [{ ...NOTE, name: 'Платёжка', description: 'Документ<br>по договору',
            attributes: { ai_analysis_last_error: { code: 'output_limit', language: 'en' } } }];
        const { root } = await journalSearch(390);
        seedNetworkle('ru');
        await waitUntil(() => root.querySelector('.note-preview-error-detail')?.textContent?.trim()
            === networkleRu.note_view.analysis_output_limit);
        expect(qs(root, '.note-text').textContent?.trim()).to.equal('Документ по договору');
        const action = qs<HTMLButtonElement>(root, '.analyze-btn');
        expect(action.getAttribute('aria-label')).to.equal(networkleRu.note_view.analysis_adjust);
        const opened: unknown[] = [];
        const stop = getPlatformBus().subscribeType(CoreEvents.UI_MODAL_OPEN, e => opened.push(e.payload));
        try {
            action.click();
            await waitUntil(() => opened.length > 0);
            expect(opened[0]).to.deep.include({ kind: 'networkle.ai_analysis', props: { noteId: NOTE.entity_id } });
            expect(analyzePayloads).to.have.length(0);
        } finally {
            stop();
        }
    });

    it('keeps the profile and graph card, merging only a verified author match', async () => {
        journalRows = [{ ...NOTE, user_id: 'u-test', name: 'Paper samples', description: 'Report on the new paper stock.' }];
        const request = platformWs.request;
        const member = { name: 'Test User', entity_type: 'member', entity_id: 'member-1', attributes: { platform_user_id: 'u-test' } };
        platformWs.request = opts => {
            if (opts.type !== 'networkle/entities/cards_bulk_requested') return request(opts);
            return Promise.resolve({
                [NOTE.entity_id]: { related_entities: [
                    member, { ...member, entity_id: 'member-2', attributes: { platform_user_id: 'someone-else' } },
                ] },
            });
        };
        const { root } = await journalSearch(390);
        await waitUntil(() => Boolean(root.querySelector('.note-author platform-button')));
        expect(qs(root, '.note-author platform-user-chip').getAttribute('user-id')).to.equal('u-test');
        expect(root.querySelectorAll('.entity-link')).to.have.length(1);
        expect(qs(root, '.entity-link').textContent?.trim()).to.equal('Test User');
        const card = qs<HTMLElement>(root, '.note-author platform-button');
        expect(card.getAttribute('aria-label')).to.equal(`${networkleEn.daily_notes_page.summary_entity_open} · Test User`);
        expectRecordNavigation(() => card.click(), 'entity', 'member-1');
        expectRecordNavigation(() => qs(root, '.entity-link').click(), 'entity', 'member-2');
    });

    it('opens the first ranked match on Enter without refetching', async () => {
        const { root, type, enter } = await journalSearch();
        type('sketch');
        await waitUntil(() => Boolean(root.querySelector('[data-note-id="sketch-1"]')));
        const count = feedBodies.length;
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-search-enter-1440.png', x: 0, y: 0, width: 1440, height: 900,
        });
        expectRecordNavigation(enter, 'note', 'sketch-1');
        expect(feedBodies.length).to.equal(count);
    });

    for (const action of ['open', 'change', 'blur']) {
        it(`Enter during typing only opens a still relevant search result (${action})`, async () => {
            const { root, type, enter } = await journalSearch();
            const routes: unknown[] = [];
            const stop = getPlatformBus().subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, e => routes.push(e.payload));
            try {
                type('sketch');
                enter();
                if (action === 'change') type('other');
                if (action === 'blur') qs<HTMLElement>(root, '.cta-btn').focus();
                await waitUntil(() => Boolean(root.querySelector('[data-note-id="sketch-1"]')), 'fresh result');
                expect(feedBodies.filter(body => body.query === 'sketch')).to.have.length(1);
                if (action === 'open') {
                    expect(routes).to.have.length(1);
                    expect(routes[0]).to.deep.include({ routeKey: 'note', params: { itemId: 'sketch-1' } });
                } else expect(routes).to.be.empty;
            } finally {
                stop();
            }
        });
    }

    it('turns an empty search into a titled draft with the caret in the body', async () => {
        const { root, type, enter } = await journalSearch(390);
        const request = platformWs.request;
        const creates: unknown[] = [];
        platformWs.request = opts => {
            if (opts.type !== 'networkle/entities/create_requested') return request(opts);
            creates.push(opts.payload);
            return Promise.resolve({ ...NOTE, entity_id: 'paper-new', name: 'Paper catalogue' });
        };
        emptyBank = true;
        type('  Paper catalogue  ');
        enter();
        await waitUntil(() => Boolean(root.querySelector('.create-from-search')));
        expect(creates).to.be.empty;
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-query-draft-1-390.png', x: 0, y: 0, width: 390, height: 900,
        });
        expectRecordNavigation(() => qs(root, '.create-from-search').click(), 'note', 'new');
        root.host.remove();
        const page = await fixture<HTMLElement>(html`
            <networkle-note-page .noteId=${'new'}
                style="display:block;height:100dvh;padding:var(--space-3);box-sizing:border-box"></networkle-note-page>
        `);
        const view = qs(shadow(page), 'networkle-note-card-view');
        const editor = shadow(view);
        expect(qs<HTMLTextAreaElement>(editor, '.title-input').value).to.equal('Paper catalogue');
        expect(noteComposeSlice.selectors.slice(getPlatformBus().getState()).seed).to.equal(null);
        await waitUntil(() => !!editor.querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-focused'),
            'ready to write', { timeout: 5000 });
        expect(creates).to.be.empty;
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-query-draft-2-390.png', x: 0, y: 0, width: 390, height: 900,
        });
        let saved = false;
        view.addEventListener('created', () => { saved = true; });
        const save = new KeyboardEvent('keydown', {
            key: 's', metaKey: true, cancelable: true, bubbles: true, composed: true,
        });
        qs(editor, 'platform-markdown-editor').dispatchEvent(save);
        expect(save.defaultPrevented).to.equal(true);
        await waitUntil(() => saved, 'created note');
        expect(readNoteDraft(draftId(noteAuthor(getPlatformBus().getState()), 'agent-brain'))).to.equal(null);
        expect(creates).to.have.length(1);
        expect(creates[0]).to.deep.include({ name: 'Paper catalogue', entity_type: 'note', namespace: 'agent-brain' });
    });

    it('protects the existing tab draft when a search has no matches', async () => {
        const id = draftId(noteAuthor(getPlatformBus().getState()), 'agent-brain');
        const draft = { title: 'Unfinished', text: 'Keep this', tags: [], date: '2026-01-01',
            files: [], subtype: '', voice: '', context: '' };
        expect(writeNoteDraft(id, draft)).to.equal(true);
        try {
            const { root, type, enter } = await journalSearch(390);
            emptyBank = true;
            type('Catalogue');
            enter();
            await waitUntil(() => Boolean(root.querySelector('.reset-search')));
            expect(root.querySelector('.create-from-search')).to.equal(null);
            expect(readNoteDraft(id)).to.deep.include(draft);
        } finally {
            writeNoteDraft(id, null);
        }
    });

    it('does not transfer a search title into a different space', async () => {
        const { root, type, enter } = await journalSearch(390);
        emptyBank = true;
        type('Private catalogue');
        enter();
        await waitUntil(() => Boolean(root.querySelector('.create-from-search')));
        qs(root, '.create-from-search').click();
        const view = await fixture<HTMLElement>(html`
            <networkle-note-card-view mode="edit" defaultNamespace="other"></networkle-note-card-view>
        `);
        expect(qs<HTMLTextAreaElement>(shadow(view), '.title-input').value).to.equal('');
        expect(noteComposeSlice.selectors.slice(getPlatformBus().getState()).seed).to.equal(null);
    });

    it('keeps relevance order, search mode and links across result pages', async () => {
        const page = await fixture<HTMLElement>(html`<networkle-daily-notes-page></networkle-daily-notes-page>`);
        const root = shadow(page);
        await waitUntil(() => Boolean(root.querySelector('.note-open')), 'first page');
        qs(root, '.search-box').dispatchEvent(new CustomEvent('change', { detail: { value: 'sketch' } }));
        await waitUntil(() => Boolean(root.querySelector('.load-more platform-button')), 'search pagination');
        qs(root, 'platform-segmented-control').dispatchEvent(new CustomEvent('change', { detail: { value: 'semantic' } }));
        await waitUntil(() => feedBodies.at(-1)?.search_mode === 'semantic' && Boolean(root.querySelector('.load-more platform-button')),
            'semantic search');
        qs(root, '.load-more platform-button').click();
        await waitUntil(() => Boolean(root.querySelector('.entity-link')), 'link on second page');
        expect(feedBodies.at(-1)).to.include({ query: 'sketch', cursor: 'page-2', search_mode: 'semantic', entity_type: 'note' });
        expect([...root.querySelectorAll('.note-open')].map(button => button.textContent?.trim())).to.deep.equal(['Paper samples', 'Cover illustration']);
        expect(qs(root, '.entity-link').textContent?.trim()).to.equal('Ivan Petrov');
        expect(root.querySelector('.load-more')).to.equal(null);
        const calls = feedBodies.length;
        expect(root.querySelector('[data-remote-change]')).to.equal(null);
        const second = qs<HTMLButtonElement>(root, '[data-note-id="sketch-2"]');
        const down = () => new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true });
        qs(root, '.search-box').dispatchEvent(down());
        expect(root.activeElement).to.equal(qs(root, '.note-open'));
        qs(root, '.note-open').dispatchEvent(down());
        expect(root.activeElement).to.equal(second);
        second.click();
        page.remove();
        await setViewport({ width: 1440, height: 900 });
        const back = await fixture<HTMLElement>(html`
            <networkle-daily-notes-page style="display:block;box-sizing:border-box;height:100dvh;padding:var(--space-4);"></networkle-daily-notes-page>
        `);
        const journal = shadow(back);
        await waitUntil(() => journal.activeElement?.getAttribute('data-note-id') === 'sketch-2', 'focus restored');
        expect(journal.querySelectorAll('.note-open')).to.have.length(2);
        expect(qs(journal, '.search-box')).to.have.property('value', 'sketch');
        expect(qs(journal, 'platform-segmented-control')).to.have.property('value', 'semantic');
        expect(feedBodies.length).to.equal(calls);
        await waitForJournalRail(journal);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-search-return-1440.png', x: 0, y: 0, width: 1440, height: 900,
        });
        qs(journal, '.search-box').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await waitUntil(() => !journal.querySelector('platform-segmented-control'));
        expect(qs(journal, '.search-box')).to.have.property('value', '');
    });

    for (const { width, height, theme } of notebookViewports) {
        it(`groups the journal and combines tag and full-history search at ${width} px in ${theme}`, async () => {
            await setViewport({ width, height });
            document.documentElement.dataset.theme = theme;
            seedNetworkle('ru');
            journalRows = [
                { name: 'Встреча в мастерской Ивана', tags: ['мастерская', 'планы'],
                    description: '## Договорились\n\nНапечатать **небольшой тираж**. [@Иван](entity:person-ivan) пришлёт образцы бумаги в пятницу.' },
                { name: 'Без названия', tags: ['идеи'], attachment_ids: ['cover', 'sample'],
                    description: 'Попробовать натуральные оттенки и мягкую обложку. Найти образец льна с последней выставки.' },
                { name: 'Поездка в типографию', tags: ['мастерская'],
                    description: 'Новый станок запустили. На следующей неделе привезти пробные оттиски и проверить поля.' },
                { name: 'Книги, к которым хочу вернуться', tags: ['книги'], description: 'Гастон Башляр «Поэтика пространства», Сьюзен Зонтаг «О фотографии».' },
            ].map((row, i) => ({
                ...NOTE, ...row, entity_id: `note-${i}`, user_id: '', note_date: i < 2 ? '2026-12-24' : '2026-12-23',
                created_at: `2026-12-${i < 2 ? '24' : '23'}T${String(14 - i * 2).padStart(2, '0')}:30:00Z`,
            }));
            const stage = await fixture<HTMLElement>(html`
                <div style="height:100dvh;box-sizing:border-box;padding:var(--space-3);background:var(--bg-primary);">
                    <networkle-daily-notes-page style="display:block;height:100%;"></networkle-daily-notes-page>
                </div>
            `);
            seedNetworkle('ru');
            seedCompanyNamespaceSelection('c-test', 'agent-brain');
            const root = shadow(qs(stage, 'networkle-daily-notes-page'));
            await waitUntil(() => root.querySelectorAll('.note-card').length === 4, 'four notes', { timeout: 8000 });
            await document.fonts.ready;
            await waitForJournalRail(root);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-journal-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
            expect(qs(root, '.note-text').textContent?.trim()).to.equal(
                'Договорились Напечатать небольшой тираж. @Иван пришлёт образцы бумаги в пятницу.',
            );
            const quickNote = qs(root, '[data-note-id="note-1"]');
            expect(quickNote.textContent?.trim()).to.equal('Попробовать натуральные оттенки и мягкую обложку.');
            expect(qs(root, '.file-count').textContent?.trim()).to.contain('2');
            expect(root.querySelectorAll('.note-text')[1]?.textContent?.trim()).to.equal('Найти образец льна с последней выставки.');
            expect(root.querySelectorAll('.day-heading')).to.have.length(2);
            expect(qs<HTMLDetailsElement>(root, '.context-rail').open).to.equal(width > 767);
            expect(stage.scrollWidth).to.be.at.most(width);
            const tags = root.querySelectorAll('.tag-index button');
            expect(tags.length).to.equal(width > 767 ? 4 : 0);
            qs<HTMLButtonElement>(root, width > 767 ? '.tag-index button' : '.note-tag').click();
            await waitUntil(() => JSON.stringify(feedBodies.at(-1)?.filters ?? '').includes('мастерская'), 'server tag');
            qs(root, '.search-box').dispatchEvent(new CustomEvent('change', { detail: { value: 'Ivan' } }));
            await waitUntil(() => feedBodies.at(-1)?.query === 'Ivan', 'full-history search');
            expect(feedBodies.at(-1)?.filters).to.deep.equal({ field: 'tags', op: '$contains', value: 'мастерская' });
            qs(root, '.active-tag platform-button').click();
            await waitUntil(() => feedBodies.at(-1)?.filters === undefined, 'clear tag');
            expect(feedBodies.at(-1)?.query).to.equal('Ivan');
            await waitUntil(() => !!root.querySelector('.note-tag'));
            emptyBank = true;
            qs(root, '.note-tag').click();
            await waitUntil(() => !!root.querySelector('.create-from-search'));
            await executeServerCommand('review-screenshot', {
                path: `/tmp/networkle-journal-reset-${width}-${theme}.png`, x: 0, y: 0, width, height,
            });
            const count = feedBodies.length;
            emptyBank = false;
            qs(root, '.reset-search').click();
            await waitUntil(() => root.querySelectorAll('.note-card').length === 4, 'journal restored');
            expect(feedBodies).to.have.length(count + 1);
            expect(feedBodies.at(-1)?.query).not.to.equal('Ivan');
            expect(root.querySelector('.active-tag')).to.equal(null);
            expect(qs(root, '.search-box')).to.have.property('value', '');
        });
    }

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
        const journal = qs(shadow(page), '.journal-actions');
        const microphone = qs(shadow(voice), 'button');
        const actions = Array.from(journal.querySelectorAll('platform-button'), item => qs(shadow(item), 'button'));
        expect(actions.length).to.be.greaterThan(1);
        for (const action of actions) {
            expect(action.offsetHeight).to.equal(microphone.offsetHeight);
            expect(getComputedStyle(action).borderRadius).to.equal('9999px');
        }
        const dictated = 'Met Ivan Petrov after the meeting: he confirmed 430 units as the real quarterly target.';
        voice.dispatchEvent(new CustomEvent('transcribed', {
            detail: { text: dictated, provider: 'test-stt' },
            bubbles: true,
            composed: true,
        }));

        expect(noteComposeSlice.selectors.slice(getPlatformBus().getState()).seed?.description).to.equal(dictated);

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
