import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/fields/platform-field-external-refs.js';

describe('platform-field-external-refs', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('shows only current integration records and never offers edits', async () => {
        const field = await fixture<TestEl>(html`
            <platform-field-external-refs mode="edit" disabled
                .value=${{ networkle: { record_id: 'ABC', raw_version: 0 }, broken: null }}
            ></platform-field-external-refs>`);
        const root = shadow(field);
        expect(root.querySelectorAll('.card')).to.have.length(1);
        expect(qs(root, '.provider').textContent).to.equal('networkle');
        expect(Array.from(root.querySelectorAll('.v'), el => el.textContent)).to.deep.equal(['ABC', '0']);
        expect(root.querySelector('input, button, a, textarea, [contenteditable]')).to.equal(null);
        expect(qs(root, '.readonly-hint').textContent?.trim()).not.to.equal('');
        field.value = { stock: { record_id: 'XYZ' } };
        await elementUpdated(field);
        expect(root.textContent).not.to.include('ABC');
        expect(qs(root, '.provider').textContent).to.equal('stock');
        field.value = {};
        await elementUpdated(field);
        expect(root.querySelector('.card')).to.equal(null);
        expect(qs(root, '.field-pill-empty').textContent?.trim()).not.to.equal('');
    });
});
