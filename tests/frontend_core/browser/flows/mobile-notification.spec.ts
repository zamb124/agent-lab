import { expect, oneEvent } from '../helpers/render.js';
import { initialAuthState, type AuthState } from '@platform/lib/events/reducers/auth.js';
import { navigateIfChanged } from '@platform/lib/utils/platform-deeplink-paths.js';
import { notificationTarget } from '@platform/lib/pwa/push-registration.js';

const session: AuthState = {
    ...initialAuthState, status: 'authenticated', user: { user_id: 'alice' }, activeCompanyId: 'first',
};
const banner = { recipient_id: 'alice', company_id: 'first', url: '/flows/pay/session/42?tab=log#task' };

function visit(url: string) {
    const target = notificationTarget({ ...banner, url }, session);
    if (!target || target.company !== session.activeCompanyId) throw new Error('Expected current company');
    navigateIfChanged(target.path);
}

describe('переход из уведомления в мобильной оболочке', () => {
    it('сохраняет точный путь и выбирает компанию уведомления', () => {
        expect(notificationTarget({ ...banner, company_id: 'second' }, session))
            .to.deep.equal({ company: 'second', path: banner.url });
        expect(notificationTarget({ ...banner, company_id: 'system' }, session))
            .to.deep.equal({ company: 'first', path: banner.url });
    });

    it('не открывает уведомление после выхода, смены пользователя или без адресата', () => {
        expect(notificationTarget(banner, undefined)).to.equal(null);
        expect(notificationTarget(banner, initialAuthState)).to.equal(null);
        expect(notificationTarget({ ...banner, recipient_id: 'bob' }, session)).to.equal(null);
        expect(notificationTarget({ ...banner, company_id: '' }, session)).to.equal(null);
        expect(notificationTarget({ url: banner.url }, session)).to.equal(null);
    });

    it('отклоняет внешний адрес, подмену хоста и вложенный сетевой путь', () => {
        for (const url of ['//other.example', 'javascript:alert(1)', 'https://user@' + location.host,
            location.origin + '//other.example', '/a/..//outside', '/\\outside.example', null, 123]) {
            expect(notificationTarget({ ...banner, url }, session)).to.equal(null);
        }
    });

    it('оставляет текущий документ и ввод на месте, но открывает новый адрес', async () => {
        const original = window.location.href;
        const field = document.createElement('textarea');
        document.body.append(field);
        try {
            field.value = 'Письмо в поддержку';
            field.focus();
            visit(original);
            await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
            expect(document.activeElement).to.equal(field);
            expect(field.value).to.equal('Письмо в поддержку');
            const next = new URL(original);
            next.hash = 'other-message';
            const change = oneEvent(window, 'hashchange');
            visit(next.pathname + next.search + next.hash);
            await change;
            expect(window.location.href).to.equal(next.href);
        } finally {
            history.replaceState(history.state, '', original);
            field.remove();
        }
    });
});
