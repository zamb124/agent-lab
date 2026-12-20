import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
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

it('keeps long tags inside narrow fields, with space around each chip and focus after removal', async function () {
    this.timeout(15_000);
    resetPlatformState();
    bootstrapTestBus();
    await ensureTokensLoaded();
    const values = ['q4-plan', 'Задача', 'БезПробелов'.repeat(9)];
    const field = await fixture<TestEl>(html`<platform-field style="display:block;width:280px"
        mode="edit" type="array" label="Теги" .value=${values}></platform-field>`);
    const array = qs(shadow(field), 'platform-field-array');
    const tags = qs(shadow(array), 'tag-input');
    const root = shadow(tags);
    const row = qs(root, '.tag-container');
    const chip = qs(root, '.tag');
    const remove = qs(root, '.tag-remove');
    expect(row.scrollWidth).to.be.at.most(row.clientWidth);
    const inset = parseFloat(getComputedStyle(chip, '::before').top);
    expect(chip.getBoundingClientRect().top + inset - row.getBoundingClientRect().top).to.be.at.least(6);
    expect(remove.getAttribute('aria-label')).to.include('q4-plan');
    const min = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
    expect(remove.offsetHeight).to.be.at.least(min);
    expect(remove.offsetWidth).to.be.at.least(min);
    row.click();
    expect(root.activeElement).to.equal(qs(root, 'input'));
    remove.focus();
    remove.click();
    await elementUpdated(field);
    expect(tags.tags).to.deep.equal(values.slice(1));
    expect(root.activeElement).to.equal(qs(root, 'input'));
    field.mode = 'view';
    await elementUpdated(field);
    const view = shadow(qs(shadow(field), 'platform-field-array'));
    expect(view.querySelector('button')).to.equal(null);
    const chips = qs(view, '.view-chips');
    expect(chips.scrollWidth).to.be.at.most(chips.clientWidth);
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
