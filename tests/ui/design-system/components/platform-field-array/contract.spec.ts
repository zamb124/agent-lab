import { qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('array / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('array', ['platform-field-array', 'tag-input', 'input']);
    expect(control.matches(':disabled')).to.be.true;
});
it('array / select exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('array', ['platform-field-array', 'select'], { allowed_values: ['A', 'B'] });
    expect(control.matches(':disabled')).to.be.true;
});

it('keeps a pending tag on disable without committing blur or a composing Enter', async () => {
    resetPlatformState();
    bootstrapTestBus();
    const field = await fixture<TestEl>(html`
        <platform-field mode="edit" type="array" label="Теги" .value=${['first']}></platform-field>`);
    const tags = qs(shadow(qs(shadow(field), 'platform-field-array')), 'tag-input');
    const input = qs<HTMLInputElement>(shadow(tags), 'input');
    const remove = qs<HTMLButtonElement>(shadow(tags), 'button');
    const changes: unknown[] = [];
    field.addEventListener('change', event => changes.push((event as CustomEvent).detail.value));
    input.focus();
    input.value = 'Черновик';
    input.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', isComposing:true}));
    field.disabled = true;
    await elementUpdated(field);
    remove.click();
    expect(remove.disabled).to.be.true;
    expect(changes).to.be.empty;
    field.disabled = false;
    await elementUpdated(field);
    expect(qs(shadow(tags), 'input')).to.equal(input);
    expect(input.value).to.equal('Черновик');
    input.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'}));
    expect(changes).to.deep.equal([['first', 'черновик']]);
});
