/**
 * Индикатор задачи в шапке flow: без права отмены кнопка на общей непрозрачности.
 * Со стопом клик шлёт отмену, без активной задачи кнопки нет.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/flow-ui/components/flow-ui-task-controls.js';

const RUNNING_SHOT = '/tmp/task-controls-running.png';
const STOP_SHOT = '/tmp/task-controls-stop.png';
const FLOW_TOKENS_HREF = '/core/frontend/static/lib/flow-ui/shell/tokens.css';

type TaskControls = HTMLElement & {
    active: boolean;
    waiting: boolean;
    canCancel: boolean;
    locale: string;
    updateComplete: Promise<boolean>;
};

function isTaskControls(el: Element): el is TaskControls {
    return el instanceof HTMLElement
        && 'active' in el
        && typeof el.active === 'boolean'
        && 'canCancel' in el
        && typeof el.canCancel === 'boolean'
        && 'locale' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function controls(): TaskControls {
    const el = document.querySelector('flow-ui-task-controls');
    if (el === null || !isTaskControls(el)) throw new Error('task controls required');
    return el;
}

function taskButton(root: TaskControls): HTMLButtonElement {
    const button = shadow(root).querySelector('button.task-run-control');
    if (!(button instanceof HTMLButtonElement)) throw new Error('task button required');
    return button;
}

function loadFlowTokens(): Promise<void> {
    const existing = document.querySelector(`link[rel="stylesheet"][href="${FLOW_TOKENS_HREF}"]`);
    if (existing instanceof HTMLLinkElement) return Promise.resolve();
    return new Promise((resolve, reject) => {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = FLOW_TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`flow tokens: ${FLOW_TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 280 || box.height < 60 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`task clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('task controls opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await loadFlowTokens();
        await setViewport({ width: 1100, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
        document.documentElement.lang = 'ru';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('ответ без отмены гасит кнопку общей непрозрачностью', async () => {
        let cancels = 0;
        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="padding:24px;">
                <platform-island data-shot="task" style="display:block;width:640px;">
                    <div style="display:flex;align-items:center;justify-content:space-between;min-height:52px;gap:6px;">
                        <span style="font-weight:650;font-size:14px;letter-spacing:-0.01em;">Сессия верфи</span>
                        <flow-ui-task-controls locale="ru" @task-cancel=${() => { cancels += 1; }}></flow-ui-task-controls>
                    </div>
                </platform-island>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('task opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = controls();
        await elementUpdated(root);
        expect(shadow(root).querySelector('button')).to.equal(null);

        const island = document.querySelector('platform-island[data-shot="task"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('task island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        root.active = true;
        await elementUpdated(root);
        const running = taskButton(root);
        expect(running.disabled).to.equal(true);
        expect(running.getAttribute('aria-label')).to.equal('Агент отвечает…');
        expect(running.getAttribute('aria-busy')).to.equal('true');
        expect(getComputedStyle(running).width).to.equal('36px');
        expect(getComputedStyle(running).height).to.equal('36px');
        expect(getComputedStyle(running).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(running).cursor).to.equal('default');
        expect(shadow(root).querySelector('.stop')).to.equal(null);
        const ring = shadow(root).querySelector('.ring');
        if (!(ring instanceof HTMLElement)) throw new Error('task ring required');
        running.click();
        expect(cancels).to.equal(0);
        await shoot(island, RUNNING_SHOT);

        root.canCancel = true;
        await elementUpdated(root);
        const stop = taskButton(root);
        expect(stop.disabled).to.equal(false);
        expect(stop.getAttribute('aria-label')).to.equal('Остановить ответ');
        expect(getComputedStyle(stop).opacity).to.equal('1');
        const mark = shadow(root).querySelector('.stop');
        if (!(mark instanceof HTMLElement)) throw new Error('stop mark required');
        expect(getComputedStyle(mark).width).to.equal('10px');
        expect(getComputedStyle(mark).height).to.equal('10px');
        stop.click();
        expect(cancels).to.equal(1);
        await shoot(island, STOP_SHOT);

        root.locale = 'en';
        await elementUpdated(root);
        expect(taskButton(root).getAttribute('aria-label')).to.equal('Stop response');
        root.canCancel = false;
        await elementUpdated(root);
        expect(taskButton(root).getAttribute('aria-label')).to.equal('Agent is responding…');
        expect(taskButton(root).disabled).to.equal(true);
        expect(getComputedStyle(taskButton(root)).opacity).to.equal(mutedOpacity);

        root.waiting = true;
        await elementUpdated(root);
        expect(shadow(root).querySelector('button')).to.equal(null);
        root.canCancel = true;
        await elementUpdated(root);
        expect(taskButton(root).getAttribute('aria-label')).to.equal('Cancel task');
        expect(taskButton(root).hasAttribute('aria-busy')).to.equal(false);
        expect(shadow(root).querySelector('.ring')).to.equal(null);
        taskButton(root).click();
        expect(cancels).to.equal(2);

        root.active = false;
        await elementUpdated(root);
        expect(shadow(root).querySelector('button')).to.equal(null);
    });
});
