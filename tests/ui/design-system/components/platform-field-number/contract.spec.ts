import { checkFieldFeedback } from '../../helpers/field-feedback.js';
import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { qs, shadow } from '../../../../frontend_core/browser/helpers/dom.js';
import type { PlatformFieldNumber } from '@platform/lib/components/fields/platform-field-number.js';
import '@platform/lib/components/fields/platform-field-number.js';

it('number / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('number', ['platform-field-number', 'input']);
    expect(control.matches(':disabled')).to.be.true;
});
it('integer / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('integer', ['platform-field-number', 'input']);
    expect(control.matches(':disabled')).to.be.true;
});

describe('platform-field-number', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('increments once per activation and preserves precision on keyboard decrement', async () => {
        const field = await fixture<PlatformFieldNumber>(html`
            <platform-field-number mode="edit" .value=${1.23} aria-label="Количество"></platform-field-number>
        `);
        const root = shadow(field);
        const input = qs<HTMLInputElement>(root, 'input');
        const up = qs<HTMLButtonElement>(root, '.field-pill-number-spin-btn-up');
        const changes: Array<PlatformFieldNumber["value"]> = [];
        field.addEventListener('change', () => changes.push(field.value));
        up.click();
        await elementUpdated(field);
        expect(input.value).to.equal('1.33');
        input.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true, cancelable: true}));
        await elementUpdated(field);
        expect(input.value).to.equal('1.23');
        expect(changes).to.deep.equal([1.33, 1.23]);
    });

    it('ignores disabled and composing input and rejects unsafe integer steps', async () => {
        const field = await fixture<PlatformFieldNumber>(html`
            <platform-field-number mode="edit" integer .value=${Number.MAX_SAFE_INTEGER}></platform-field-number>
        `);
        const root = shadow(field);
        const input = qs<HTMLInputElement>(root, 'input');
        let changes = 0;
        field.addEventListener('change', () => { changes++; });
        qs<HTMLButtonElement>(root, '.field-pill-number-spin-btn-up').click();
        input.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', isComposing: true}));
        field.disabled = true;
        await elementUpdated(field);
        qs<HTMLButtonElement>(root, '.field-pill-number-spin-btn-down').click();
        expect(changes).to.equal(0);
        expect(field.value).to.equal(Number.MAX_SAFE_INTEGER);
    });
});
