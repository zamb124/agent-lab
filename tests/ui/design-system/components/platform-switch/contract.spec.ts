/**
 * platform-switch — L1 contract: регистрация, переключение, подпись как часть
 * зоны нажатия.
 */
import { fixture, html, expect, elementUpdated, oneEvent } from '../../../../frontend_core/browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import '@platform/lib/components/platform-switch.js';
import { sendKeys } from '@web/test-runner-commands';
import { shadowQuery } from '../../helpers/shadow-dom.js';
import type { TestEl } from '../../../../frontend_core/browser/helpers/dom.js';

describe('platform-switch', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('registers custom element', async () => {
        expect(customElements.get('platform-switch')).to.exist;
    });

    it('переключается по нажатию и отдаёт новое значение', async () => {
        const el = await fixture<TestEl>(html`<platform-switch label="Доступ по ссылке"></platform-switch>`);
        await elementUpdated(el);

        const changed = oneEvent(el, 'change');
        shadowQuery(el, '.switch').click();
        const event = await changed;

        expect(event.detail.value).to.equal(true);
        expect(el.checked).to.equal(true);
    });

    it('подпись и пробел активируют одну кнопку, откат снаружи не порождает change', async () => {
        const values: boolean[] = [];
        const el = await fixture<TestEl>(html`<platform-switch label="Доступ"
            @change=${(event: CustomEvent<{ value: boolean }>) => values.push(event.detail.value)}
        ></platform-switch>`);
        const button = shadowQuery(el, 'button[role="switch"]');
        const label = shadowQuery(el, '.label');
        expect(button.contains(label)).to.be.true;
        button.focus();
        await sendKeys({ press: 'Space' });
        await elementUpdated(el);
        expect(button.getAttribute('aria-checked')).to.equal('true');
        el.checked = false;
        await elementUpdated(el);
        expect(button.getAttribute('aria-checked')).to.equal('false');
        expect(el.shadowRoot?.activeElement).to.equal(button);
        label.click();
        expect(values).to.deep.equal([true, true]);
    });

    it('клик по подписи переключает так же, как по самому тумблеру', async () => {
        const el = await fixture<TestEl>(html`<platform-switch label="Доступ по ссылке"></platform-switch>`);
        await elementUpdated(el);

        shadowQuery(el, '.label').click();
        await elementUpdated(el);

        expect(el.checked).to.equal(true);
    });

    it('выключенный тумблер не реагирует ни на тумблер, ни на подпись', async () => {
        const el = await fixture<TestEl>(html`<platform-switch disabled label="Доступ по ссылке"></platform-switch>`);
        await elementUpdated(el);

        shadowQuery(el, '.switch').click();
        shadowQuery(el, '.label').click();
        await elementUpdated(el);

        expect(el.checked).to.equal(false);
    });
});
