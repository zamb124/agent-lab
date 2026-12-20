import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('enum / input exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('enum', ['platform-field-enum', 'input'], { values: ['A', 'B'] });
    expect(control.matches(':disabled')).to.be.true;
});
