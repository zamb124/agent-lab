import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('text / textarea exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('text', ['platform-field-text', 'textarea']);
    expect(control.matches(':disabled')).to.be.true;
});
