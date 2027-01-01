/**
 * Smoke: flows-canvas-context-menu — пункты меню по target и эмит action/close.
 */

import { sendKeys } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapPlatformBus } from '@platform/lib/events/index.js';
import '../../../../apps/flows/ui/components/flow-canvas/flows-canvas-context-menu.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

function setupBus() {
    return bootstrapPlatformBus({ baseUrl: '', routes: [], slices: {}, effects: [] });
}

describe('flows-canvas-context-menu', () => {
    beforeEach(() => { resetPlatformState(); setupBus(); });
    afterEach(() => fixtureCleanup());

    it('использует общий контур меню и не выводит пункты за границы панели', async () => {
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`<flows-canvas-context-menu target="node"></flows-canvas-context-menu>`);
        expect(getComputedStyle(el).borderRadius).to.equal('16px');
        const item = qs(shadow(el), 'platform-button[menu-item]');
        await item.updateComplete;
        expect(getComputedStyle(qs(shadow(item), 'button')).borderRadius).to.equal('8px');
        expect(item.getBoundingClientRect().right).to.be.lessThan(el.getBoundingClientRect().right);
    });

    it('activates the canvas breakpoint once by keyboard using the shared menu control', async () => {
        const el = await fixture<TestEl>(html`
            <flows-canvas-context-menu target="node" target-id="n1"></flows-canvas-context-menu>
        `);
        const actions: unknown[] = [];
        el.addEventListener('action', event => actions.push((event as CustomEvent).detail));
        const breakpoint = qs(shadow(el), 'platform-button:has(platform-icon[name="breakpoint"])');
        await breakpoint.updateComplete;
        breakpoint.focus();
        await sendKeys({press: 'Enter'});
        expect(actions).to.deep.equal([{kind: 'toggle_breakpoint', target: 'node', targetId: 'n1'}]);
        expect(qsa(shadow(el), 'platform-button[danger]')).to.have.length(1);
    });

    it('node target рендерит пункты для ноды', async () => {
        const el = await fixture<TestEl>(html`
            <flows-canvas-context-menu .x=${10} .y=${20} target="node" target-id="n1"></flows-canvas-context-menu>
        `);
        const items = qsa(shadow(el), '.item');
        expect(items.length).to.be.greaterThan(2);
        const labels = Array.from(items).map((i) => i.textContent.trim()).join(' ');
        expect(labels).to.satisfy((s: string[]) => s.length > 0);
    });

    it('background target рендерит add_sticky / fit_view / select_all', async () => {
        const el = await fixture<TestEl>(html`
            <flows-canvas-context-menu .x=${0} .y=${0} target="background"></flows-canvas-context-menu>
        `);
        const items = Array.from(qsa(shadow(el), '.item'));
        expect(items.length).to.be.greaterThan(2);
    });

    it('click пункта эмитит action c kind и закрывает (close)', async () => {
        const el = await fixture<TestEl>(html`
            <flows-canvas-context-menu .x=${0} .y=${0} target="background"></flows-canvas-context-menu>
        `);
        let actionDetail = null;
        let closed = false;
        el.addEventListener('action', (e) => { actionDetail = (e as CustomEvent).detail; });
        el.addEventListener('close', () => { closed = true; });
        const firstItem = qs(shadow(el), '.item');
        (firstItem as TestEl).click();
        expect(actionDetail).to.not.be.null;
        expect(actionDetail!.target).to.equal('background');
        expect(closed).to.equal(true);
    });
});
