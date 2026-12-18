/**
 * platform-work-item-badge: обязательный work-item-id, variant/size validation.
 */

import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import '@platform/lib/components/platform-work-item-badge.js';
import {
    workItemGetOp,
    worktrackerWorkItemFactories,
} from '@platform/lib/events/resources/work-items.resource.js';
import {q, qs, shadow, type TestEl} from '../helpers/dom.js';

describe('platform-work-item-badge', () => {
    beforeEach(() => {
        resetPlatformState();
        for (const factory of worktrackerWorkItemFactories) {
            registerFactory(factory);
        }
        bootstrapTestBus({
            slices: {
                [workItemGetOp.sliceKey]: workItemGetOp.slice,
            },
        });
    });

    it('без work-item-id и .item — throw при render', async () => {
        const el = (document.createElement('platform-work-item-badge') as TestEl);
        document.body.appendChild(el);
        let caught = null;
        try {
            await el.updateComplete;
        } catch (error) {
            caught = error;
        }
        expect(caught).to.exist;
        el.remove();
    });

    it('не выдаёт неизвестный статус за открытую задачу', async () => {
        for (const state of [undefined, 'unknown', 'constructor']) {
            const item = { work_item_id: 'wi_unknown', title: 'Заявка', kind: 'generic', state };
            const el = await fixture<TestEl>(html`
                <platform-work-item-badge variant="row" .item=${item}></platform-work-item-badge>
            `);
            await elementUpdated(el);
            expect(shadow(el).textContent).to.contain(item.title);
            expect(shadow(el).querySelector('[data-state]')).to.equal(null);
            expect(shadow(el).querySelector('.state-dot')).to.equal(null);
        }
    });

    it('рендерит title из .item', async () => {
        const el = await fixture<TestEl>(html`
            <platform-work-item-badge
                work-item-id="wi_test"
                .item=${{ work_item_id: 'wi_test', title: 'Fix inbox', priority: 'high', state: 'open', kind: 'generic' }}
                variant="chip"
            ></platform-work-item-badge>
        `);
        await elementUpdated(el);
        expect(shadow(el).textContent).to.contain('Fix inbox');
    });

    it('row/card: data-state на badge, left bar не от priority', async () => {
        const el = await fixture<TestEl>(html`
            <platform-work-item-badge
                work-item-id="wi_state"
                .item=${{ work_item_id: 'wi_state', title: 'In progress task', priority: 'normal', state: 'in_progress', kind: 'generic' }}
                variant="row"
            ></platform-work-item-badge>
        `);
        await elementUpdated(el);
        const badge = qs(shadow(el), '.badge');
        expect(badge).to.exist;
        expect(badge.getAttribute('data-state')).to.equal('in_progress');
        expect(badge.hasAttribute('data-priority')).to.equal(false);
        const stateDot = qs(shadow(el), '.state-dot');
        expect(stateDot).to.exist;
        expect(stateDot.getAttribute('data-state')).to.equal('in_progress');
    });

    it('meta: priority mark только для high/urgent', async () => {
        const normalEl = await fixture<TestEl>(html`
            <platform-work-item-badge
                work-item-id="wi_normal"
                .item=${{ work_item_id: 'wi_normal', title: 'Normal', priority: 'normal', state: 'open', kind: 'generic' }}
                variant="row"
            ></platform-work-item-badge>
        `);
        await elementUpdated(normalEl);
        expect(q(shadow(normalEl), '.priority-mark')).to.equal(null);

        const urgentEl = await fixture<TestEl>(html`
            <platform-work-item-badge
                work-item-id="wi_urgent"
                .item=${{ work_item_id: 'wi_urgent', title: 'Urgent', priority: 'urgent', state: 'open', kind: 'generic' }}
                variant="row"
            ></platform-work-item-badge>
        `);
        await elementUpdated(urgentEl);
        const mark = qs(shadow(urgentEl), '.priority-mark');
        expect(mark).to.exist;
        expect(mark.getAttribute('data-priority')).to.equal('urgent');
    });

    it('invalid variant — throw при updated', async () => {
        const el = await fixture<TestEl>(html`
            <platform-work-item-badge
                work-item-id="wi_test"
                .item=${{ work_item_id: 'wi_test', title: 'A', priority: 'normal', state: 'open', kind: 'generic' }}
                variant="chip"
            ></platform-work-item-badge>
        `);
        await elementUpdated(el);
        let caught = null;
        try {
            el.variant = 'table';
            await el.updateComplete;
        } catch (error) {
            caught = error;
        }
        expect(caught).to.exist;
    });
});
