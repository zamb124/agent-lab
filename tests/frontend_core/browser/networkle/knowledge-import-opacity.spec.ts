import { mockApiFetch } from '../helpers/fake-fetch.js';
/**
 * Импорт знаний: «Назад», «Далее» и «Запустить» на общей непрозрачности.
 * Без пространства мастер не открывается, без источника шаг не проходит.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import { entityTypesResource } from '../../../../apps/networkle/ui/events/resources/entity-types.resource.js';
import { taskKnowledgeImportStartOp } from '../../../../apps/networkle/ui/events/resources/tasks.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/knowledge-import-modal.js';

const EMPTY_SHOT = '/tmp/knowledge-import-empty.png';
const MODE_SHOT = '/tmp/knowledge-import-mode.png';
const SOURCE_SHOT = '/tmp/knowledge-import-source.png';
const START_SHOT = '/tmp/knowledge-import-start.png';
const realRequest = platformWs.request;

type ImportModal = HTMLElement & {
    _step: number;
    _pasteText: string;
    _chunkMaxChars: number;
    updateComplete: Promise<boolean>;
};

function isImport(el: Element): el is ImportModal {
    return el instanceof HTMLElement
        && '_step' in el
        && typeof el._step === 'number'
        && '_pasteText' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function modal(): ImportModal {
    const el = document.querySelector('networkle-knowledge-import-modal');
    if (el === null || !isImport(el)) throw new Error('knowledge import required');
    return el;
}

function panelOf(root: ImportModal): HTMLElement {
    const panel = shadow(root).querySelector('.modal');
    if (!(panel instanceof HTMLElement)) throw new Error('import panel required');
    return panel;
}

function footerButton(root: ImportModal, label: string) {
    const host = [...shadow(root).querySelectorAll('.ki-footer-row platform-button')]
        .find(node => node.textContent?.includes(label));
    return host?.shadowRoot?.querySelector('button');
}

function buttonByText(root: ImportModal, label: string): HTMLButtonElement {
    const button = footerButton(root, label);
    if (!button) throw new Error(`import button ${label} required`);
    return button;
}

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, networkle: networkleRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`import clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('knowledge import opacity', function () {
    this.timeout(20_000);

    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        platformWs.request = () => new Promise(() => {});
        restoreFetch = mockApiFetch(async () => Response.json({ items: [], total: 0 }));
        bootstrapTestBus({
            factories: [entityTypesResource, taskKnowledgeImportStartOp, platformFileCreateOp],
        });
        seedNetworkle();
        getPlatformBus().dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
            user: { user_id: 'user-1', company_id: 'cmp-yard', name: 'Виктор' },
        }, { source: 'local' });
        getPlatformBus().dispatch(CoreEvents.UI_NAMESPACE_CHANGED, {
            company_id: 'cmp-yard',
            selection: 'all',
        }, { source: 'local' });
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('шаги импорта гасят кнопки общей непрозрачностью', async () => {
        let starts = 0;
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entity_types/list_requested') {
                return Promise.resolve({ items: [], total: 0 });
            }
            if (opts.type === 'networkle/tasks/knowledge_import_start_requested') {
                starts += 1;
                return new Promise(() => {});
            }
            throw new Error(`unexpected import command ${opts.type}`);
        };
        const stack = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <platform-modal-stack></platform-modal-stack>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('import opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.knowledge_import',
            props: { skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = modal();
        await elementUpdated(root);
        seedNetworkle();
        await elementUpdated(root);
        await waitUntil(() => {
            const empty = shadow(root).querySelector('platform-empty-state');
            return empty instanceof HTMLElement
                && empty.getAttribute('title') === 'Выберите конкретное пространство в боковой панели — импорт всегда идёт в один namespace.';
        }, 'namespace warning', { timeout: 3000 });
        const close = buttonByText(root, 'Закрыть');
        expect(close.disabled).to.equal(false);
        expect(getComputedStyle(close).opacity).to.equal('1');
        await shoot(panelOf(root), EMPTY_SHOT);

        getPlatformBus().dispatch(CoreEvents.UI_NAMESPACE_CHANGED, {
            company_id: 'cmp-yard',
            selection: 'yard',
        }, { source: 'local' });
        seedNetworkle();
        await waitUntil(() => !!footerButton(root, 'Назад'), 'import wizard', { timeout: 3000 });
        const content = shadow(root).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('import content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');
        const back = buttonByText(root, 'Назад');
        const next = buttonByText(root, 'Далее');
        expect(back.offsetHeight).to.equal(next.offsetHeight);
        expect(getComputedStyle(back).borderRadius).to.equal(getComputedStyle(next).borderRadius);
        expect(back.disabled).to.equal(true);
        expect(next.disabled).to.equal(false);
        expect(getComputedStyle(back).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(back).cursor).to.equal('not-allowed');
        expect(getComputedStyle(next).opacity).to.equal('1');
        const stepBefore = root._step;
        back.click();
        expect(root._step).to.equal(stepBefore);
        expect(shadow(root).textContent).to.contain('Граф знаний');
        expect(shadow(root).textContent).to.contain('Только заметки');
        const commands = Array.from(shadow(root).querySelectorAll<HTMLButtonElement>('.header-buttons > button.header-btn'));
        expect(commands).to.have.length(2);
        const appearance = commands.map(button => {
            const style = getComputedStyle(button);
            return [button.offsetWidth, button.offsetHeight, style.borderRadius, style.backgroundColor];
        });
        expect(appearance[0]).to.deep.equal(appearance[1]);
        await shoot(panelOf(root), MODE_SHOT);

        next.click();
        await elementUpdated(root);
        buttonByText(root, 'Далее').click();
        await elementUpdated(root);
        expect(root._step).to.equal(2);
        expect(buttonByText(root, 'Назад').disabled).to.equal(false);
        expect(getComputedStyle(buttonByText(root, 'Назад')).opacity).to.equal('1');
        expect(buttonByText(root, 'Далее').disabled).to.equal(true);
        expect(getComputedStyle(buttonByText(root, 'Далее')).opacity).to.equal(mutedOpacity);
        buttonByText(root, 'Далее').click();
        expect(root._step).to.equal(2);
        await shoot(panelOf(root), SOURCE_SHOT);

        root._pasteText = '   ';
        await elementUpdated(root);
        expect(buttonByText(root, 'Далее').disabled).to.equal(true);
        root._pasteText = 'Договор о корпусе и цене металла.';
        await elementUpdated(root);
        expect(buttonByText(root, 'Далее').disabled).to.equal(false);
        buttonByText(root, 'Далее').click();
        await elementUpdated(root);
        expect(root._step).to.equal(3);
        root._chunkMaxChars = 10;
        await elementUpdated(root);
        expect(buttonByText(root, 'Далее').disabled).to.equal(true);
        expect(getComputedStyle(buttonByText(root, 'Далее')).opacity).to.equal(mutedOpacity);
        root._chunkMaxChars = 50000;
        await elementUpdated(root);
        buttonByText(root, 'Далее').click();
        await elementUpdated(root);
        expect(root._step).to.equal(4);
        const start = buttonByText(root, 'Запустить');
        expect(start.disabled).to.equal(false);
        start.click();
        await waitUntil(() => {
            const found = footerButton(root, 'Запускаем');
            return found instanceof HTMLButtonElement
                && found.disabled === true
                && getComputedStyle(found).opacity === mutedOpacity;
        }, 'import starting', { timeout: 3000 });
        expect(starts).to.equal(1);
        buttonByText(root, 'Запускаем').click();
        expect(starts).to.equal(1);
        const summaryLabel = shadow(root).querySelector('.ki-summary-label');
        if (!(summaryLabel instanceof HTMLElement)) throw new Error('summary label required');
        const style = getComputedStyle(summaryLabel);
        const tracking = parseFloat(style.getPropertyValue('--tracking-wide')) * parseFloat(style.fontSize);
        expect(parseFloat(style.letterSpacing)).to.be.closeTo(tracking, 0.001);
        const cards = shadow(root).querySelectorAll<HTMLElement>('.ki-summary-card');
        expect(cards).to.have.length(7);
        expect(cards[1]!.getBoundingClientRect().right).to.equal(cards[2]!.getBoundingClientRect().right);
        expect(cards[5]!.getBoundingClientRect().bottom).to.equal(cards[6]!.getBoundingClientRect().bottom);
        await shoot(panelOf(root), START_SHOT);

        await setViewport({ width: 320, height: 840 });
        await waitUntil(() => panelOf(root).offsetWidth <= 320, 'narrow summary');
        expect(new Set([...cards].map(card => card.offsetTop)).size).to.equal(4);
        for (const card of cards) {
            expect(card.scrollWidth).to.be.at.most(card.clientWidth);
            expect(card.getBoundingClientRect().right).to.be.at.most(320);
        }
        const previous = buttonByText(root, 'Назад').getBoundingClientRect();
        const submit = buttonByText(root, 'Запускаем').getBoundingClientRect();
        expect(previous.height).to.equal(submit.height);
        expect(previous.top).to.equal(submit.top);
        expect(previous.right).to.be.lessThan(submit.left);

        root._step = 9;
        let thrown: unknown = null;
        try {
            await root.updateComplete;
        } catch (error) {
            thrown = error;
        }
        if (!(thrown instanceof Error) || !thrown.message.includes('unknown step')) {
            throw new Error('unknown step must throw');
        }
    });
});
