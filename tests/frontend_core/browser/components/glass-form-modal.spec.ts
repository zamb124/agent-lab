/**
 * PlatformFormModal: dirty-tracking + closeAfterSave().
 */

import { setViewport } from '@web/test-runner-commands';
import { html as litHtml } from 'lit';
import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { ensureInputVisibleInVisualViewport } from '@platform/lib/utils/ensure-input-visible-in-visual-viewport.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-modal-stack.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

class TestFormModal extends PlatformFormModal {
    static modalKind = 'platform.form_test';
    static i18nNamespace = 'platform';
    override render() { return super.render(); }
}
customElements.define('frontend-core-form-modal', TestFormModal);
registerModalKind('platform.form_test', 'frontend-core-form-modal');

describe('PlatformFormModal', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('reveals a nested field clipped by the modal body when the keyboard opens', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await setViewport({ width: 390, height: 844 });
            const panel = await fixture<TestEl>(html`<div><div style="padding-block:470px 32px"></div></div>`);
            const body = document.createElement('div');
            body.style.cssText = 'height:60dvh;overflow-y:auto';
            body.append(document.createElement('slot'));
            panel.attachShadow({ mode: 'open' }).append(body);
            const field = document.createElement('input');
            qs(panel, 'div').attachShadow({ mode: 'open' }).append(field);
            await setViewport({ width: 390, height: 410 });
            field.focus({ preventScroll: true });
            body.scrollTop = 0;
            expect(field.getBoundingClientRect().bottom).to.be.greaterThan(body.getBoundingClientRect().bottom);
            ensureInputVisibleInVisualViewport(field);
            const bounds = field.getBoundingClientRect();
            expect(bounds.bottom).to.be.at.most(body.getBoundingClientRect().bottom);
            expect(bounds.top).to.be.at.least(body.getBoundingClientRect().top);
            const top = body.scrollTop;
            ensureInputVisibleInVisualViewport(field);
            expect(body.scrollTop).to.equal(top);
        } finally {
            await setViewport(viewport);
        }
    });

    it('keeps one submit action and input on resize, including keyboard submission', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await setViewport({ width: 1024, height: 768 });
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: {} });
            await elementUpdated(stack);
            const modal = qs<TestFormModal>(document, 'frontend-core-form-modal');
            const field = document.createElement('input');
            field.slot = 'content';
            modal.append(field);
            field.value = 'Новая задача';
            let saves = 0;
            modal.handleSubmit = async () => { saves++; };
            modal.requestUpdate();
            await elementUpdated(modal);
            const root = shadow(modal);
            const submit = qs(root, '.form-footer [data-form-submit]');
            expect(submit.textContent?.trim()).to.not.equal('');
            for (const width of [320, 768, 1024]) {
                await setViewport({ width, height: 640 });
                expect(root.querySelectorAll('[data-form-submit]')).to.have.length(1);
                expect(root.querySelector('[data-form-submit]')).to.equal(submit);
                expect(root.querySelector('.header-buttons platform-icon[name="save"]')).to.equal(null);
                expect(qs<HTMLInputElement>(modal, 'input').value).to.equal('Новая задача');
            }
            qs(shadow(submit), 'button').click();
            await elementUpdated(modal);
            expect(saves).to.equal(1);
            Object.defineProperty(modal, 'footerSubmit', {
                value: () => ({ label: 'Создать', disabled: true }),
            });
            modal.requestUpdate();
            await elementUpdated(modal);
            const create = qs(root, '.form-footer platform-button[variant="primary"]');
            expect(create.textContent?.trim()).to.equal('Создать');
            expect(create.hasAttribute('disabled')).to.equal(true);
            const event = new SubmitEvent('submit', { cancelable: true });
            await modal._onSubmit(event);
            expect(event.defaultPrevented).to.equal(true);
            expect(saves).to.equal(1);
            modal.closeAfterSave();
            await waitUntil(() => !modal.isConnected, 'closed');
        } finally {
            await setViewport(viewport);
        }
    });

    it('shows Save only for a form with a submit handler and unlocks after rejection', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: {} });
        await elementUpdated(stack);
        const modal = qs<TestFormModal>(document, 'frontend-core-form-modal');
        expect(shadow(modal).querySelector('[data-form-submit]')).to.equal(null);
        let attempts = 0;
        modal.handleSubmit = async () => {
            attempts++;
            throw new Error('failed');
        };
        modal.requestUpdate();
        await elementUpdated(modal);
        expect(shadow(modal).querySelector('[data-form-submit]')).to.exist;
        const pending = modal._performSave();
        await modal._performSave();
        const failure = await pending.catch((error: unknown) => error);
        expect(failure).to.be.instanceOf(Error);
        expect(attempts).to.equal(1);
        expect(modal.loading).to.equal(false);
        modal.closeAfterSave();
        await waitUntil(() => !modal.isConnected, 'closed');
    });

    it('isDirty по умолчанию false; close() без isDirty закрывает', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-form-modal');
        expect(modal, 'modal mounted').to.exist;
        const id = modal._modalId;
        modal.close();
        await elementUpdated(stack);
        await waitUntil(
            () => (getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id) === undefined,
            'form modal removed after exit motion',
        );
    });

    it('closeAfterSave обнуляет isDirty и закрывает', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: { isDirty: true } });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-form-modal');
        expect(modal, 'modal mounted').to.exist;
        const id = modal._modalId;
        modal.closeAfterSave();
        await elementUpdated(stack);
        expect(modal.isDirty).to.be.false;
        await waitUntil(
            () => (getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id) === undefined,
            'form modal removed after save close motion',
        );
    });

    it('close() при isDirty: platform-confirm, подтверждение снимает модалку со стека', async () => {
        const first = platformConfirm('Discard previous draft?');
        const dialog = qs(document, 'platform-confirm-modal');
        await elementUpdated(dialog);
        qs(shadow(dialog), '.btn-secondary').click();
        await first;
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-form-modal');
        expect(modal, 'modal mounted').to.exist;
        const id = modal._modalId;
        modal.isDirty = true;
        await elementUpdated(modal);
        const closePromise = modal.close();
        await elementUpdated(document.body);
        const confirmEl = qs(document!, 'platform-confirm-modal');
        expect(confirmEl, 'platform-confirm mounted').to.exist;
        expect(confirmEl.open).to.be.true;
        await elementUpdated(confirmEl);
        expect(confirmEl).to.equal(dialog);
        expect(Number(getComputedStyle(confirmEl).zIndex)).to.be.greaterThan(Number(getComputedStyle(modal).zIndex));
        const confirmBtn = qs(shadow(confirmEl), '.btn-danger');
        expect(confirmBtn, 'discard button').to.exist;
        (confirmBtn as TestEl).click();
        await closePromise;
        await elementUpdated(stack);
        await waitUntil(
            () => (getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id) === undefined,
            'dirty form modal removed after discard motion',
        );
    });

    it('close() при isDirty: отмена в platform-confirm оставляет модалку на стеке', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.form_test', props: {} });
        await elementUpdated(stack);
        const modal = qs(document!, 'frontend-core-form-modal');
        expect(modal, 'modal mounted').to.exist;
        const id = modal._modalId;
        modal.isDirty = true;
        await elementUpdated(modal);
        const closePromise = modal.close();
        await elementUpdated(document.body);
        const confirmEl = qs(document!, 'platform-confirm-modal');
        expect(confirmEl, 'platform-confirm mounted').to.exist;
        await elementUpdated(confirmEl);
        const cancelBtn = qs(shadow(confirmEl), '.btn-secondary');
        expect(cancelBtn, 'keep editing button').to.exist;
        (cancelBtn as TestEl).click();
        await closePromise;
        await elementUpdated(stack);
        expect((getPlatformBus().getState() as Record<string, any>).modals.stack.find((m: any) => m.id === id)).to.exist;
    });
});
