import { expect, fixture, html, elementUpdated, waitUntil } from '../../../../frontend_core/browser/helpers/render.js';
import { qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('enum / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('enum', ['platform-field-enum', 'input'], { values: ['A', 'B'] });
    expect(control.matches(':disabled')).to.be.true;
});

it('enum / remote search keeps the committed value on blur even for an exact ID', async () => {
    resetPlatformState();
    bootstrapTestBus();
    const searches: string[] = [];
    const changes: string[] = [];
    const field = await fixture<TestEl>(html`
        <platform-field type="enum" mode="edit" label="Customer" value="first"
            .config=${{ remote: true, valueLabel: 'ID', values: [
                { value: 'first', label: 'First customer' }, { value: 'second', label: 'Second customer' },
            ] }}
            @enum-search=${(event: CustomEvent) => searches.push(event.detail.query)}
            @change=${(event: CustomEvent) => changes.push(event.detail.value)}></platform-field>
    `);
    const input = qs(shadow(qs(shadow(field), 'platform-field-enum')), 'input');
    input.focus();
    expect(searches).to.deep.equal([]);
    input.click();
    await elementUpdated(field);
    input.value = 'second';
    input.dispatchEvent(new InputEvent('input', { bubbles: true }));
    expect(searches).to.deep.equal(['', 'second']);
    input.blur();
    await waitUntil(() => input.value === 'First customer');
    expect(changes).to.deep.equal([]);
    expect(field.value).to.equal('first');
});
