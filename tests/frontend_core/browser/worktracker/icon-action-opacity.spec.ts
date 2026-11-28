/**
 * Кнопка действия задач: выключенное состояние на общей непрозрачности.
 * Обычная, активная, заблокированная и без подписи.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/worktracker/ui/components/worktracker-icon-action.js';

const SHOT = '/tmp/worktracker-icon-action.png';

type ActionEl = HTMLElement & {
    disabled: boolean;
    active: boolean;
    title: string;
    size: number;
    icon: string;
};

function actions(): ActionEl[] {
    return [...document.querySelectorAll('worktracker-icon-action')].filter((el): el is ActionEl => {
        return el instanceof HTMLElement;
    });
}

function byTitle(text: string): ActionEl {
    const el = actions().find((item) => item.title === text);
    if (el === undefined || el.shadowRoot === null) {
        throw new Error(`action ${text} required`);
    }
    return el;
}

function buttonOf(el: ActionEl): HTMLButtonElement {
    const button = el.shadowRoot?.querySelector('button');
    if (!(button instanceof HTMLButtonElement)) {
        throw new Error('action button required');
    }
    return button;
}

describe('worktracker icon action opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 800, height: 480 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заблокированная кнопка тусклее и не шлёт действие', async () => {
        const fired: string[] = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <platform-island style="display:block;width:280px;">
                    <div style="display:flex;gap:var(--space-2);align-items:center;">
                        <worktracker-icon-action icon="plus" title="New task" disabled @action=${() => { fired.push('new'); }}></worktracker-icon-action>
                        <worktracker-icon-action icon="layers" title="New board" @action=${() => { fired.push('board'); }}></worktracker-icon-action>
                        <worktracker-icon-action icon="settings" title="Board settings" active @action=${() => { fired.push('settings'); }}></worktracker-icon-action>
                        <worktracker-icon-action icon="trash" title="Delete board" disabled active @action=${() => { fired.push('delete'); }}></worktracker-icon-action>
                        <worktracker-icon-action icon="search" title="" .size=${14} @action=${() => { fired.push('search'); }}></worktracker-icon-action>
                    </div>
                </platform-island>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('action opacity probe required');
        await elementUpdated(byTitle('New task'));

        const create = byTitle('New task');
        const board = byTitle('New board');
        const settings = byTitle('Board settings');
        const remove = byTitle('Delete board');
        const search = actions().find((item) => item.title === '');
        if (search === undefined || search.shadowRoot === null) throw new Error('untitled action required');

        expect(create.hasAttribute('disabled')).to.equal(true);
        expect(remove.hasAttribute('disabled')).to.equal(true);
        expect(remove.hasAttribute('active')).to.equal(true);
        expect(settings.hasAttribute('active')).to.equal(true);
        expect(getComputedStyle(buttonOf(board)).opacity).to.equal('1');
        expect(getComputedStyle(buttonOf(create)).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(buttonOf(remove)).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(buttonOf(create).getAttribute('aria-label')).to.equal('New task');
        expect(buttonOf(search).getAttribute('aria-label')).to.equal('');
        expect(search.size).to.equal(14);
        expect(buttonOf(search).querySelector('platform-icon')?.getAttribute('size')).to.equal('14');
        expect(getComputedStyle(buttonOf(board)).width).to.equal('32px');
        expect(getComputedStyle(buttonOf(board)).height).to.equal('32px');

        buttonOf(create).click();
        buttonOf(remove).click();
        await elementUpdated(create);
        expect(fired).to.deep.equal([]);
        buttonOf(board).click();
        buttonOf(settings).click();
        buttonOf(search).click();
        expect(fired).to.deep.equal(['board', 'settings', 'search']);

        const island = document.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('action island required');
        const box = island.getBoundingClientRect();
        if (box.width < 160 || box.height < 40 || box.bottom > window.innerHeight) {
            throw new Error(`action clip ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
        void stage;
    });
});
