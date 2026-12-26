import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, waitUntil, nextFrame } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow } from '../helpers/dom.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { workItem } from '../../helpers/work-item.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/worktracker/ui/pages/my-tasks-page.js';

describe('Personal tasks', function () {
    this.timeout(30000);
    const original = platformWs.request;
    afterEach(() => {
        platformWs.request = original;
        document.documentElement.removeAttribute('data-theme');
    });

    it('keeps task titles readable and counts the visible rows once', async () => {
        const bus = await bootstrapLocalizedTestBus('worktracker', { factories: [...worktrackerWorkItemFactories] });
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: {
            id: 'me', user_id: 'me', name: 'Анна', company_id: 'company', raw: { user_id: 'me' },
        } }, { source: 'system' });
        const items = [
            ['Согласовать договор поставки', 'in_progress'],
            ['Проверить макеты упаковки', 'open'],
            ['Получить расчёт от типографии', 'blocked'],
            ['Обновить каталог', 'open'],
            ['Подготовить встречу с партнёрами и согласовать с отделом продаж сроки доставки первой партии', 'in_progress'],
        ].map(([title, state], i) => ({
            ...workItem(String(i), title!), state, priority: 'normal', kind: 'generic',
            assignment: { assignee_kind: 'users', user_ids: ['me'] },
        }));
        platformWs.request = req => req.type === 'worktracker/work_items/list_requested'
            ? Promise.resolve({ items, total: items.length, limit: 100, offset: 0 }) : original(req);
        await ensureTokensLoaded();
        const island = await fixture(html`<platform-island style="position:fixed;inset:0;">
            <worktracker-my-tasks-page></worktracker-my-tasks-page>
        </platform-island>`);
        const page = shadow(qs(island, 'worktracker-my-tasks-page'));
        await waitUntil(() => page.querySelectorAll('platform-work-item-row').length === items.length, 'all tasks loaded');
        const header = shadow(qs(page, 'page-header'));
        expect(qs(header, '.count').textContent).to.equal(String(items.length));
        expect(page.querySelector('worktracker-list-section')).to.equal(null);
        await document.fonts.ready;
        for (const width of [320, 390, 768, 1120]) {
            await setViewport({ width, height: 844 });
            for (const theme of ['light', 'dark']) {
                document.documentElement.dataset.theme = theme;
                await nextFrame();
                for (const row of qsa(page, 'platform-work-item-row')) {
                    const root = shadow(row);
                    const title = qs(root, '.title');
                    expect(root.querySelector('platform-user-chip')).to.equal(null);
                    expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
                    expect(title.scrollHeight).to.be.at.most(title.clientHeight + 1);
                    expect(qs(root, '.row-action').offsetHeight).to.be.at.least(48);
                }
                await executeServerCommand('review-screenshot', { path: `/tmp/my-tasks-${width}-${theme}.png` });
            }
        }
    });
});
