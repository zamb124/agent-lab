import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('boolean / button exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('boolean', ['platform-field-boolean', 'platform-switch', 'button']);
    expect(control.matches(':disabled')).to.be.true;
});
