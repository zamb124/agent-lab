import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { PlatformWorkItemPicker } from '@platform/lib/components/platform-work-item-picker.js';

describe('platform-work-item-picker', () => {
    it('accepts selection only through a property', () => {
        expect(customElements.get('platform-work-item-picker')).to.equal(PlatformWorkItemPicker);
        expect(PlatformWorkItemPicker.observedAttributes).not.to.include('choose');
    });
});
