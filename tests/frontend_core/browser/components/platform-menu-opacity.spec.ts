/**
 * Меню: выключенный пункт на общей непрозрачности.
 * Опасное выключенное, длинная подпись, пустое меню и компактный вид.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/platform-menu.js';
import type { PlatformMenuItem } from '@platform/lib/components/platform-menu.js';

const SHOT = '/tmp/platform-menu-disabled.png';
const SHOT_EMPTY = '/tmp/platform-menu-empty.png';
const SHOT_COMPACT = '/tmp/platform-menu-compact.png';

const LONG = 'Очень длинное название действия которое не помещается в меню';

const ITEMS: PlatformMenuItem[] = [
    { id: 'file', kind: 'section', label: 'File' },
    { id: 'rename', label: 'Rename', icon: 'edit', hint: 'F2' },
    { id: 'pin', label: 'Pin', icon: 'pin', selected: true },
    { id: 'sep', kind: 'separator' },
    { id: 'archive', label: 'Archive', icon: 'archive', disabled: true },
    { id: 'wipe', label: 'Wipe', icon: 'trash', danger: true, disabled: true },
    { id: 'long', label: LONG, hint: 'Shift+L' },
];

type MenuEl = HTMLElement & { items: PlatformMenuItem[]; compact: boolean };

function menu(): MenuEl {
    const el = document.querySelector('platform-menu');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('menu required');
    }
    return el as MenuEl;
}

function item(id: string): HTMLButtonElement {
    const el = menu().shadowRoot?.querySelector(`[data-menu-item="${id}"]`);
    if (!(el instanceof HTMLButtonElement)) throw new Error(`menu item ${id} required`);
    return el;
}

async function shoot(path: string, target: HTMLElement) {
    const box = target.getBoundingClientRect();
    if (box.width < 120 || box.height < 40 || box.bottom > window.innerHeight) {
        throw new Error(`menu clip ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('platform menu disabled opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 800, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('выключенные пункты тусклее, опасный тоже, длинная подпись обрезается', async () => {
        const selected: string[] = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <span id="danger" style="display:none;color:var(--error);"></span>
                <div id="menu-frame" style="width:320px;padding:var(--space-1);border-radius:var(--radius-lg);background:var(--bg-elevated);border:1px solid var(--glass-border-subtle);">
                    <platform-menu
                        aria-label="File actions"
                        .items=${ITEMS}
                        @menu-select=${(event: CustomEvent<{ id?: string }>) => {
                            if (typeof event.detail.id !== 'string') throw new Error('menu id required');
                            selected.push(event.detail.id);
                        }}
                    ></platform-menu>
                </div>
            </div>
        `);
        const muted = document.querySelector('#muted');
        const danger = document.querySelector('#danger');
        if (!(muted instanceof HTMLElement) || !(danger instanceof HTMLElement)) {
            throw new Error('menu probes required');
        }
        await elementUpdated(menu());

        const role = menu().shadowRoot?.querySelector('[role="menu"]');
        if (!(role instanceof HTMLElement)) throw new Error('menu role required');
        expect(role.getAttribute('aria-label')).to.equal('File actions');
        expect(menu().shadowRoot?.querySelector('.section')?.textContent?.trim()).to.equal('File');
        expect(menu().shadowRoot?.querySelectorAll('.separator').length).to.equal(1);

        const rename = item('rename');
        const archive = item('archive');
        const wipe = item('wipe');
        const long = item('long');
        expect(getComputedStyle(rename).opacity).to.equal('1');
        expect(getComputedStyle(archive).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(wipe).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(wipe).color).to.equal(getComputedStyle(danger).color);
        expect(archive.hasAttribute('disabled')).to.equal(true);
        expect(archive.getAttribute('aria-disabled')).to.equal('true');
        expect(item('pin').querySelector('.check')).to.not.equal(null);
        expect(item('rename').querySelector('.hint')?.textContent).to.equal('F2');

        const label = long.querySelector('.label');
        if (!(label instanceof HTMLElement)) throw new Error('long menu label required');
        expect(label.textContent).to.equal(LONG);
        expect(getComputedStyle(label).textOverflow).to.equal('ellipsis');
        expect(label.scrollWidth).to.be.greaterThan(label.clientWidth);

        archive.click();
        wipe.click();
        await elementUpdated(menu());
        expect(selected).to.deep.equal([]);
        rename.click();
        expect(selected).to.deep.equal(['rename']);

        const frame = document.querySelector('#menu-frame');
        if (!(frame instanceof HTMLElement)) throw new Error('menu frame required');
        await shoot(SHOT, frame);
        void stage;
    });

    it('пустое меню показывает слот, компактное уже', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);display:flex;gap:var(--space-4);align-items:flex-start;">
                <div id="empty-frame" style="width:220px;padding:var(--space-1);border-radius:var(--radius-lg);background:var(--bg-elevated);border:1px solid var(--glass-border-subtle);">
                    <platform-menu .items=${[]}>
                        <span slot="empty">No actions</span>
                    </platform-menu>
                </div>
                <span id="compact-pad" style="display:none;padding:var(--space-1) var(--space-2);"></span>
                <div id="compact-frame" style="width:180px;padding:var(--space-1);border-radius:var(--radius-lg);background:var(--bg-elevated);border:1px solid var(--glass-border-subtle);">
                    <platform-menu compact .items=${[
                        { id: 'open', label: 'Open' },
                        { id: 'lock', label: 'Lock', disabled: true },
                        { id: 'long', label: 'Очень длинное компактное действие', disabled: true },
                    ]}></platform-menu>
                </div>
            </div>
        `);
        const menus = [...document.querySelectorAll('platform-menu')];
        const empty = menus[0];
        const compact = menus[1];
        if (!(empty instanceof HTMLElement) || empty.shadowRoot === null
            || !(compact instanceof HTMLElement) || compact.shadowRoot === null) {
            throw new Error('empty and compact menus required');
        }
        expect(empty.shadowRoot?.querySelector('[role="menu"]')).to.equal(null);
        expect(empty.textContent?.trim()).to.equal('No actions');
        expect(compact.hasAttribute('compact')).to.equal(true);
        expect(getComputedStyle(compact).minWidth).to.equal('160px');
        const pad = document.querySelector('#compact-pad');
        const open = compact.shadowRoot?.querySelector('[data-menu-item="open"]');
        const lock = compact.shadowRoot?.querySelector('[data-menu-item="lock"]');
        const long = compact.shadowRoot?.querySelector('[data-menu-item="long"] .label');
        if (!(pad instanceof HTMLElement) || !(open instanceof HTMLElement) || !(lock instanceof HTMLElement) || !(long instanceof HTMLElement)) {
            throw new Error('compact items required');
        }
        expect(getComputedStyle(open).paddingTop).to.equal(getComputedStyle(pad).paddingTop);
        expect(getComputedStyle(open).paddingLeft).to.equal(getComputedStyle(pad).paddingLeft);
        const muted = document.createElement('span');
        muted.style.opacity = 'var(--opacity-disabled)';
        document.body.appendChild(muted);
        expect(getComputedStyle(lock).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(long).textOverflow).to.equal('ellipsis');
        expect(long.scrollWidth).to.be.greaterThan(long.clientWidth);
        const emptyFrame = document.querySelector('#empty-frame');
        const compactFrame = document.querySelector('#compact-frame');
        if (!(emptyFrame instanceof HTMLElement) || !(compactFrame instanceof HTMLElement)) {
            throw new Error('menu frames required');
        }
        await shoot(SHOT_EMPTY, emptyFrame);
        await shoot(SHOT_COMPACT, compactFrame);
        void stage;
    });
});
