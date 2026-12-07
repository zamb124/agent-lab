/**
 * Панель прогона оценки: занятый шаблон на общей непрозрачности,
 * создание case, область запуска, счётчики и отмена.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import flowsRu from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-run-toolbar.js';

const READY_SHOT = '/tmp/evaluation-templates-ready.png';
const BUSY_SHOT = '/tmp/evaluation-templates-busy.png';

const TEMPLATES = [
    {
        id: 'contains',
        category: 'quality',
        icon: 'check',
        name: 'Ответ содержит цену',
        description: 'Проверяет, что в ответе есть ожидаемая цена.',
    },
    {
        id: 'safety',
        category: 'safety',
        icon: 'search',
        name: 'Без утечки данных',
        description: 'Запрещает персональные данные в ответе.',
    },
    {
        id: 'orphan',
        category: 'unknown-group',
        icon: 'box',
        name: 'Скрытый шаблон',
        description: 'Не входит в известные группы.',
    },
    { id: 1 },
];

type Toolbar = HTMLElement & {
    busy: boolean;
    selectedSuite: Record<string, unknown> | null;
    selectedCase: Record<string, unknown> | null;
    selectedRun: Record<string, unknown> | null;
    trials: number;
    maxConcurrency: number;
    updateComplete: Promise<boolean>;
};

function seedFlows(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, flows: flowsRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'flows' },
        { source: 'system' },
    );
}

function isToolbar(el: Element): el is Toolbar {
    return el instanceof HTMLElement
        && el.shadowRoot !== null
        && 'busy' in el
        && typeof el.busy === 'boolean'
        && 'trials' in el
        && typeof el.trials === 'number'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function toolbar(): Toolbar {
    const el = document.querySelector('flows-evaluation-run-toolbar');
    if (el === null || !isToolbar(el)) throw new Error('evaluation toolbar required');
    return el;
}

function platformFace(root: Toolbar, label: string): HTMLButtonElement {
    const host = [...shadow(root).querySelectorAll('platform-button')].find((node) => {
        return node instanceof HTMLElement && node.textContent !== null && node.textContent.includes(label);
    });
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) throw new Error(`toolbar button ${label} required`);
    const button = host.shadowRoot.querySelector('button');
    if (!(button instanceof HTMLButtonElement)) throw new Error(`toolbar face ${label} required`);
    return button;
}

function templateItem(root: Toolbar, name: string): HTMLButtonElement {
    const host = [...shadow(root).querySelectorAll('platform-button.template-item')].find((node) => {
        return node instanceof HTMLElement && node.textContent !== null && node.textContent.includes(name);
    });
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) throw new Error(`template ${name} required`);
    const found = host.shadowRoot.querySelector('button');
    if (!(found instanceof HTMLButtonElement)) throw new Error(`template face ${name} required`);
    return found;
}

function readRecord(event: Event, field: string): string {
    if (!(event instanceof CustomEvent)) throw new Error('toolbar event required');
    const detail: unknown = event.detail;
    if (typeof detail !== 'object' || detail === null) throw new Error(`toolbar ${field} required`);
    const found = Object.entries(detail).find(([key]) => key === field);
    if (found === undefined) throw new Error(`toolbar ${field} required`);
    const value = found[1];
    if (typeof value !== 'string' || value.length === 0) throw new Error(`toolbar ${field} required`);
    return value;
}

async function shoot(path: string): Promise<void> {
    const panel = shadow(toolbar()).querySelector('.template-menu');
    if (!(panel instanceof HTMLElement)) throw new Error('template menu required');
    const box = panel.getBoundingClientRect();
    if (box.width < 240 || box.height < 120 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`template clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('evaluation template disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        bootstrapTestBus();
        seedFlows();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('занятый шаблон берёт общую непрозрачность и не создаёт case', async () => {
        const created: string[] = [];
        const scopes: string[] = [];
        const options: Array<{ trials: number; maxConcurrency: number }> = [];
        const runs: number[] = [];
        const cancels: string[] = [];
        await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <flows-evaluation-run-toolbar
                    branch-id="main"
                    .selectedSuite=${{ name: 'Ночные проверки' }}
                    .selectedCase=${{ name: 'Ответ содержит цену' }}
                    .caseTemplates=${TEMPLATES}
                    run-scope="suite"
                    trials="1"
                    max-concurrency="1"
                    @template-create-request=${(event: Event) => { created.push(readRecord(event, 'template_id')); }}
                    @scope-change=${(event: Event) => { scopes.push(readRecord(event, 'scope')); }}
                    @options-change=${(event: Event) => {
                        if (!(event instanceof CustomEvent)) throw new Error('options event required');
                        const detail: unknown = event.detail;
                        if (typeof detail !== 'object' || detail === null) throw new Error('options required');
                        if (!('trials' in detail) || typeof detail.trials !== 'number') throw new Error('trials required');
                        if (!('max_concurrency' in detail) || typeof detail.max_concurrency !== 'number') throw new Error('concurrency required');
                        options.push({ trials: detail.trials, maxConcurrency: detail.max_concurrency });
                    }}
                    @run-request=${() => { runs.push(1); }}
                    @cancel-request=${(event: Event) => { cancels.push(readRecord(event, 'run_id')); }}
                ></flows-evaluation-run-toolbar>
            </div>
        `);

        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('template opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const bar = toolbar();
        await elementUpdated(bar);
        seedFlows();
        await waitUntil(() => {
            return [...shadow(bar).querySelectorAll('platform-button')].some((node) => {
                return node.textContent !== null && (node.textContent.includes('Шаблоны') || node.textContent.includes('evaluation.templates.button'));
            });
        }, 'templates button', { timeout: 3000 });
        seedFlows();
        await waitUntil(() => {
            return [...shadow(bar).querySelectorAll('platform-button')].some((node) => {
                return node.textContent !== null && node.textContent.includes('Шаблоны');
            });
        }, 'templates ru', { timeout: 3000 });
        platformFace(bar, 'Шаблоны').click();
        await elementUpdated(bar);
        await waitUntil(() => {
            const title = shadow(bar).querySelector('.template-menu-title strong');
            return title instanceof HTMLElement && title.textContent === 'Добавить case из шаблона';
        }, 'template menu ru', { timeout: 3000 });

        const price = templateItem(bar, 'Ответ содержит цену');
        const leak = templateItem(bar, 'Без утечки данных');
        expect(price.disabled).to.equal(false);
        expect(getComputedStyle(price).opacity).to.equal('1');
        expect(shadow(bar).querySelectorAll('platform-button.template-item').length).to.equal(2);
        expect(shadow(bar).textContent).not.to.contain('Скрытый шаблон');
        const menu = shadow(bar).querySelector('.template-menu');
        if (!(menu instanceof HTMLElement)) throw new Error('template menu required');
        expect(getComputedStyle(menu).paddingTop).to.equal('8px');
        expect(getComputedStyle(menu).paddingLeft).to.equal('8px');
        await shoot(READY_SHOT);

        bar.busy = true;
        await elementUpdated(bar);
        await waitUntil(() => getComputedStyle(templateItem(bar, 'Ответ содержит цену')).opacity === mutedOpacity, 'templates faded', { timeout: 1000 });
        expect(templateItem(bar, 'Ответ содержит цену').disabled).to.equal(true);
        expect(templateItem(bar, 'Без утечки данных').disabled).to.equal(true);
        expect(getComputedStyle(templateItem(bar, 'Без утечки данных')).cursor).to.equal('not-allowed');
        expect(platformFace(bar, 'Шаблоны').disabled).to.equal(true);
        expect(platformFace(bar, 'Запустить').disabled).to.equal(true);
        templateItem(bar, 'Ответ содержит цену').click();
        expect(created).to.deep.equal([]);
        expect(shadow(bar).querySelector('.template-menu')).to.not.equal(null);
        await shoot(BUSY_SHOT);

        bar.busy = false;
        await elementUpdated(bar);
        await waitUntil(() => getComputedStyle(templateItem(bar, 'Без утечки данных')).opacity === '1', 'templates restored', { timeout: 1000 });
        leak.click();
        await elementUpdated(bar);
        expect(created).to.deep.equal(['safety']);
        expect(shadow(bar).querySelector('.template-menu')).to.equal(null);

        platformFace(bar, 'Шаблоны').click();
        await elementUpdated(bar);
        const close = [...shadow(bar).querySelectorAll('platform-button')].find((node) => {
            return node instanceof HTMLElement && node.getAttribute('aria-label') === 'Закрыть';
        });
        if (!(close instanceof HTMLElement) || close.shadowRoot === null) throw new Error('template close required');
        const closeFace = close.shadowRoot.querySelector('button');
        if (!(closeFace instanceof HTMLButtonElement)) throw new Error('template close face required');
        closeFace.click();
        await elementUpdated(bar);
        expect(shadow(bar).querySelector('.template-menu')).to.equal(null);

        const caseSegment = shadow(bar).querySelector('platform-segmented-control');
        if (!(caseSegment instanceof HTMLElement) || caseSegment.shadowRoot === null) throw new Error('scope control required');
        const caseButton = [...caseSegment.shadowRoot.querySelectorAll('button.segment')].find((node) => {
            return node instanceof HTMLButtonElement && node.getAttribute('aria-label') === 'Case';
        });
        if (!(caseButton instanceof HTMLButtonElement)) throw new Error('case scope required');
        expect(caseButton.disabled).to.equal(false);
        caseButton.click();
        expect(scopes).to.deep.equal(['selected_case']);

        bar.selectedCase = null;
        await elementUpdated(bar);
        const scopeHost = shadow(bar).querySelector('platform-segmented-control');
        if (!(scopeHost instanceof HTMLElement) || scopeHost.shadowRoot === null) throw new Error('scope control required');
        const lockedCase = [...scopeHost.shadowRoot.querySelectorAll('button.segment')].find((node) => {
            return node instanceof HTMLButtonElement && node.getAttribute('aria-label') === 'Case';
        });
        if (!(lockedCase instanceof HTMLButtonElement)) throw new Error('locked case scope required');
        expect(lockedCase.disabled).to.equal(true);
        await waitUntil(() => getComputedStyle(lockedCase).opacity === mutedOpacity, 'case scope faded', { timeout: 1000 });
        expect(getComputedStyle(lockedCase).opacity).to.equal(mutedOpacity);
        lockedCase.click();
        expect(scopes).to.deep.equal(['selected_case']);

        const down = [...shadow(bar).querySelectorAll('platform-button')].filter((node) => {
            return node instanceof HTMLElement && node.getAttribute('aria-label') === 'Trials';
        });
        if (down.length !== 2) throw new Error('trial steppers required');
        const trialDown = down[1];
        if (!(trialDown instanceof HTMLElement) || trialDown.shadowRoot === null) throw new Error('trial down required');
        const trialDownFace = trialDown.shadowRoot.querySelector('button');
        if (!(trialDownFace instanceof HTMLButtonElement)) throw new Error('trial down face required');
        trialDownFace.click();
        expect(options).to.deep.equal([{ trials: 1, maxConcurrency: 1 }]);
        const trialUp = down[0];
        if (!(trialUp instanceof HTMLElement) || trialUp.shadowRoot === null) throw new Error('trial up required');
        const trialUpFace = trialUp.shadowRoot.querySelector('button');
        if (!(trialUpFace instanceof HTMLButtonElement)) throw new Error('trial up face required');
        trialUpFace.click();
        expect(options[1]).to.deep.equal({ trials: 2, maxConcurrency: 1 });

        platformFace(bar, 'Запустить').click();
        expect(runs).to.deep.equal([1]);

        bar.selectedRun = { run_id: 'run-7', state: 'running', total_cases: 4, passed_cases: 1, failed_cases: 0 };
        await elementUpdated(bar);
        expect(shadow(bar).querySelector('.status-pill')?.textContent).to.contain('running');
        platformFace(bar, 'Отменить').click();
        expect(cancels).to.deep.equal(['run-7']);

        bar.selectedRun = { state: 'running' };
        await elementUpdated(bar);
        platformFace(bar, 'Отменить').click();
        expect(cancels).to.deep.equal(['run-7']);

        bar.selectedSuite = null;
        bar.selectedRun = null;
        await elementUpdated(bar);
        expect(shadow(bar).querySelector('.title')?.textContent).to.equal('Выберите suite');
        expect(platformFace(bar, 'Шаблоны').disabled).to.equal(true);
        expect(platformFace(bar, 'Запустить').disabled).to.equal(true);
        platformFace(bar, 'Запустить').click();
        expect(runs).to.deep.equal([1]);
    });
});
