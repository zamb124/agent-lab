/**
 * Импорт SKILL.md: пока preview идёт, кнопка крутит спиннер.
 * Отказ оставляет markdown и показывает текст транспорта в форме.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { agentSkillImportOp, agentSkillsResource } from '../../../../apps/flows/ui/events/resources/agent-skills.resource.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-agent-skill-import-modal.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/flows-skill-import-pending.png';
const SHOT_FAILED = '/tmp/flows-skill-import-failed.png';
const FAILURE = 'skill markdown rejected';
const MARKDOWN = [
    '---',
    'name: invoice-followup',
    'description: Remind about an unpaid invoice.',
    '---',
    'Write a short reminder.',
].join('\n');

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

function seedFlowsTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, flows: flowsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function modalRoot(): TestEl {
    const modal = document.querySelector('flows-agent-skill-import-modal');
    if (!(modal instanceof HTMLElement)) {
        throw new Error('skill import modal required');
    }
    return modal as TestEl;
}

function previewButton(): TestEl & { loading: boolean } {
    const found = [...shadow(modalRoot()).querySelectorAll('platform-button')].find((button) => {
        return button.textContent?.includes('Preview') === true;
    });
    if (!(found instanceof HTMLElement)) {
        throw new Error('preview button required');
    }
    return found as TestEl & { loading: boolean };
}

async function shoot(path: string) {
    const panel = qs(shadow(modalRoot()), '.modal');
    const box = panel.getBoundingClientRect();
    if (box.width < 200 || box.height < 120) {
        throw new Error('skill import modal has no panel');
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('flows agent skill import failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        platformWs.request = (opts) => {
            if (opts.type === 'flows/agent_skills/import_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 400);
                });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: [agentSkillImportOp, agentSkillsResource] });
        seedFlowsTranslations();
        await loadTokens();
        await setViewport({ width: 980, height: 820 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('flows-agent-skill-import-modal, platform-modal-stack').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('отказ preview оставляет markdown и показывает текст транспорта', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.agent_skill_import',
            props: {},
        });
        await elementUpdated(stack);
        await elementUpdated(modalRoot());
        seedFlowsTranslations();
        await elementUpdated(modalRoot());
        const opened = shadow(modalRoot()).textContent ?? '';
        if (!opened.includes('Paste an agentskills.io')) {
            throw new Error(`modal text: ${JSON.stringify(opened.slice(0, 600))}`);
        }

        const field = qs(shadow(modalRoot()), 'platform-field');
        field.dispatchEvent(new CustomEvent('change', {
            detail: { value: MARKDOWN },
            bubbles: true,
        }));
        await elementUpdated(modalRoot());
        seedFlowsTranslations();

        previewButton().click();
        await waitUntil(() => previewButton().loading === true);
        seedFlowsTranslations();
        const pendingField = qs<TestEl>(shadow(modalRoot()), 'platform-field');
        expect(pendingField.value).to.equal(MARKDOWN);
        expect(previewButton().loading).to.equal(true);
        await shoot(SHOT_PENDING);

        await waitUntil(() => shadow(modalRoot()).textContent?.includes(FAILURE) === true);
        seedFlowsTranslations();
        const failedField = qs<TestEl>(shadow(modalRoot()), 'platform-field');
        expect(failedField.value).to.equal(MARKDOWN);
        expect(qs(shadow(modalRoot()), '.import-error').textContent).to.include(FAILURE);
        expect(previewButton().loading).to.equal(false);
        await shoot(SHOT_FAILED);
    });
});
