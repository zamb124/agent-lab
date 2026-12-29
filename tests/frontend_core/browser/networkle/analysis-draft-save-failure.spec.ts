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
        seedNetworkleTranslations();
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
        seedNetworkleTranslations();

        const title = qs(shadow(modalRoot()), '.task-title-input');
        if (!(title instanceof HTMLInputElement)) {
            throw new Error('task title input required');
        }
        title.value = TASK_TITLE;
        title.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await elementUpdated(modalRoot());
        seedNetworkleTranslations();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Save changes') === true);

        buttonByText(shadow(modalRoot()), 'Save changes').click();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Saving...') === true);
        seedNetworkleTranslations();
        const pendingTitle = qs(shadow(modalRoot()), '.task-title-input');
        if (!(pendingTitle instanceof HTMLInputElement) || pendingTitle.value !== TASK_TITLE) {
            throw new Error('pending task title required');
        }
        expect(buttonByText(shadow(modalRoot()), 'Saving...').disabled).to.equal(true);
        await shoot(SHOT_PENDING);

        await waitUntil(() => shadow(modalRoot()).textContent?.includes(FAILURE) === true);
        seedNetworkleTranslations();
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
