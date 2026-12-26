/**
 * Список задач NETWORKLE не добавляет второе поле поверх отступа острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { headerTitle, inset } from '../helpers/page-header.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setPlatformNamespaceSelection } from '@platform/lib/utils/platform-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { workItem } from '../../helpers/work-item.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/networkle/ui/pages/tasks-page.js';
import { seedCompanyNamespaceSelection } from '../helpers/namespace-selection.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/networkle-tasks-inset.png';
const TITLE = 'Tasks';
const realRequest = platformWs.request;

describe('networkle tasks inset', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        platformWs.request = (opts) => {
            if (opts.type.endsWith('list_requested')) {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.resolve({});
        };
        await bootstrapLocalizedTestBus('networkle', { factories: [...worktrackerWorkItemFactories] }, 'en');
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('запрашивает список один раз при открытии и один раз при смене пространства', async () => {
        const namespaces: unknown[] = [];
        seedCompanyNamespaceSelection('c-test', 'first');
        platformWs.request = (opts) => {
            if (opts.type === 'worktracker/work_items/list_requested') {
                namespaces.push(isPlainRecord(opts.payload) ? opts.payload.namespace : null);
            }
            return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
        };
        const page = await fixture<TestEl>(html`<networkle-tasks-page></networkle-tasks-page>`);
        await waitUntil(() => namespaces.length > 0, 'first list');
        await page.updateComplete;
        setPlatformNamespaceSelection('c-test', 'second');
        await waitUntil(() => namespaces.includes('second'), 'second list');
        setPlatformNamespaceSelection('c-test', null);
        await waitUntil(() => namespaces.at(-1) === undefined, 'company list');
        await page.updateComplete;
        expect(namespaces).to.deep.equal(['first', 'second', undefined]);
    });

    it('hides the previous workspace while the next list loads, including on failure', async () => {
        await setViewport({ width: 390, height: 640 });
        seedCompanyNamespaceSelection('c-1', 'first');
        const original = platformWs.request;
        const task = { ...workItem('private', 'Review contract'), state: 'open', kind: 'networkle_activity' };
        let fail!: (reason: Error) => void;
        const pending = new Promise<never>((_, reject) => { fail = reject; });
        let requests = 0;
        platformWs.request = opts => {
            if (opts.type !== 'worktracker/work_items/list_requested') return original(opts);
            requests++;
            if (requests === 2) return pending;
            const items = requests === 1 ? [task] : [];
            return Promise.resolve({ items, total: items.length, limit: 100, offset: 0 });
        };
        const stage = await fixture<TestEl>(html`<platform-island style="position:fixed;inset:0;">
            <networkle-tasks-page></networkle-tasks-page></platform-island>`);
        const root = shadow(qs(stage, 'networkle-tasks-page'));
        await waitUntil(() => root.querySelector('platform-work-item-row'));
        setPlatformNamespaceSelection('c-1', 'second');
        await waitUntil(() => requests === 2 && root.querySelector('platform-empty-state[loading]'));
        expect(root.querySelector('platform-work-item-row')).to.equal(null);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-tasks-waiting.png' });
        fail(new WsTransportError('offline', 'unavailable'));
        await waitUntil(() => root.querySelector('platform-empty-state platform-button'));
        expect(root.querySelector('platform-work-item-row')).to.equal(null);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-tasks-failed.png' });
        qs(root, 'platform-empty-state platform-button').click();
        await waitUntil(() => requests === 3 && root.querySelector('platform-empty-state[icon="checklist"]'));
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-tasks-empty.png' });
        expect(root.querySelector('platform-work-item-row')).to.equal(null);
    });

    it('opens the selected task at tablet width, preserves it on resize and returns focus', async () => {
        await setViewport({ width: 820, height: 840 });
        seedCompanyNamespaceSelection('c-1', 'deliveries');
        const task = { ...workItem('linked-1', 'Review the supply agreement'), state: 'in_progress',
            kind: 'networkle_activity', priority: 'normal', links: [{ link_kind: 'networkle_entity', entity_id: 'contract' }] };
        const original = platformWs.request;
        platformWs.request = opts => opts.type === 'worktracker/work_items/list_requested'
            ? Promise.resolve({ items: [task], total: 1, limit: 100, offset: 0 }) : original(opts);
        getPlatformBus().dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        const page = await fixture<TestEl>(html`
            <networkle-tasks-page style="width:640px;height:780px;background:var(--island-bg);margin:auto"></networkle-tasks-page>
        `);
        const root = shadow(page);
        await waitUntil(() => root.querySelector('platform-work-item-row')?.shadowRoot?.querySelector('button'));
        const row = qs(root, 'platform-work-item-row');
        const trigger = qs(shadow(row), '.row-action');
        trigger.click();
        await waitUntil(() => root.querySelector('platform-work-item-detail')?.shadowRoot?.querySelector('.title-block'));
        const panel = qs(root, '.panel');
        const detail = shadow(qs(panel, 'platform-work-item-detail'));
        await waitUntil(() => detail.querySelector('platform-markdown-editor')?.shadowRoot?.querySelector('.cm-content'),
            'editor ready', { timeout: 5000 });
        expect(panel.offsetWidth).to.equal(640);
        expect(root.activeElement).to.equal(panel);
        expect(qs(root, '.main').offsetWidth).to.equal(0);
        expect(detail.textContent).to.include(page.t('work_item.link.networkle_entity', null, 'platform'));
        expect(qs(detail, 'a.relation').getAttribute('href')).to.match(/\/networkle\/entities\/contract$/);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-task-tablet.png' });
        await setViewport({ width: 1280, height: 840 });
        page.style.width = '1160px';
        expect(qs(root, '.main').offsetWidth).to.be.greaterThan(400);
        expect(qs(root, '.panel')).to.equal(panel);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-task-wide.png' });
        qs(detail, '.head button:last-child').click();
        await waitUntil(() => !root.querySelector('.panel') && shadow(row).activeElement === trigger);

        qs(root, 'platform-button[aria-pressed]:last-child').click();
        await waitUntil(() => root.querySelector('platform-work-item-board')?.shadowRoot?.querySelector('platform-work-item-row'));
        const board = qs(root, 'platform-work-item-board');
        const card = qs(shadow(board), 'platform-work-item-row');
        const action = qs(shadow(card), '.row-action');
        action.focus();
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-board-start.png' });
        await sendKeys({ press: 'Enter' });
        await waitUntil(() => root.querySelector('.panel'));
        const boardPanel = qs(root, '.panel');
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-board-panel.png' });
        page.style.width = '640px';
        await setViewport({ width: 820, height: 840 });
        await waitUntil(() => qs(root, '.main').offsetWidth === 0);
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-board-tablet.png' });
        expect(root.activeElement === boardPanel).to.equal(true);
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !root.querySelector('.panel'));
        await executeServerCommand('review-screenshot', { path: '/tmp/networkle-board-return.png' });
        expect(shadow(card).activeElement === action).to.equal(true);
        expect(qs(shadow(card), '.side').getBoundingClientRect().top)
            .to.be.at.least(qs(shadow(card), '.title').getBoundingClientRect().bottom);
    });

    it('по прямой ссылке открывает задачу через Worktracker без запроса списка', async () => {
        const requests: string[] = [];
        const bus = getPlatformBus();
        seedCompanyNamespaceSelection('c-test', 'first');
        bus.dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'task', params: { workItemId: 'linked-1' }, pathname: '/networkle/tasks/linked-1', search: '',
        }, { source: 'system' });
        await waitUntil(() => bus.getState().router.routeKey === 'task');
        const request = platformWs.request;
        platformWs.request = opts => {
            if (opts.type === 'worktracker/work_items/item_requested') {
                requests.push('item');
                return Promise.resolve({ ...workItem('linked-1', 'Review contract'), state: 'open', priority: 'normal', kind: 'generic' });
            }
            if (opts.type === 'worktracker/work_items/list_requested') requests.push('list');
            return request(opts);
        };
        const page = await fixture<TestEl>(html`<networkle-tasks-page></networkle-tasks-page>`);
        const detail = page.shadowRoot?.querySelector('platform-work-item-detail');
        await waitUntil(() => {
            const field = detail?.shadowRoot?.querySelector('.title-block platform-field');
            return field && 'value' in field && field.value === 'Review contract';
        }, 'task loaded');
        expect(requests).to.deep.equal(['item']);
    });

    it('задачи начинаются с того же края, что и заголовок острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="ref" style="display:block;width:520px;height:280px;">
                    <page-header id="ref-header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="tasks-island" style="display:block;width:520px;height:440px;">
                    <networkle-tasks-page style="display:block;height:100%;"></networkle-tasks-page>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => headerTitle('#ref-header')?.textContent === TITLE
                && headerTitle('networkle-tasks-page')?.textContent === TITLE,
            'tasks title ready',
            { timeout: 4000 },
        );
        const reference = headerTitle('#ref-header');
        const tasks = headerTitle('networkle-tasks-page');
        if (reference === null || tasks === null) throw new Error('titles required');
        expect(inset(tasks, '#tasks-island')).to.equal(inset(reference, '#ref'));
        expect(inset(tasks, '#tasks-island')).to.be.greaterThan(0);

        const page = document.querySelector('networkle-tasks-page');
        const sheet = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.page') : null;
        if (!(sheet instanceof HTMLElement)) throw new Error('tasks page required');
        expect(getComputedStyle(sheet).paddingLeft).to.equal('0px');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
