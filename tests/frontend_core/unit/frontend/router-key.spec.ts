import { expect, it } from 'vitest';
import { limitInput, readRouterPolicy, validDailyAmount } from '../../../../apps/frontend/ui/_helpers/router-key.js';

it('retains the approved chat publication and rejects grants for other models or methods', () => {
    const policy: Parameters<typeof readRouterPolicy>[0] = {
        project_id: 'support', billing_mode: 'byok', expires_at: '2027-01-01T00:00:00Z',
        grants: { chat: ['chat/completions'], other: ['responses'] },
    };
    const id = 'a'.repeat(64);
    expect(readRouterPolicy({ ...policy, publications: { chat: id } }).publications).toEqual({ chat: id });
    for (const publications of [{}, { chat: 'unknown' }, { other: id }, { missing: id }, { constructor: id }]) {
        expect(() => readRouterPolicy({ ...policy, publications })).toThrow(/publication/);
    }
});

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
