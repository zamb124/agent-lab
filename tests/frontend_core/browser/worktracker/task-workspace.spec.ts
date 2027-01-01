import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, waitUntil, nextFrame, fixtureCleanup } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { browserTimeZone, calendarToday } from '@platform/lib/utils/format-platform-date.js';
import { workItem } from '../../helpers/work-item.js';
import { WorktrackerApp } from '../../../../apps/worktracker/ui/app/worktracker-app.js';

describe('Personal task workspace', function () {
    this.timeout(30000);
    const original = platformWs.request;
    const request = window.fetch;
    const url = location.href;
    const margin = document.body.style.margin;
    afterEach(() => {
        fixtureCleanup();
        document.body.style.margin = margin;
        window.fetch = request;
        platformWs.request = original;
        document.documentElement.removeAttribute('data-theme');
        history.replaceState(null, '', url);
    });

    it('opens the current record alongside the list and keeps both usable on resize', async () => {
        await setViewport({ width: 1440, height: 900 });
        const bus = await bootstrapLocalizedTestBus('worktracker', {
            factories: [...worktrackerWorkItemFactories, ...WorktrackerApp.factories],
        });
        await ensureTokensLoaded();
        document.body.style.margin = '0';
        history.replaceState(null, '', '/worktracker/my');
        const today = calendarToday();
        const items = [
            ['Согласовать договор поставки', 'open'],
            ['Проверить макеты упаковки', 'in_progress'],
            ['Получить расчёт от типографии', 'blocked'],
            ['Обновить каталог', 'open'],
            ['Подготовить встречу с партнёрами', 'in_progress'],
        ].map(([title, state], index) => ({
            ...workItem('task-' + index, title!), state, priority: 'normal', kind: 'generic',
            due_date: today.add({ days: index < 3 ? 0 : 1 })
                .toZonedDateTime({ timeZone: browserTimeZone(), plainTime: '16:00' }).toInstant().toString(),
            description: 'Сверить сроки доставки и адрес склада с последней версией договора.',
            assignment: { assignee_kind: 'users', user_ids: ['me'] }, labels: [],
            attachments: [{
                file_id: 'file-1', original_name: 'Договор поставки.pdf', content_type: 'application/pdf', file_size: 843776,
            }],
            links: [{ link_kind: 'networkle_entity', entity_id: 'order-22' }],
        }));
        platformWs.request = req => {
            if (req.type === 'worktracker/work_items/mine_summary_requested') {
                return Promise.resolve({ assigned_open_count: items.length, queue_inbox_count: 0, work_queue_ids: [] });
            }
            if (req.type === 'worktracker/work_items/list_requested') {
                return Promise.resolve({ items, total: items.length, limit: 100, offset: 0 });
            }
            if (req.type === 'worktracker/work_items/item_requested') return Promise.resolve(items[0]);
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        const user = {
            id: 'me', user_id: 'me', name: 'Анна Белова', company_name: 'Студия Север', company_id: 'c-1', raw: { user_id: 'me' },
        };
        window.fetch = (input, init) => {
            const path = new URL(String(input), location.origin).pathname;
            if (path === '/api/auth/me') {
                return Promise.resolve(Response.json({ ...user, can_admin: false, email: 'anna@example.org', roles: [] }));
            }
            return request(input, init);
        };
        const app = await fixture<WorktrackerApp>(html`<worktracker-app></worktracker-app>`);
        await waitUntil(() => bus.getState().auth.user?.user_id === 'me', 'authenticated');
        bus.dispatch('team/members/loaded', { items: [user] });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'my', params: {}, pathname: '/worktracker/my', search: '',
        }, { source: 'system' });
        const root = shadow(app);
        await waitUntil(() => root.querySelector('worktracker-my-tasks-page')?.shadowRoot
            ?.querySelectorAll('platform-work-item-row').length === 5, 'tasks loaded', { timeout: 5000 });
        const list = shadow(qs(root, 'worktracker-my-tasks-page'));
        expect(list.querySelectorAll('[data-group="today"] platform-work-item-row')).to.have.length(3);
        expect(list.querySelectorAll('[data-group="tomorrow"] platform-work-item-row')).to.have.length(2);
        const first = qs(list, 'platform-work-item-row');
        const button = qs(shadow(first), '.row-action');
        button.click();
        await waitUntil(() => root.querySelector('work-item-detail-panel')?.shadowRoot
            ?.querySelector('work-item-detail-editor')?.shadowRoot?.querySelector('worktracker-detail-content')
            ?.shadowRoot?.querySelector('platform-markdown-editor')?.shadowRoot
            ?.querySelector('.cm-content')?.textContent?.includes('Сверить'), 'description ready', { timeout: 5000 });
        const panel = qs(root, 'work-item-detail-panel');
        const editor = shadow(qs(shadow(panel), 'work-item-detail-editor'));
        const content = shadow(qs(editor, 'worktracker-detail-content'));
        expect(qs(content, 'a.relation').getAttribute('href')).to.match(/\/networkle\/entities\/order-22$/);
        expect(first.hasAttribute('selected')).to.equal(true);
        expect(new URL(location.href).searchParams.get('work_item_id')).to.equal('task-0');
        const titleField = shadow(qs(content, 'platform-field[heading]'));
        const title = qs(shadow(qs(titleField, 'platform-field-text')), 'textarea');
        await document.fonts.ready;
        for (const width of [1440, 1280, 1024, 820, 390]) {
            await setViewport({ width, height: 900 });
            for (const theme of ['light', 'dark']) {
                document.documentElement.dataset.theme = theme;
                await nextFrame();
                expect(title.scrollHeight, 'heading height').to.be.at.most(title.clientHeight + 1);
                expect(title.scrollWidth, 'heading width').to.be.at.most(title.clientWidth + 1);
                expect(panel.offsetWidth).to.be.greaterThan(300);
                expect(panel.getBoundingClientRect().right).to.be.at.most(width + 1);
                if (width === 390) expect(qs(root, '.main').offsetWidth).to.equal(0);
                if (width === 1440) expect(qs(root, '.main').offsetWidth).to.be.greaterThan(300);
                await executeServerCommand('review-screenshot', { path: `/tmp/task-workspace-${width}-${theme}.png` });
            }
        }
        const current = items[0]!;
        const push = (title: string, time: string) => bus.dispatch('worktracker/work_item/updated', {
            work_item: { ...current, title, updated_at: time },
        });
        push('Уточнить адрес', '2026-01-02T00:00:00Z');
        await waitUntil(() => content.querySelector('[data-restore-title]') !== null, 'restore action missing');
        expect(qs(content, '[data-restore-title]').title).to.equal(current.title);
        expect(getComputedStyle(qs(content, 'platform-field[heading]')).backgroundColor).not.to.equal('rgba(0, 0, 0, 0)');
        await setViewport({ width: 390, height: 900 });
        for (const theme of ['light', 'dark']) {
            document.documentElement.dataset.theme = theme;
            await nextFrame();
            const restore = qs(content, '[data-restore-title]');
            expect(qs(shadow(restore), 'button').innerText.trim()).to.equal('Вернуть название');
            const rect = restore.getBoundingClientRect();
            expect(rect.left).to.be.at.least(0);
            expect(rect.right).to.be.at.most(390);
            expect(rect.height).to.be.greaterThan(0);
            await executeServerCommand('review-screenshot', { path: `/tmp/task-changed-${theme}.png` });
        }
        push('Устаревшая версия', current.updated_at);
        await nextFrame();
        expect((title as HTMLTextAreaElement).value).to.equal('Уточнить адрес');
        qs(content, 'platform-field[heading]').dispatchEvent(new CustomEvent('change', { detail: { value: 'Мой черновик' } }));
        push('Правка коллеги', '2026-01-03T00:00:00Z');
        await nextFrame();
        expect((title as HTMLTextAreaElement).value).to.equal('Мой черновик');
        expect(content.querySelector('[data-restore-title]')).to.equal(null);
        const escape = () => new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, composed: true, cancelable: true });
        title.dispatchEvent(escape());
        await nextFrame();
        expect(panel.isConnected).to.equal(true);
        panel.dispatchEvent(escape());
        await waitUntil(() => !panel.isConnected && shadow(first).activeElement === button, 'focus restored');
        expect(new URL(location.href).searchParams.has('work_item_id')).to.equal(false);
    });
});
