import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { sendKeys, executeServerCommand, setViewport } from '@web/test-runner-commands';
import { collectFactories, CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { workItemGetOp, workItemMoveOp, workItemsResource, worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { workItem } from '../../helpers/work-item.js';
import '@platform/lib/components/platform-work-item-badge.js';
import '@platform/lib/components/platform-hover-card.js';
import '@platform/lib/components/platform-work-item-board.js';
import '@platform/lib/components/platform-work-item-detail.js';
import '@platform/lib/components/platform-work-item-preview.js';

describe('platform task-surfaces', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        const factories = [...worktrackerWorkItemFactories];
        for (const factory of factories) registerFactory(factory);
        bootstrapTestBus({ slices: collectFactories(factories).slices });
        await ensureTokensLoaded();
    });

    const a = { ...workItem('a', 'Estimate'), state: 'open', priority: 'normal', kind: 'generic' };
    const b = { ...a, work_item_id: 'b', title: 'Follow up' };

    it('aligns the due control with priority and shows the local zone only when choosing time', async () => {
        await setViewport({ width: 320, height: 760 });
        try {
            const bus = getPlatformBus();
            bus.dispatch('team/members/loaded', { items: [] });
            const el = await fixture<TestEl>(html`<platform-work-item-detail
                style="position:fixed;inset:0" .item=${a}></platform-work-item-detail>`);
            const root = shadow(el);
            const dueRow = qs(root, '.inspector-row:has(platform-field[type="datetime"])');
            const priorityRow = qs(root, '.inspector-row:nth-of-type(2)');
            const due = qs(dueRow, 'platform-field');
            const field = shadow(qs(shadow(due), 'platform-field-date'));
            const picker = shadow(qs(field, 'platform-date-picker'));
            const trigger = qs(picker, '.trigger');
            await document.fonts.ready;
            expect(field.querySelector('.clock-zone')).to.equal(null);
            expect(trigger.textContent?.trim()).to.equal(due.placeholder);
            expect(due.placeholder).not.to.equal('');
            expect(trigger.getAttribute('aria-label')).to.equal(qs(dueRow, '.inspector-label').textContent);
            expect(dueRow.offsetHeight).to.equal(priorityRow.offsetHeight);
            expect(due.offsetWidth).to.equal(qs(priorityRow, 'platform-field').offsetWidth);
            const priority = shadow(qs(shadow(qs(priorityRow, 'platform-field')), 'platform-field-enum'));
            const priorityInput = qs(priority, '.field-pill-enum-input');
            expect(getComputedStyle(trigger).fontSize).to.equal(getComputedStyle(priorityInput).fontSize);
            const chevron = qs(priority, '.field-pill-enum-chevron platform-icon').getBoundingClientRect();
            const icon = qs(trigger, 'platform-icon').getBoundingClientRect();
            expect(icon.x + icon.width / 2).to.be.closeTo(chevron.x + chevron.width / 2, 1);
            trigger.click();
            await waitUntil(() => Boolean(picker.querySelector('.time-zone')));
            const zone = qs(picker, '.time-zone');
            expect(zone.title).to.equal(Intl.DateTimeFormat().resolvedOptions().timeZone);
            expect(zone.textContent).not.to.contain('/');
            await elementUpdated(el);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-deadline-open-320.png', x: 0, y: 0, width: 320, height: 760,
            });
            trigger.click();
            el.item = { ...a, due_date: '2026-12-24T11:30:00Z' };
            await waitUntil(() => Boolean(picker.querySelector('.trigger-text:not(.trigger-placeholder)')));
            const value = qs(picker, '.trigger-text');
            expect(value.scrollWidth).to.be.at.most(value.clientWidth + 1);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/networkle-deadline-320.png', x: 0, y: 0, width: 320, height: 760,
            });
        } finally {
            await setViewport({ width: 1280, height: 900 });
        }
    });

    it('opens once on Space and keeps failure and pending feedback local to each card', async () => {
        const bus = getPlatformBus();
        const board = await fixture<TestEl>(html`<platform-work-item-board .items=${[a,b]}></platform-work-item-board>`);
        const root = shadow(board);
        let opens = 0;
        board.addEventListener('work-item-open', () => opens++);
        qs(shadow(qs(root, 'platform-work-item-row')), 'button').focus();
        await sendKeys({ press: 'Space' });
        expect(opens).to.equal(1);
        const { REQUESTED, FAILED, SUCCEEDED } = workItemMoveOp.events;
        const first = bus.dispatch(REQUESTED, { work_item_id: 'a', state: 'in_progress' });
        const second = bus.dispatch(REQUESTED, { work_item_id: 'b', state: 'done' });
        await elementUpdated(board);
        expect(qsa(root, '[aria-busy="true"]')).to.have.length(2);
        bus.dispatch(FAILED, { message: 'No access' }, { causation_id: first!.id });
        await elementUpdated(board);
        expect(qs(root, '[data-state="open"] [role="alert"]').textContent).to.equal('No access');
        expect(qs(root, '[data-state="done"] platform-work-item-row').item.work_item_id).to.equal('b');
        const result = { ...b, state: 'done' };
        bus.dispatch(SUCCEEDED, { result }, { causation_id: second!.id });
        board.items = [a, result];
        await elementUpdated(board);
        expect(qsa(root, '[aria-busy="true"]')).to.be.empty;
        expect(qsa(root, '[role="alert"]')).to.have.length(1);
    });

    it('shows the current resource after confirmation and subsequent push, even with an old input snapshot', async () => {
        const bus = getPlatformBus();
        bus.dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        bus.dispatch(workItemsResource.events.LIST_LOADED, { items: [a] });
        const el = await fixture<TestEl>(html`<platform-work-item-detail .item=${a}></platform-work-item-detail>`);
        const field = () => qs(shadow(el), '.inspector-control platform-field');
        const move = bus.dispatch(workItemMoveOp.events.REQUESTED, { work_item_id: 'a', state: 'in_progress' });
        await elementUpdated(el);
        expect(field().disabled).to.be.true;
        const result = { ...a, state: 'in_progress', updated_at: '2026-01-02T00:00:00Z' };
        bus.dispatch(workItemMoveOp.events.SUCCEEDED, { result }, { causation_id: move!.id });
        await elementUpdated(el);
        expect(field().value).to.equal('in_progress');
        bus.dispatch('worktracker/work_item/moved', { work_item: {
            ...a, state: 'blocked', updated_at: '2026-01-03T00:00:00Z',
        } });
        await elementUpdated(el);
        expect(field().value).to.equal('blocked');
        expect(field().disabled).to.be.false;
        el.item = b;
        expect(await el.updateComplete).to.be.true;
        expect(qs(shadow(el), '.title-block platform-field').value).to.equal(b.title);
    });

    it('shares only simultaneous reads within a company and ignores the previous company response', async () => {
        const bus = getPlatformBus();
        const requests: string[] = [];
        const stop = bus.subscribeType(workItemGetOp.events.REQUESTED, event => requests.push(event.id));
        const host = await fixture<TestEl>(html`<div>
            <platform-work-item-badge interactive work-item-id="a"></platform-work-item-badge>
            <platform-work-item-badge interactive work-item-id="a"></platform-work-item-badge>
        </div>`);
        const badges = qsa(host, 'platform-work-item-badge');
        expect(requests).to.have.length(1);
        const button = (el: TestEl) => qs(shadow(el), 'button');
        expect(button(badges[0]!).disabled).to.be.true;
        bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' });
        await waitUntil(() => requests.length === 2);
        stop();
        bus.dispatch(workItemGetOp.events.SUCCEEDED, { result: a }, { causation_id: requests[0]! });
        await elementUpdated(badges[0]!);
        expect(button(badges[0]!).textContent).not.to.include(a.title);
        bus.dispatch(workItemGetOp.events.SUCCEEDED, { result: { ...a, title: 'New company' } }, { causation_id: requests[1]! });
        await waitUntil(() => badges.every(el => button(el).textContent?.includes('New company')));
        expect(button(badges[1]!).disabled).to.be.false;
    });

    it('checks access on every inspection, ignores a cached copy on denial and follows confirmed changes', async () => {
        const bus = getPlatformBus();
        bus.dispatch('team/members/loaded', { items: [{ user_id: 'u-1', name: 'Alex' }] });
        bus.dispatch(workItemsResource.events.LIST_LOADED, { items: [a] });
        const requests: string[] = [];
        const stop = bus.subscribeType(workItemGetOp.events.REQUESTED, event => requests.push(event.id));
        const inspect = () => fixture<TestEl>(html`<platform-work-item-detail layout="embed" work-item-id="a"></platform-work-item-detail>`);
        const denied = await inspect();
        const title = (el: TestEl) => shadow(el).querySelector<TestEl>('.title-block platform-field');
        expect(title(denied)).to.equal(null);
        bus.dispatch(workItemGetOp.events.FAILED, { message: 'No access' }, { causation_id: requests[0]! });
        await waitUntil(() => shadow(denied).querySelector('[role="status"]'));
        expect(title(denied)).to.equal(null);
        denied.remove();
        const detail = await inspect();
        const badge = await fixture<TestEl>(html`<platform-work-item-badge work-item-id="a" interactive></platform-work-item-badge>`);
        expect(requests).to.have.length(2);
        stop();
        bus.dispatch(workItemGetOp.events.SUCCEEDED, { result: a }, { causation_id: requests[1]! });
        await waitUntil(() => title(detail)?.value === a.title);
        bus.dispatch('worktracker/work_item/updated', { work_item: { ...a, title: 'Revised', updated_at: '2026-02-01T00:00:00Z' } });
        await waitUntil(() => shadow(badge).textContent?.includes('Revised') === true);
        expect(title(detail)?.value).to.equal('Revised');
        title(detail)!.dispatchEvent(new CustomEvent('change', { detail: { value: 'Local draft' } }));
        bus.dispatch('worktracker/work_item/updated', { work_item: { ...a, title: 'New version', updated_at: '2026-03-01T00:00:00Z' } });
        await waitUntil(() => shadow(badge).textContent?.includes('New version') === true);
        expect(title(detail)?.value).to.equal('Local draft');
    });

    it('keeps B when A finishes last and drops the preview after closing', async () => {
        const bus = getPlatformBus();
        const requests: string[] = [];
        const stop = bus.subscribeType(workItemGetOp.events.REQUESTED, event => requests.push(event.id));
        const el = await fixture<TestEl>(html`<platform-work-item-preview preview-open work-item-id="a"
            .anchorRect=${new DOMRect(20, 20, 100, 20)}></platform-work-item-preview>`);
        el.workItemId = 'b';
        await elementUpdated(el);
        stop();
        expect(requests).to.have.length(2);
        bus.dispatch(workItemGetOp.events.SUCCEEDED, { result: b }, { causation_id: requests[1]! });
        await waitUntil(() => shadow(el).textContent?.includes(b.title) === true);
        bus.dispatch(workItemGetOp.events.SUCCEEDED, { result: a }, { causation_id: requests[0]! });
        await elementUpdated(el);
        expect(shadow(el).textContent).to.include(b.title).and.not.include(a.title);
        el.previewOpen = false;
        await elementUpdated(el);
        expect(shadow(el).textContent).not.to.include(b.title);
    });

    it('holds a keyboard preview through focus transfer and closes it on Escape', async () => {
        const badge = await fixture<TestEl>(html`<platform-work-item-badge interactive .item=${a}></platform-work-item-badge>`);
        const trigger = qs(shadow(badge), 'button');
        // WebKit's default Tab cycle skips buttons. Option+Tab includes them.
        await sendKeys({ press: 'Alt+Tab' });
        await waitUntil(() => shadow(badge).activeElement === trigger);
        const preview = qs(shadow(badge), 'platform-work-item-preview');
        await waitUntil(() => preview.previewOpen);
        const card = qs(shadow(preview), 'platform-hover-card');
        await elementUpdated(card);
        expect(qs(shadow(card), 'platform-popover').role).to.equal('dialog');
        const open = qs(shadow(qs(shadow(preview), '.preview__footer platform-button')), 'button');
        expect(getComputedStyle(open).borderRadius).to.equal('9px');
        open.focus();
        expect(badge._previewPinned).to.be.true;
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !preview.previewOpen && shadow(badge).activeElement === trigger);
    });
});
