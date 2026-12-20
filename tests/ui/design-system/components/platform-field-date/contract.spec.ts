import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { checkFieldFeedback } from '../../helpers/field-feedback.js';

it('date / .trigger exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('date', ['platform-field-date', 'platform-date-picker', '.trigger']);
    expect(control.matches(':disabled')).to.be.true;
});
it('datetime / .trigger exposes feedback, keeps focus, and disables the native control', async () => {
    const control = await checkFieldFeedback('datetime', ['platform-field-date', 'platform-date-picker', '.trigger']);
    expect(control.matches(':disabled')).to.be.true;
});
