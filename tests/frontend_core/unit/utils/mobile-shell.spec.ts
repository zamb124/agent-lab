import { describe, expect, it } from 'vitest';
import { mobileLoginTicket } from '@platform/lib/utils/mobile-shell.js';

describe('mobile login callback', () => {
    const ticket = 'b_-'.repeat(14) + 'w';
    const ids = ['io.linnex.app', 'io.linnex-agents.app', 'io.linnex.agents.app'];
    for (const app of ids) {
        it('binds a single ticket to ' + app, () => {
            const callback = app + '://login?ticket=' + ticket;
            expect(mobileLoginTicket(app, callback)).toBe(ticket);
            for (const id of ids.filter(id => id !== app)) {
                expect(() => mobileLoginTicket(id, callback)).toThrow();
            }
            for (const bad of [callback + '#', callback + '&ticket=' + ticket, callback.slice(0, -1),
                callback.replace('://login?', '://login.example?'), callback.replace('://login?', '://login/?')]) {
                expect(() => mobileLoginTicket(app, bad)).toThrow();
            }
        });
    }
});
