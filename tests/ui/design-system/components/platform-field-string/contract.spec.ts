import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('string / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('string', ['platform-field-string', 'input']);
    expect(control.matches(':disabled')).to.be.true;
});
