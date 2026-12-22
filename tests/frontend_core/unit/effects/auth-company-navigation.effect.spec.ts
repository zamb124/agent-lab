import { describe, expect, it } from 'vitest';
import { companySwitchRoute } from '@platform/lib/events/effects/auth-company-navigation.effect.js';

describe('путь после подтверждения смены компании', () => {
    const page = (path: string) => new URL(path, 'https://first.linnex.io');
    it.each(['/select-company', '/select-company/?previous=1#selection'])('закрывает выбор компании %s', path => {
        expect(companySwitchRoute(page(path), null, false)).toEqual({ path: '/dashboard', replace: false });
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
