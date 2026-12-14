import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createThemeEffect, syncPlatformThemeDom } from '@platform/lib/events/effects/theme.effect.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { installDomShim } from '../../helpers/dom-shim.js';
import { installFakeStorage } from '../../helpers/fake-storage.js';
import { buildCtx } from '../../helpers/bus-fixtures.js';

let dom: ReturnType<typeof installDomShim>;
let storage: ReturnType<typeof installFakeStorage>;

beforeEach(() => {
    dom = installDomShim();
    storage = installFakeStorage();
});
afterEach(() => {
    storage.uninstall();
    dom.uninstall();
});

import { testEvent as ev } from '../../helpers/bus-fixtures.js';
import type { DispatchedRecord } from '../../helpers/bus-fixtures.js';

describe('themeEffect: bootstrap', () => {
    it('применяет стартовую тему, когда webview блокирует доступ к хранилищу', async () => {
        vi.spyOn(storage.localStorage, 'getItem').mockImplementationOnce(() => {
            throw new DOMException('Storage disabled', 'SecurityError');
        });
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), []));
        expect(dom.documentElement.style.colorScheme).toBe('dark');
        expect(dom.themeColorMeta.getAttribute('content')).toBe('#141519');
    });

    it('из storage применяет mode и эмитит THEME_CHANGED', async () => {
        storage.localStorage.setItem('platform:core:theme', 'light');
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
        expect(dom.documentElement.style.colorScheme).toBe('light');
        expect(dom.documentElement.style.backgroundColor).toBe('#F6F7F9');
        expect(dom.themeColorMeta.getAttribute('content')).toBe('#F6F7F9');
        const changed = dispatched.find((d) => d.type === CoreEvents.THEME_CHANGED);
        expect(changed?.payload).toEqual({ mode: 'light', source: 'storage' });
    });

    it('data-platform-theme-lock=dark: DOM тёмный, state из storage светлый', async () => {
        storage.localStorage.setItem('platform:core:theme', 'light');
        dom.documentElement.setAttribute('data-platform-theme-lock', 'dark');
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
        const changed = dispatched.find((d) => d.type === CoreEvents.THEME_CHANGED);
        expect(changed?.payload).toEqual({ mode: 'light', source: 'storage' });
    });

    it('без storage — тёмная тема (не из системы)', async () => {
        dom.uninstall();
        dom = installDomShim({ systemDark: false });
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
        const changed = dispatched.find((d) => d.type === CoreEvents.THEME_CHANGED);
        expect(changed?.payload).toEqual({ mode: 'dark', source: 'system' });
    });
});

describe('themeEffect: theme lock observer', () => {
    it('lock, выставленный и снятый после bootstrap, переприменяет тему в DOM', async () => {
        storage.localStorage.setItem('platform:core:theme', 'light');
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'light', source: 'storage' } }), []));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
        dom.documentElement.setAttribute('data-platform-theme-lock', 'dark');
        await Promise.resolve();
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
        expect(dom.themeColorMeta.getAttribute('content')).toBe('#141519');
        dom.documentElement.removeAttribute('data-platform-theme-lock');
        await Promise.resolve();
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
    });

    it('чужие атрибуты <html> не переприменяют тему', async () => {
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), []));
        dom.documentElement.setAttribute('data-theme', 'light');
        dom.documentElement.setAttribute('lang', 'ru');
        await Promise.resolve();
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
    });
});

describe('themeEffect: SET_REQUESTED', () => {
    it('сохраняет в storage и применяет к DOM', async () => {
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.THEME_SET_REQUESTED, { mode: 'light' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(storage.localStorage.getItem('platform:core:theme')).toBe('light');
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
        const changed = dispatched.find((d) => d.type === CoreEvents.THEME_CHANGED);
        expect(changed?.payload).toEqual({ mode: 'light', source: 'user' });
    });

    it('при lock dark в DOM остаётся dark', async () => {
        dom.documentElement.setAttribute('data-platform-theme-lock', 'dark');
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.THEME_SET_REQUESTED, { mode: 'light' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(storage.localStorage.getItem('platform:core:theme')).toBe('light');
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
        expect(dom.themeColorMeta.getAttribute('content')).toBe('#141519');
    });

    it('невалидный mode → no-op', async () => {
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.THEME_SET_REQUESTED, { mode: 'cosmic' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), dispatched));
        expect(dispatched).toHaveLength(0);
    });
});

describe('themeEffect: TOGGLE_REQUESTED', () => {
    it('меняет на противоположный', async () => {
        const effect = createThemeEffect();
        const dispatched: DispatchedRecord[] = [];
        await effect(ev(CoreEvents.THEME_TOGGLE_REQUESTED), buildCtx(() => ({ theme: { mode: 'dark', source: 'user' } }), dispatched));
        const changed = dispatched.find((d) => d.type === CoreEvents.THEME_CHANGED);
        expect(changed?.payload).toEqual({ mode: 'light', source: 'user' });
    });
});

describe('themeEffect: SYSTEM_CHANGED', () => {
    it('применяется только при source=system', async () => {
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.THEME_SYSTEM_CHANGED, { mode: 'light' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), []));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
    });

    it('lock dark удерживает DOM dark при system light', async () => {
        dom.documentElement.setAttribute('data-platform-theme-lock', 'dark');
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.THEME_SYSTEM_CHANGED, { mode: 'light' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'system' } }), []));
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
    });

    it('игнорируется если source=user', async () => {
        const effect = createThemeEffect();
        await effect(ev(CoreEvents.THEME_SYSTEM_CHANGED, { mode: 'light' }), buildCtx(() => ({ theme: { mode: 'dark', source: 'user' } }), []));
        expect(dom.documentElement.getAttribute('data-theme')).toBeNull();
    });
});

describe('syncPlatformThemeDom', () => {
    it('учитывает data-platform-theme-lock', () => {
        dom.documentElement.setAttribute('data-platform-theme-lock', 'dark');
        syncPlatformThemeDom('light');
        expect(dom.documentElement.getAttribute('data-theme')).toBe('dark');
    });

    it('без lock применяет переданный mode', () => {
        syncPlatformThemeDom('light');
        expect(dom.documentElement.getAttribute('data-theme')).toBe('light');
    });
});
