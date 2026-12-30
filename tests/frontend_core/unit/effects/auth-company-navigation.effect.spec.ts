import { describe, expect, it } from 'vitest';
import { companySwitchRoute } from '@platform/lib/events/effects/auth-company-navigation.effect.js';

describe('путь после подтверждения смены компании', () => {
    const page = (path: string) => new URL(path, 'https://first.linnex.io');
    it.each(['/select-company', '/select-company/?previous=1#selection'])('закрывает выбор компании %s', path => {
        expect(companySwitchRoute(page(path), null, false)).toEqual({ path: '/dashboard', replace: false });
    });
    it.each([
        '/ai-router/providers?capability=llm_chat&builtin=anthropic',
        '/ai-router/providers?provider=one%2Btwo%26three',
        '/flows/agent/session/agent:chat?inspect=logs&task_id=1%2B2#answer',
    ])('после выбора продолжает исходный переход %s', path => {
        const picker = page('/select-company');
        picker.searchParams.set('return_path', path);
        for (const mobile of [true, false]) {
            expect(companySwitchRoute(picker, null, mobile)).toEqual({ path, replace: true });
        }
    });
    it.each(['https://outside.test/', '//outside.test', '/\\outside.test', '/some/..//outside.test',
        '/login', '/select-company?return_path=/select-company', '/api/auth/logout'])('не продолжает путь %s', path => {
        const picker = page('/select-company');
        picker.searchParams.set('return_path', path);
        expect(companySwitchRoute(picker, null, false).path).toBe('/dashboard');
    });
    it('сохраняет запрос Desktop целиком после выбора компании', () => {
        const path = '/desktop-auth?challenge=a&state=b&callback_port=1234&device_name=My%20PC&client=desktop';
        expect(companySwitchRoute(page(path), null, false)).toEqual({ path, replace: false });
    });
    it('оставляет раздел и фильтр при переключении в NETWORKLE', () => {
        const path = '/networkle/tasks?sort=due#today';
        expect(companySwitchRoute(page(path), null, false)).toEqual({ path, replace: false });
    });
    it.each(['/flows', '/flows/agent/session/agent:private?file=doc#draft'])('очищает путь диалога %s', path => {
        expect(companySwitchRoute(page(path), null, false)).toEqual({ path: '/flows/', replace: true });
        expect(companySwitchRoute(page(path), null, true)).toEqual({ path: '/flows/#linnex-resume', replace: true });
    });
    it('открывает сессию уведомления вместо предыдущего диалога', () => {
        const path = '/flows/target/session/target:chat?tab=log#answer';
        expect(companySwitchRoute(page('/flows/old/session/old:chat'), path, true)).toEqual({ path, replace: true });
    });
});
