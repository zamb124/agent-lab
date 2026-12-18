/** Снимок из истории остаётся читаемым без подключения к шине SPA. */
import { expect, fixture, html } from '../../../../frontend_core/browser/helpers/render.js';
import { isWorkItemState } from '@platform/lib/utils/work-item-display.js';
import '@platform/lib/components/platform-work-item-row.js';

const states = [
    ['open', 'Открыта', 'Open'],
    ['in_progress', 'В работе', 'In progress'],
    ['blocked', 'Заблокирована', 'Blocked'],
    ['done', 'Готово', 'Done'],
    ['cancelled', 'Отменена', 'Cancelled'],
    ['failed', 'Ошибка', 'Failed'],
] as const;

describe('platform-work-item-row', () => {
    it('rejects missing and unrecognised states instead of reporting open', () => {
        for (const state of [undefined, null, 'Открыта', '', 'unknown', '__proto__', 'toString']) {
            expect(isWorkItemState(state)).to.equal(false);
        }
    });

    for (const [state, ru, en] of states) {
        for (const locale of ['ru', 'en']) {
            it(`renders a literal ${state} snapshot in ${locale}`, async () => {
                const item = {
                    title: 'Заказ {user_id} <b>123</b>',
                    work_item_id: 'wi_01',
                    created_at: '2026-12-17T12:00:00Z',
                    state,
                };
                const row = await fixture(html`<platform-work-item-row snapshot .item=${item}
                    .displayLocale=${locale} .platformOrigin=${location.origin}></platform-work-item-row>`);
                const root = row.shadowRoot!;
                expect(root.querySelector('h3')?.textContent).to.equal(item.title);
                expect(root.querySelector('b')).to.equal(null);
                expect(root.querySelector('.status')?.textContent?.trim()).to.equal(locale === 'ru' ? ru : en);
                expect(root.querySelector('.state-dot')?.getAttribute('data-state')).to.equal(state);
                expect(root.querySelector('time')?.dateTime).to.equal(item.created_at);
                expect(root.querySelector('a')?.href).to.equal(location.origin + '/worktracker/tasks/wi_01');
                expect(root.querySelector('a')?.textContent).to.equal(locale === 'ru' ? 'Открыть задачу' : 'Open task');
                expect(root.querySelector('[role=button]')).to.equal(null);
            });
        }
    }
});
