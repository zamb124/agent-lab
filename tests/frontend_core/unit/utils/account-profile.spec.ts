import { describe, it, expect } from 'vitest';
import { initialAuthState } from '@platform/lib/events/reducers/auth.js';
import { accountProfile } from '@platform/lib/utils/account-profile.js';

describe('accountProfile', () => {
    const auth = {
        ...initialAuthState,
        user: { company_id: 'other', raw: {
            active_company_id: 'studio', user_id: 'person', first_name: ' Анна ', last_name: 'Белова',
            avatar_url: ' /profile.png ', emails: [' a@example.org '],
        } },
    };
    const companies = [{ company_id: 'studio', name: ' Север ', role: ['owner'] }];

    it('uses the same identity and avatar for both account menus', () => {
        expect(accountProfile(auth, companies)).toEqual({
            currentCompanyId: 'studio', companyName: 'Север', canCreateCompany: true,
            name: 'Анна Белова', email: 'a@example.org',
            avatar: { user_id: 'person', name: 'Анна Белова', avatar_url: '/profile.png' },
        });
    });

    it('does not keep the previous company name or permissions while switching', () => {
        expect(accountProfile({ ...auth, activeCompanyId: 'next' }, companies)).toMatchObject({
            currentCompanyId: 'next', companyName: '', canCreateCompany: false,
        });
        expect(accountProfile(initialAuthState, companies).canCreateCompany).toBe(false);
    });
});
