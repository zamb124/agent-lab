import { describe, it, expect } from 'vitest';
import { modalsReducer, initialModalsState } from '@platform/lib/events/reducers/modals.js';
import { FILES_EVENTS } from '@platform/lib/events/reducers/files.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import type { PlatformEvent } from '../../../../core/frontend/static/lib/events/contract.js';

const ev = (type: string, payload: unknown, ts = 1234): PlatformEvent => ({ id: `id_${type}`, type, payload, meta: { ts, source: 'local', causation_id: null, correlation_id: null, trace_id: null } });

describe('modalsReducer', () => {
    it('initial: пустой stack', () => {
        expect(initialModalsState.stack).toEqual([]);
    });

    it('UI_MODAL_OPEN добавляет в stack', () => {
        const next = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { kind: 'frontend.api_key_create', props: { id: 'x' } }));
        expect(next.stack).toHaveLength(1);
        expect(next.stack[0]?.kind).toBe('frontend.api_key_create');
        expect(next.stack[0]?.props).toEqual({ id: 'x' });
    });

    it('UI_MODAL_OPEN без kind → no-op', () => {
        expect(modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, {}))).toBe(initialModalsState);
        expect(modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { kind: '' }))).toBe(initialModalsState);
    });

    it('UI_MODAL_CLOSE с id — помечает конкретную модалку closing', () => {
        let s = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm1', kind: 'a.b' }));
        s = modalsReducer(s, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm2', kind: 'a.c' }));
        const next = modalsReducer(s, ev(CoreEvents.UI_MODAL_CLOSE, { id: 'm1' }));
        expect(next.stack.map((m) => m.id)).toEqual(['m1', 'm2']);
        expect(next.stack[0]?.closing).toBe(true);
        expect(next.stack[1]?.closing).toBeUndefined();
    });

    it('UI_MODAL_CLOSE без id — помечает верхнюю модалку closing', () => {
        let s = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { kind: 'a.b' }));
        s = modalsReducer(s, ev(CoreEvents.UI_MODAL_OPEN, { kind: 'a.c' }));
        const next = modalsReducer(s, ev(CoreEvents.UI_MODAL_CLOSE, null));
        expect(next.stack).toHaveLength(2);
        expect(next.stack[0]?.kind).toBe('a.b');
        expect(next.stack[0]?.closing).toBeUndefined();
        expect(next.stack[1]?.kind).toBe('a.c');
        expect(next.stack[1]?.closing).toBe(true);
    });

    it('UI_MODAL_CLOSE на пустом — identity', () => {
        const next = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_CLOSE, null));
        expect(next).toBe(initialModalsState);
    });

    it('UI_MODAL_CLOSE с неизвестным id — identity', () => {
        const seeded = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm1', kind: 'a.b' }));
        const next = modalsReducer(seeded, ev(CoreEvents.UI_MODAL_CLOSE, { id: 'missing' }));
        expect(next).toBe(seeded);
    });

    it('UI_MODAL_CLOSE с kind — помечает верхнюю модалку этого kind', () => {
        let s = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm1', kind: 'a.b' }));
        s = modalsReducer(s, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm2', kind: 'a.c' }));
        s = modalsReducer(s, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm3', kind: 'a.b' }));
        const next = modalsReducer(s, ev(CoreEvents.UI_MODAL_CLOSE, { kind: 'a.b' }));
        expect(next.stack.map((m) => [m.id, m.closing === true])).toEqual([
            ['m1', false],
            ['m2', false],
            ['m3', true],
        ]);
    });

    it('повторный UI_MODAL_CLOSE уже closing модалки — identity', () => {
        const seeded = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm1', kind: 'a.b' }));
        const closing = modalsReducer(seeded, ev(CoreEvents.UI_MODAL_CLOSE, { id: 'm1' }));
        const next = modalsReducer(closing, ev(CoreEvents.UI_MODAL_CLOSE, { id: 'm1' }));
        expect(next).toBe(closing);
    });

    it('UI_MODAL_CLOSED удаляет модалку из stack', () => {
        const seeded = modalsReducer(initialModalsState, ev(CoreEvents.UI_MODAL_OPEN, { id: 'm1', kind: 'a.b' }));
        const next = modalsReducer(seeded, ev(CoreEvents.UI_MODAL_CLOSED, { id: 'm1' }));
        expect(next.stack).toEqual([]);
    });

    it('UI_MODAL_OPEN.replaceKinds мгновенно заменяет пару mail/calendar', () => {
        let s = modalsReducer(
            initialModalsState,
            ev(CoreEvents.UI_MODAL_OPEN, { id: 'mail1', kind: 'platform.mail' }),
        );
        const next = modalsReducer(
            s,
            ev(CoreEvents.UI_MODAL_OPEN, {
                id: 'cal1',
                kind: 'platform.calendar',
                replaceKinds: ['platform.mail', 'platform.calendar'],
            }),
        );
        expect(next.stack.map((m) => m.kind)).toEqual(['platform.calendar']);
        expect(next.stack[0]?.id).toBe('cal1');
    });
});

it('removes only revoked previews immediately, including minimized files', () => {
    let state = initialModalsState;
    for (const [kind, accessScope] of [
        ['platform.file_viewer', 'sync_channel:private'], ['platform.file_viewer', 'sync_channel:other'],
        ['platform.file_viewer', 'sync_channel:private'], ['other', 'sync_channel:private'],
    ]) {
        state = modalsReducer(state, ev(CoreEvents.UI_MODAL_OPEN, {kind, props: {accessScope, minimized: true}}));
    }
    const revoke = ev(FILES_EVENTS.ACCESS_REVOKED, {accessScope: 'sync_channel:private'});
    const next = modalsReducer(state, revoke);
    expect(next.stack).toEqual([state.stack[1], state.stack[3]]);
    expect(modalsReducer(next, revoke)).toBe(next);
    for (const type of [CoreEvents.AUTH_COMPANY_SWITCHED, CoreEvents.AUTH_LOGGED_OUT]) {
        expect(modalsReducer(next, ev(type, {})).stack).toEqual([state.stack[3]]);
    }
    expect(() => modalsReducer(next, ev(FILES_EVENTS.ACCESS_REVOKED, {}))).toThrow(/accessScope/);
});
