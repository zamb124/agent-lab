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
import { entitiesResource } from '../../../../apps/crm/ui/events/resources/entities.resource.js';
import { entityTypesResource } from '../../../../apps/crm/ui/events/resources/entity-types.resource.js';
import { relationshipTypesResource } from '../../../../apps/crm/ui/events/resources/relationship-types.resource.js';
import {
    noteAnalysisDraftDiscardOp,
    noteAnalysisDraftRepairOp,
    noteAnalysisDraftSaveOp,
    noteAnalysisErrorDismissOp,
    noteAnalyzeStartOp,
} from '../../../../apps/crm/ui/events/resources/notes.resource.js';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/crm/ui/modals/ai-analysis-modal.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/crm-draft-save-pending.png';
const SHOT_FAILED = '/tmp/crm-draft-save-failed.png';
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

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedCrmTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
        { source: 'system' },
    );
}

function modalRoot(): TestEl {
    const modal = document.querySelector('crm-ai-analysis-modal');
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

describe('crm analysis draft save failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('crm');
        platformWs.request = (opts) => {
            if (opts.type === 'crm/notes/analysis_draft_save_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 400);
                });
            }
            if (opts.type === 'crm/entities/item_requested') {
                return Promise.resolve(NOTE);
            }
            if (opts.type.endsWith('/list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedCrmTranslations();
        await loadTokens();
        await setViewport({ width: 1200, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('crm-ai-analysis-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('отказ оставляет правку задачи и показывает текст транспорта', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'crm.ai_analysis',
            props: { noteId: NOTE_ID },
        });
        await elementUpdated(stack);
        await waitUntil(() => {
            const input = shadow(modalRoot()).querySelector('.task-title-input');
            return input instanceof HTMLInputElement && input.value === 'Выставить счёт';
        });
        seedCrmTranslations();

        const title = qs(shadow(modalRoot()), '.task-title-input');
        if (!(title instanceof HTMLInputElement)) {
            throw new Error('task title input required');
        }
        title.value = TASK_TITLE;
        title.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await elementUpdated(modalRoot());
        seedCrmTranslations();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Save changes') === true);

        buttonByText(shadow(modalRoot()), 'Save changes').click();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Saving...') === true);
        seedCrmTranslations();
        const pendingTitle = qs(shadow(modalRoot()), '.task-title-input');
        if (!(pendingTitle instanceof HTMLInputElement) || pendingTitle.value !== TASK_TITLE) {
            throw new Error('pending task title required');
        }
        expect(buttonByText(shadow(modalRoot()), 'Saving...').disabled).to.equal(true);
        await shoot(SHOT_PENDING);

        await waitUntil(() => shadow(modalRoot()).textContent?.includes(FAILURE) === true);
        seedCrmTranslations();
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
