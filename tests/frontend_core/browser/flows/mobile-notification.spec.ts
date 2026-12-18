import { expect, oneEvent } from '../helpers/render.js';
import { openNotification } from '@platform/lib/pwa/push-registration.js';

describe('переход из уведомления в мобильной оболочке', () => {
    it('оставляет текущий документ и ввод на месте, но открывает новый адрес', async () => {
        const original = window.location.href;
        const field = document.createElement('textarea');
        document.body.append(field);
        try {
            field.value = 'Письмо в поддержку';
            field.focus();
            openNotification({ url: original });
            await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
            expect(document.activeElement).to.equal(field);
            expect(field.value).to.equal('Письмо в поддержку');
            const next = new URL(original);
            next.hash = 'other-message';
            const change = oneEvent(window, 'hashchange');
            openNotification({ url: next.pathname + next.search + next.hash });
            await change;
            expect(window.location.href).to.equal(next.href);
        } finally {
            history.replaceState(history.state, '', original);
            field.remove();
        }
    });
});
