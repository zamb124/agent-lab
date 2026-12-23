import { expect, it } from 'vitest';
import { limitInput, validDailyAmount } from '../../../../apps/frontend/ui/_helpers/router-key.js';

it.each([
    [20.5, '20.5'],
    ['20.50', '20.50'],
    [1e-8, '0.00000001'],
    ['9999999999.99999999', '9999999999.99999999'],
] as const)('keeps the Router daily limit %s editable without losing precision', (amount, expected) => {
    const input = limitInput(amount);
    expect(input).toBe(expected);
    expect(validDailyAmount(input)).toBe(true);
});

it('leaves absent project and key limits blank', () => {
    expect(limitInput(null)).toBe('');
    expect(limitInput(undefined)).toBe('');
});
