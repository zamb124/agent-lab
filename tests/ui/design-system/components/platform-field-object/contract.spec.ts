import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('object / textarea exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('object', ['platform-field-object', 'textarea']);
    expect(control.matches(':disabled')).to.be.true;
});

it('keeps JSON edits and selection through validation, then resets on a new record', async () => {
    resetPlatformState();
    bootstrapTestBus();
    const field = await fixture<TestEl>(html`
        <platform-field mode="edit" type="object" label="Данные"></platform-field>`);
    const inner = qs(shadow(field), 'platform-field-object');
    const area = qs<HTMLTextAreaElement>(shadow(inner), 'textarea');
    const values: unknown[] = [];
    field.addEventListener('change', e => values.push((e as CustomEvent).detail.value));
    const edit = async (text: string) => {
        area.value = text;
        area.setSelectionRange(2, 3);
        area.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(field);
        await elementUpdated(inner);
        expect(area.value).to.equal(text);
        expect([area.selectionStart, area.selectionEnd]).to.deep.equal([2, 3]);
    };
    area.focus();
    await edit('{"a":1}');
    await edit('{"a":}');
    expect(values).to.deep.equal([{a: 1}]);
    expect(area.getAttribute('aria-invalid')).to.equal('true');
    expect(area.getAttribute('aria-description')).to.equal(qs(shadow(inner), '[role=alert]').textContent);
    field.value = {b: 2};
    await elementUpdated(field);
    expect(JSON.parse(area.value)).to.deep.equal({b: 2});
    expect(area.hasAttribute('aria-invalid')).to.be.false;
    expect(shadow(inner).querySelector('[role=alert]')).to.equal(null);
    expect(values).to.have.length(1);
});
