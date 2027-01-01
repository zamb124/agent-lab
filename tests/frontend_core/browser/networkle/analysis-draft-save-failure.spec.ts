/**
 * Сохранение черновика AI-анализа: пока команда идёт, кнопка говорит «Saving…».
 * Отказ оставляет правку задачи и показывает текст транспорта в подвале.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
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
import { seedNetworkle } from './notebook-fixture.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/ai-analysis-modal.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_PENDING = '/tmp/networkle-draft-save-pending.png';
const SHOT_FAILED = '/tmp/networkle-draft-save-failed.png';
const NOTE_ID = 'note-draft';
const FAILURE = 'draft save rejected';
const TASK_TITLE = 'Выставить счёт сегодня';

const NOTE = {
    entity_id: NOTE_ID,
    name: 'Встреча с клиентом',
    namespace: 'sales',
    entity_type: 'note',
    description: 'Обсудили поставку',
    attributes: {
        ai_analysis_draft: {
            draft_version: 3,
            note: {
                draft_entity_id: 'draft-note',
                description: 'Клиент просит счёт на оборудование до пятницы.',
            },
            entities: [
                {
                    draft_entity_id: 'draft-task',
                    entity_type: 'task',
                    name: 'Выставить счёт',
                    attributes: {},
                },
            ],
            relationships: [],
        },
    },
};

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

function modalRoot(): TestEl {
    const modal = document.querySelector('networkle-ai-analysis-modal');
    if (!(modal instanceof HTMLElement)) {
        throw new Error('analysis modal required');
    }
    return modal as TestEl;
}

function buttonByText(root: ParentNode, text: string): HTMLButtonElement {
    const found = [...root.querySelectorAll('button')].find((button) => button.textContent?.includes(text));
    if (!(found instanceof HTMLButtonElement)) {
        throw new Error(`button "${text}" required`);
    }
    return found;
}

async function shoot(path: string) {
    const panel = qs(shadow(modalRoot()), '.modal');
    const box = panel.getBoundingClientRect();
    if (box.width < 200 || box.height < 200) {
        throw new Error('analysis modal has no panel');
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('networkle analysis draft save failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/notes/analysis_draft_save_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 400);
                });
            }
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve(NOTE);
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('networkle-ai-analysis-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('до создания черновика показывает отказ запуска и сбрасывает его при повторе', async () => {
        const original = platformWs.request;
        const reason = 'Добавьте текст заметки или файл';
        let attempts = 0;
        platformWs.request = opts => {
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve({ ...NOTE, attributes: { ai_analysis_last_error: 'Старая ошибка воркера' } });
            }
            if (opts.type === 'networkle/notes/analyze_requested') {
                attempts++;
                if (attempts === 1) return Promise.reject(new WsTransportError(reason, 'invalid_payload'));
                return new Promise(() => {});
            }
            return original(opts);
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.ai_analysis', props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);
        const root = shadow(modalRoot());
        const selector = 'platform-empty-state button';
        await waitUntil(() => !!root.querySelector(selector));
        qs<HTMLButtonElement>(root, selector).click();
        await waitUntil(() => root.querySelector('[role="alert"]')?.textContent?.includes(reason) === true);
        expect(root.textContent).not.to.contain('Старая ошибка воркера');
        qs<HTMLButtonElement>(root, selector).click();
        await waitUntil(() => attempts === 2 && !root.querySelector('[role="alert"]'));
    });

    it('retries the exact scope without asking the user to reduce it or filtering by the visible page', async () => {
        seedNetworkle('ru');
        const original = platformWs.request;
        const sent: unknown[] = [];
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve({ ...NOTE, attributes: {
                    ai_analysis_last_error: { code: 'output_limit', language: 'en', extract_entity_types: ['task', 'other-page'], extract_relationship_types: [] },
                } });
            }
            if (opts.type === 'networkle/notes/analyze_requested') {
                sent.push(opts.payload);
                return new Promise(() => {});
            }
            return original(opts);
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.ai_analysis', props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);
        const root = shadow(modalRoot());
        await waitUntil(() => !!root.querySelector('.analysis-settings'));
        expect(root.textContent).to.contain(networkleRu.note_view.analysis_output_limit);
        expect(root.textContent).not.to.contain('меньше типов');
        expect(root.querySelector('fieldset')).to.equal(null);
        expect(sent).to.have.length(0);
        await shoot('/tmp/networkle-analysis-options.png');
        await setViewport({ width: 390, height: 844 });
        await elementUpdated(stack);
        const panel = qs<HTMLElement>(root, '.analysis-options');
        expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
        await waitUntil(() => {
            const rect = qs<HTMLElement>(root, '.modal').getBoundingClientRect();
            return rect.y >= -1 && rect.bottom <= window.innerHeight + 1;
        });
        await shoot('/tmp/networkle-analysis-options-mobile.png');
        const submit = qs<HTMLButtonElement>(root, '.analysis-options .btn-primary');
        submit.click();
        await waitUntil(() => sent.length === 1);
        expect(sent[0]).to.deep.include({ note_id: NOTE_ID, mode: 'analyze',
            extract_entity_types: ['task', 'other-page'], extract_relationship_types: [] });
    });

    for (const reason of ['input', 'output', 'single'] as const) {
        it(`reports ${reason} processing only on completed multi-part analyses`, async () => {
            seedNetworkle('ru');
            const original = platformWs.request;
            platformWs.request = (opts) => {
                if (opts.type === 'networkle/entities/item_requested') {
                    return Promise.resolve({ ...NOTE, attributes: {
                        ...NOTE.attributes, ai_analysis_processing: { reason: reason === 'single' ? 'input' : reason,
                            parts: reason === 'single' ? 1 : 7 },
                    } });
                }
                return original(opts);
            };
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
                kind: 'networkle.ai_analysis', props: { noteId: NOTE_ID },
            });
            await elementUpdated(stack);
            const root = shadow(modalRoot());
            await waitUntil(() => !!root.querySelector('.body'));
            expect(root.querySelector('[role="alert"]')).to.equal(null);
            if (reason === 'single') {
                expect(root.querySelector('.analysis-notice')).to.equal(null);
                return;
            }
            const notice = qs<HTMLElement>(root, '.analysis-notice');
            expect(notice.textContent).to.contain(networkleRu.note_view[`analysis_split_${reason}`]);
            const link = qs<HTMLAnchorElement>(notice, 'a');
            expect(link.getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat');
            expect(link.target).to.equal('_blank');
            expect(link.rel).to.contain('noopener');
            if (reason === 'input') {
                await shoot('/tmp/networkle-analysis-complete.png');
                await setViewport({ width: 390, height: 844 });
                await elementUpdated(stack);
                await waitUntil(() => {
                    const rect = qs<HTMLElement>(root, '.modal').getBoundingClientRect();
                    return rect.y >= -1 && rect.bottom <= window.innerHeight + 1;
                });
                for (const element of [notice, ...root.querySelectorAll<HTMLElement>('.footer-actions button')]) {
                    expect(element.scrollWidth).to.be.at.most(element.clientWidth + 1);
                    expect(element.getBoundingClientRect().right).to.be.at.most(window.innerWidth);
                }
                const discard = qs(shadow(qs(root, '.header-buttons platform-button[icon="trash"]')), 'button');
                const expand = qs(root, '.header-buttons .fullscreen-btn');
                expect(discard.offsetHeight).to.equal(expand.offsetHeight);
                expect(discard.offsetWidth).to.equal(expand.offsetWidth);
                expect(getComputedStyle(discard).borderRadius).to.equal(getComputedStyle(expand).borderRadius);
                expect(getComputedStyle(discard).backgroundColor).to.equal(getComputedStyle(expand).backgroundColor);
                await shoot('/tmp/networkle-analysis-complete-mobile.png');
            }
        });
    }

    it('отказ оставляет правку задачи и показывает текст транспорта', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.ai_analysis',
            props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);
        await waitUntil(() => {
            const input = shadow(modalRoot()).querySelector('.task-title-input');
            return input instanceof HTMLInputElement && input.value === 'Выставить счёт';
        });
        seedNetworkle();

        const title = qs(shadow(modalRoot()), '.task-title-input');
        if (!(title instanceof HTMLInputElement)) {
            throw new Error('task title input required');
        }
        title.value = TASK_TITLE;
        title.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await elementUpdated(modalRoot());
        seedNetworkle();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Save changes') === true);

        buttonByText(shadow(modalRoot()), 'Save changes').click();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Saving...') === true);
        seedNetworkle();
        const pendingTitle = qs(shadow(modalRoot()), '.task-title-input');
        if (!(pendingTitle instanceof HTMLInputElement) || pendingTitle.value !== TASK_TITLE) {
            throw new Error('pending task title required');
        }
        expect(buttonByText(shadow(modalRoot()), 'Saving...').disabled).to.equal(true);
        await shoot(SHOT_PENDING);

        await waitUntil(() => shadow(modalRoot()).textContent?.includes(FAILURE) === true);
        seedNetworkle();
        const failedTitle = qs(shadow(modalRoot()), '.task-title-input');
        if (!(failedTitle instanceof HTMLInputElement) || failedTitle.value !== TASK_TITLE) {
            throw new Error('confirmed task title required after failure');
        }
        const alert = qs(shadow(modalRoot()), '.submit-error');
        expect(alert.textContent).to.include(FAILURE);
        expect(buttonByText(shadow(modalRoot()), 'Save changes').disabled).to.equal(false);
        await shoot(SHOT_FAILED);
    });
});
