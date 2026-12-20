/**
 * GlassModal / PlatformModal: контракт открытия/закрытия через bus.
 * Прямой this.open = true / new + appendChild — запрещены.
 */

import { setViewport } from '@web/test-runner-commands';
import { html as litHtml } from 'lit';
import { fixture, html, expect, elementUpdated, nextFrame, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { GlassModal, PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-command-palette.js';

import '@platform/lib/components/layout/platform-bottom-sheet.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { waitForPlatformMotion } from '@platform/lib/utils/motion.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

class TestGlassModal extends PlatformModal {
    static modalKind = 'platform.glass_test';
    static i18nNamespace = 'platform';
    override render() { return litHtml`${super.render()}`; }
}
customElements.define('frontend-core-glass-modal', TestGlassModal);
registerModalKind('platform.glass_test', 'frontend-core-glass-modal');

describe('GlassModal/PlatformModal', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    for (const first of [true, false]) {
        it(`Escape closes only the palette and restores modal focus (palette mounted first: ${first})`, async () => {
            const palette = () => fixture<TestEl>(html`<platform-command-palette .provider=${async () => []}></platform-command-palette>`);
            const mounted = first ? await palette() : null;
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
            await elementUpdated(stack);
            const modal = qs(document, 'frontend-core-glass-modal');
            const trigger = document.createElement('input');
            shadow(modal).append(trigger);
            trigger.value = 'draft';
            trigger.focus();
            trigger.setSelectionRange(2, 2);
            const layer = mounted ?? await palette();
            layer.show();
            await elementUpdated(layer);
            const search = qs<HTMLInputElement>(shadow(layer), 'input');
            expect(shadow(layer).activeElement).to.equal(search);
            const escape = (options: KeyboardEventInit = {}) => new KeyboardEvent('keydown', {
                key: 'Escape', bubbles: true, composed: true, cancelable: true, ...options,
            });
            search.dispatchEvent(escape({ isComposing: true }));
            expect(layer.open).to.be.true;
            const consumed = escape();
            consumed.preventDefault();
            search.dispatchEvent(consumed);
            expect(layer.open).to.be.true;
            search.dispatchEvent(escape());
            await elementUpdated(layer);
            await elementUpdated(stack);
            expect(layer.open).to.be.false;
            expect(modal.open).to.be.true;
            expect(shadow(modal).activeElement).to.equal(trigger);
            expect(trigger.selectionStart).to.equal(2);
            trigger.dispatchEvent(escape({ repeat: true }));
            await elementUpdated(stack);
            expect(modal.open).to.be.true;
            trigger.dispatchEvent(escape());
            await waitUntil(() => !modal.isConnected, 'second Escape closes the modal');
        });
    }

    it('keeps Back on a locked sheet, isolates the background and restores the original trigger', async () => {
        const opener = await fixture<TestEl>(html`<button>Open</button>`);
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        opener.focus();
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document, 'frontend-core-glass-modal');
        await elementUpdated(modal);
        expect(shadow(modal).activeElement).to.equal(qs(shadow(modal), '[role="dialog"]'));
        expect(document.documentElement.hasAttribute('data-modal-open')).to.be.true;
        opener.focus();
        expect(document.activeElement).not.to.equal(opener);
        const sheet = await fixture<TestEl>(html`<platform-bottom-sheet open .dismissible=${false}></platform-bottom-sheet>`);
        try {
            window.dispatchEvent(new CustomEvent('linnex-back'));
            qs(shadow(modal), '.modal-scrim').click();
            await elementUpdated(stack);
            expect(sheet.open).to.be.true;
            expect(modal.open).to.be.true;
        } finally {
            sheet.remove();
        }
        expect(document.documentElement.hasAttribute('data-modal-open')).to.be.true;
        window.dispatchEvent(new CustomEvent('linnex-back'));
        await waitUntil(() => !modal.isConnected, 'Back closes the remaining modal');
        expect(document.documentElement.hasAttribute('data-modal-open')).to.be.false;
        expect(document.activeElement).to.equal(opener);
    });

    it('releases portalled layers when their stack leaves and mounts the current state on return', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const parent = stack.parentElement;
        if (!parent) throw new Error('missing stack parent');
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const first = qs(document, 'frontend-core-glass-modal');
        await elementUpdated(first);
        expect(first.parentElement).to.equal(document.body);
        stack.remove();
        expect(first.isConnected).to.be.false;
        expect(document.documentElement.hasAttribute('data-modal-open')).to.be.false;
        parent.appendChild(stack);
        await elementUpdated(stack);
        const second = qs(document, 'frontend-core-glass-modal');
        expect(second).not.to.equal(first);
        expect(second.inert).to.be.false;
        expect(document.querySelectorAll('frontend-core-glass-modal')).to.have.length(1);
    });

    it('PlatformModal — алиас GlassModal', () => {
        expect(PlatformModal).to.equal(GlassModal);
    });

    it('close() без _modalId — throw (защита от прямого монтирования)', async () => {
        const el = await fixture<TestEl>(html`<frontend-core-glass-modal></frontend-core-glass-modal>`);
        expect(() => el.close()).to.throw(/_modalId/);
    });

    it('открытие через UI_MODAL_OPEN → автомонтаж + open=true + _modalId', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: { heading: 'Hi' } });
        await elementUpdated(stack);
        // GlassModal портирует себя в document.body на open, поэтому ищем глобально.
        const modal = qs(document!, 'frontend-core-glass-modal');
        expect(modal).to.exist;
        expect(modal.open).to.be.true;
        expect(modal.heading).to.equal('Hi');
        expect(modal._modalId).to.match(/^modal_/);
    });

    it('close() диспатчит UI_MODAL_CLOSE, затем stack убирает модалку после exit-motion', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-glass-modal');
        expect(modal, 'modal mounted after dispatch').to.exist;
        const id = modal._modalId;
        modal.close();
        await waitUntil(
            () => (getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id) === undefined,
            'modal removed after exit motion',
        );
    });

    it('драг шапки само-завершается при потерянном mouseup (buttons=0) — кнопка close остаётся кликабельной', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-glass-modal');
        expect(modal, 'modal mounted').to.exist;

        const header = qs(shadow(modal), '.modal-header');
        header.dispatchEvent(new MouseEvent('mousedown', { button: 0, buttons: 1, clientX: 400, clientY: 100, bubbles: true, composed: true }));
        await elementUpdated(modal);
        expect(modal._isDragging).to.be.true;

        document.dispatchEvent(new MouseEvent('mousemove', { buttons: 1, clientX: 450, clientY: 140, bubbles: true, composed: true }));
        const panel = qs(shadow(modal), '.modal');
        expect(panel.style.translate).to.equal('50px 40px');
        expect(modal.isUpdatePending).to.be.false;
        const moved = panel.getBoundingClientRect();

        // Потерянный mouseup: кнопка отпущена (buttons=0), но mouseup до document не дошёл.
        document.dispatchEvent(new MouseEvent('mousemove', { buttons: 0, clientX: 500, clientY: 200, bubbles: true, composed: true }));
        await elementUpdated(modal);
        expect(modal._isDragging, 'drag must self-heal on released button').to.be.false;

        expect(panel.style.translate).to.equal('');
        expect(panel.getBoundingClientRect().left).to.be.closeTo(moved.left, 0.5);
        const before = modal._position;
        document.dispatchEvent(new MouseEvent('mousemove', { buttons: 0, clientX: 600, clientY: 260, bubbles: true, composed: true }));
        await elementUpdated(modal);
        expect(modal._position.x, 'modal must not chase cursor after lost mouseup').to.equal(before.x);

        const id = modal._modalId;
        modal.close();
        await waitUntil(
            () => (getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id) === undefined,
            'modal closes after stuck drag healed',
        );
    });

    it('blur окна во время драга шапки завершает жест', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-glass-modal');
        expect(modal, 'modal mounted').to.exist;

        const header = qs(shadow(modal), '.modal-header');
        header.dispatchEvent(new MouseEvent('mousedown', { button: 0, buttons: 1, clientX: 400, clientY: 100, bubbles: true, composed: true }));
        await elementUpdated(modal);
        expect(modal._isDragging).to.be.true;

        window.dispatchEvent(new Event('blur'));
        await elementUpdated(modal);
        expect(modal._isDragging, 'window blur must end the drag').to.be.false;
    });

    it('на телефоне панель прижата к нижнему краю и не наследует позицию перетаскивания', async () => {
        await ensureTokensLoaded();
        const viewport = { width: window.innerWidth, height: window.innerHeight };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document, 'frontend-core-glass-modal');
        modal.setAttribute('skip-enter-motion', '');
        modal._position = { x: 700, y: 300 };
        await elementUpdated(modal);
        try {
            await setViewport({ width: 390, height: 844 });
            const panel = qs(shadow(modal), '.modal');
            const actions = qs(shadow(modal), '.modal-actions');
            expect(actions.offsetHeight).to.equal(0);
            const action = document.createElement('button');
            action.slot = 'actions';
            action.textContent = 'Ok';
            modal.append(action);
            await nextFrame();
            expect(actions.offsetHeight).to.be.greaterThan(0);
            const bounds = panel.getBoundingClientRect();
            expect(bounds.left).to.equal(0);
            expect(bounds.right).to.equal(innerWidth);
            expect(bounds.bottom).to.be.closeTo(innerHeight, 1);
            qs(shadow(modal), '.modal-header').dispatchEvent(new MouseEvent('mousedown', { button: 0 }));
            expect(modal._isDragging).to.equal(false);
        } finally {
            await setViewport(viewport);
        }
    });

    it('в невысоком окне прокручивается содержимое, кнопки остаются внутри панели', async () => {
        await ensureTokensLoaded();
        const viewport = { width: innerWidth, height: innerHeight };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'platform.glass_test', props: { heading: 'Импорт знаний', size: 'xl' },
        });
        await elementUpdated(stack);
        const modal = qs(document, 'frontend-core-glass-modal');
        modal.setAttribute('skip-enter-motion', '');
        const content = document.createElement('div');
        content.slot = 'content';
        content.style.height = '720px';
        const button = document.createElement('button');
        button.slot = 'actions';
        button.textContent = 'Далее';
        button.style.height = '44px';
        modal.append(content, button);
        try {
            await setViewport({ width: 740, height: 360 });
            await elementUpdated(modal);
            const panel = qs(shadow(modal), '.modal');
            const body = qs(shadow(modal), '.modal-content');
            expect(body.scrollHeight).to.be.greaterThan(body.clientHeight);
            const bounds = button.getBoundingClientRect();
            expect(bounds.bottom).to.be.at.most(panel.getBoundingClientRect().bottom);
            expect(bounds.top).to.be.at.least(body.getBoundingClientRect().bottom);
            body.scrollTop = body.scrollHeight;
            expect(body.scrollTop).to.be.greaterThan(0);
            expect(button.getBoundingClientRect().top).to.equal(bounds.top);
        } finally {
            await setViewport(viewport);
        }
    });

    it('toggleFullscreen делает compositor FLIP motion и оставляет fullscreen state', async () => {
        await ensureTokensLoaded();
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.glass_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-glass-modal');
        expect(modal, 'modal mounted after dispatch').to.exist;

        const promise = modal.toggleFullscreen();
        await elementUpdated(modal);
        await nextFrame();
        expect(modal._fullscreenMotionActive).to.be.true;
        await promise;
        await elementUpdated(modal);

        expect(modal._isFullscreen).to.be.true;
        expect(modal._fullscreenMotionActive).to.be.false;
        expect(qs(shadow(modal), '.modal').classList.contains('fullscreen')).to.be.true;
    });

    it('waits for all finite panel animations even if one is cancelled', async () => {
        const panel = await fixture<HTMLElement>(html`<div></div>`);
        const frames = [{ opacity: 0 }, { opacity: 1 }];
        const first = panel.animate(frames, 5000);
        const last = panel.animate(frames, 5000);
        const loop = panel.animate(frames, { duration: 500, iterations: Infinity });
        try {
            let done = false;
            const closing = waitForPlatformMotion(panel).then(() => { done = true; });
            first.cancel();
            await nextFrame();
            expect(done).to.equal(false);
            last.finish();
            await closing;
            expect(loop.playState).to.equal('running');
        } finally {
            loop.cancel();
            last.cancel();
        }
    });
});
