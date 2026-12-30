import { describe, it, expect } from 'vitest';
import { notifyReducer, initialNotifyState } from '@platform/lib/events/reducers/notify.js';
import { CoreEvents } from '@platform/lib/events/contract.js';

import { testEvent } from '../../helpers/bus-fixtures.js';

const ev = (type: string, payload: unknown, ts = 1234) =>
    ({ ...testEvent(type, payload), meta: { ...testEvent(type, payload).meta, ts } });

describe('notifyReducer', () => {
    it('discards diagnostics on company change, logout and non-error feedback', () => {
        const diagnostic = '12d3'.repeat(8);
        const show = (type: string, value: string) => notifyReducer(initialNotifyState,
            ev(CoreEvents.UI_TOAST_SHOW, {type, diagnostic: value, message: 'x'}));
        const active = show('error', diagnostic);
        expect(active.toasts[0]?.diagnostic).toBe(diagnostic);
        expect(show('success', diagnostic).toasts[0]?.diagnostic).toBeNull();
        expect(show('error', 'private').toasts[0]?.diagnostic).toBeNull();
        for (const type of [CoreEvents.AUTH_COMPANY_SWITCHED, CoreEvents.AUTH_LOGOUT_REQUESTED]) {
            expect(notifyReducer(active, ev(type, {}))).toEqual(initialNotifyState);
        }
    });
    it('initial: пустой список', () => {
        expect(initialNotifyState.toasts).toEqual([]);
    });

    it('UI_TOAST_SHOW добавляет toast (с message)', () => {
        const next = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, { message: 'hi', type: 'success' }, 555));
        expect(next.toasts).toHaveLength(1);
        expect(next.toasts[0]).toMatchObject({ message: 'hi', type: 'success', ts: 555, duration: 3000 });
        expect(next.toasts[0]?.id).toMatch(/^toast_/);
    });

    it('UI_TOAST_SHOW c i18n_key', () => {
        const next = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, { i18n_key: 'svc:ok' }));
        expect(next.toasts[0]?.i18n_key).toBe('svc:ok');
        expect(next.toasts[0]?.type).toBe('info'); // default
    });

    it('UI_TOAST_SHOW без message и без i18n_key → no-op', () => {
        const next = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, {}));
        expect(next).toBe(initialNotifyState);
    });

    it('UI_TOAST_DISMISS убирает по id', () => {
        let state = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, { id: 't1', message: 'a' }));
        state = notifyReducer(state, ev(CoreEvents.UI_TOAST_SHOW, { id: 't2', message: 'b' }));
        const next = notifyReducer(state, ev(CoreEvents.UI_TOAST_DISMISS, { id: 't1' }));
        expect(next.toasts.map((t) => t.id)).toEqual(['t2']);
    });

    it('UI_TOAST_DISMISS неизвестный id → identity', () => {
        const seeded = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, { id: 't1', message: 'a' }));
        const next = notifyReducer(seeded, ev(CoreEvents.UI_TOAST_DISMISS, { id: 'missing' }));
        expect(next).toBe(seeded);
    });

    it('collapses identical unkeyed feedback but preserves different reasons and owners', () => {
        const show = (fields: Record<string, unknown>) => ev(CoreEvents.UI_TOAST_SHOW, fields);
        const first = notifyReducer(initialNotifyState, show({ i18n_key: 'failed', i18n_vars: { a: 1, b: 2 } }));
        expect(notifyReducer(first, show({ i18n_key: 'failed', i18n_vars: { b: 2, a: 1 } }))).toBe(first);
        const second = notifyReducer(first, show({ i18n_key: 'failed', i18n_vars: { a: 2, b: 2 } }));
        expect(second.toasts).toHaveLength(2);
        const owned = notifyReducer(second, show({ id: 'task', message: 'Pending' }));
        const next = notifyReducer(owned, show({ id: 'task', message: 'Complete' }));
        expect(next.toasts.map(t => t.message)).toEqual(['', '', 'Complete']);
        expect(notifyReducer(next, show({ id: 'another', message: 'Complete' })).toasts).toHaveLength(4);
    });

    it('UI_TOAST_CLEAR чистит всё', () => {
        const seeded = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_SHOW, { message: 'a' }));
        const next = notifyReducer(seeded, ev(CoreEvents.UI_TOAST_CLEAR, null));
        expect(next.toasts).toEqual([]);
    });

    it('UI_TOAST_CLEAR на пустом — identity', () => {
        const next = notifyReducer(initialNotifyState, ev(CoreEvents.UI_TOAST_CLEAR, null));
        expect(next).toBe(initialNotifyState);
    });
});
