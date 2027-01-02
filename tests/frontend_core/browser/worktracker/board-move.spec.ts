import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { workItem } from '../../helpers/work-item.js';
import { resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapPlatformBus, collectFactories, getPlatformBus } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import {
    workItemsResource, workItemMoveOp, worktrackerWorkItemFactories,
} from '@platform/lib/events/resources/work-items.resource.js';
import { boardsResource } from '../../../../apps/worktracker/ui/events/resources/boards.resource.js';
import '../../../../apps/worktracker/ui/pages/board-page.js';

describe('Worktracker board move', () => {
    beforeEach(() => {
        resetPlatformState();
        setDefaultI18nNamespace('worktracker');
        const factories = [boardsResource, ...worktrackerWorkItemFactories];
        for (const factory of factories) registerFactory(factory);
        const { slices } = collectFactories(factories);
        bootstrapPlatformBus({ baseUrl: '', routes: [], slices, effects: [] });
    });

    it('projects a drop once, rolls back locally, retries and accepts a later server move', async () => {
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        const page = await fixture<TestEl>(html`<worktracker-board-page></worktracker-board-page>`);
        const root = shadow(page);
        const board = {
            board_id: 'board', name: 'Projects',
            columns: ['Inbox', 'Active'].map((label, position) => ({ board_column_id: label, label, position })),
        };
        bus.dispatch(boardsResource.events.LIST_LOADED, { items: [board] });
        await waitUntil(() => root.querySelectorAll('.column').length === 2, 'columns rendered');
        const card = {
            ...workItem('w1', 'Estimate'), board_id: 'board', kind: 'generic', labels: [],
            board_column_id: 'Inbox', state: 'open', updated_at: '2026-12-01T00:00:00Z',
        };
        bus.dispatch(workItemsResource.events.LIST_LOADED, { items: [card] });
        await elementUpdated(page);
        expect(root.querySelector('[data-remote-change]')).to.be.null;
        const item = qs(root, 'worktracker-work-item-card');
        await elementUpdated(item);
        const trigger = qs(shadow(item), '.menu-trigger');
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
        expect(trigger.offsetWidth).to.equal(size);
        expect(trigger.offsetHeight).to.equal(size);
        expect(getComputedStyle(trigger).borderRadius).to.equal('9999px');
        const column = (name: string) => {
            const found = Array.from(root.querySelectorAll('.column')).find(node =>
                node.querySelector('.column-head-left')?.textContent?.trim() === name);
            if (!found) throw new Error(`Missing column ${name}`);
            return found;
        };
        const drop = () => {
            const dataTransfer = new DataTransfer();
            qs(column('Inbox'), '.card-wrap').dispatchEvent(new DragEvent('dragstart', { dataTransfer, bubbles: true }));
            column('Active').dispatchEvent(new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }));
        };
        const requests: string[] = [];
        const stop = bus.subscribeType(workItemMoveOp.events.REQUESTED, event => { requests.push(event.id); });
        try {
            drop();
            await elementUpdated(page);
            expect(requests).to.have.length(1);
            expect(root.querySelectorAll('worktracker-work-item-card')).to.have.length(1);
            expect(qs(column('Active'), '.card-wrap').getAttribute('aria-busy')).to.equal('true');
            expect(root.querySelector('[data-remote-change]')).to.be.null;
            expect(column('Active').querySelector('[role="status"]')).to.exist;
            const first = requests[0];
            if (!first) throw new Error('Missing first request');
            bus.dispatch(workItemMoveOp.events.FAILED, { message: 'Column full' }, { causation_id: first });
            await elementUpdated(page);
            expect(qs(column('Inbox'), '[role="alert"]').textContent).to.equal('Column full');
            drop();
            await elementUpdated(page);
            expect(requests).to.have.length(2);
            const second = requests[1];
            if (!second) throw new Error('Missing retry');
            const result = { ...card, board_column_id: 'Active', updated_at: '2026-12-01T00:00:01Z' };
            bus.dispatch(workItemMoveOp.events.SUCCEEDED, { result }, { causation_id: second });
            await elementUpdated(page);
            expect(qs(column('Active'), '.card-wrap').getAttribute('aria-busy')).to.equal('false');
            expect(root.querySelector('[role="alert"]')).to.be.null;
            bus.dispatch('worktracker/work_item/moved', {
                work_item: { ...card, updated_at: '2026-12-01T00:00:02Z' },
            });
            await elementUpdated(page);
            const changed = qs(column('Inbox'), '.card-wrap[data-remote-change]');
            expect(getComputedStyle(changed).boxShadow).not.to.equal('none');
            bus.dispatch('worktracker/work_item/created', {
                work_item: { ...card, work_item_id: 'w2', title: 'Second', board_column_id: 'Active' },
            });
            await elementUpdated(page);
            expect(qs(column('Active'), '[data-remote-change]').getAttribute('data-card-id')).to.equal('w2');
            expect(root.querySelectorAll('[data-remote-change]')).to.have.length(2);
        } finally {
            stop();
        }
    });
});
