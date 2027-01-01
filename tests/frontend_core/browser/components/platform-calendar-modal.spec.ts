import { setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { installFetchMock } from '../helpers/fake-fetch.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { CALENDAR_EVENTS } from '@platform/lib/events/reducers/calendar.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-calendar-modal.js';

describe('platform-calendar-modal', () => {
    const viewport = { width: innerWidth, height: innerHeight };
    let modal: TestEl;
    let api: ReturnType<typeof installFetchMock>;

    function loadMeetings(count: number, day = '2026-12-16') {
        const items = Array.from({ length: count }, (_, index) => ({
            event_id: String(index), title: 'Встреча', source: 'platform', kind: 'meeting',
            timezone: 'UTC', start_at: new Date(day + 'T10:00:00').toISOString(), end_at: new Date(day + 'T11:00:00').toISOString(),
        }));
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENTS_LOADED, { items });
    }

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 320, height: 600 });
        api = installFetchMock();
        api.respondJson('GET', '/api/team/members', { items: [] });
        api.respondJson('GET', '/api/mail/bindings/me', { items: [], can_admin: false });
        api.respondJson('GET', '/api/calendar/integrations', { items: [] });
        api.respondJson('POST', '/api/calendar/events/list', { events: [] });
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.calendar', props: {} });
        await elementUpdated(stack);
        const frame = qs<TestEl>(document, 'platform-calendar-modal');
        await elementUpdated(frame);
        modal = qs(shadow(frame), 'platform-calendar');
        await elementUpdated(modal);
    });
    it('exposes an accessible dialog name even with the workspace toolbar', () => {
        const frame = shadow(qs<TestEl>(document, 'platform-calendar-modal'));
        const titleId = qs(frame, '[role="dialog"]').getAttribute('aria-labelledby');
        expect(titleId).to.be.a('string').and.not.empty;
        expect(qs(frame, '#' + titleId).textContent?.trim()).not.to.equal('');
    });

    afterEach(async () => {
        await setViewport(viewport);
        await elementUpdated(modal);
        api?.uninstall();
        document.querySelector('platform-calendar-modal')?.remove();
    });

    it('opens a new meeting with no conversation data and sends nothing on cancellation', async () => {
        document.querySelector('platform-calendar-modal')?.remove();
        modal = await fixture<TestEl>(html`<platform-calendar meetings-only .composeMeeting=${true}></platform-calendar>`);
        const root = shadow(modal);
        await waitUntil(() => !!root.querySelector('.event-compose'));
        expect(qs<HTMLInputElement>(root, '.event-compose-title-input').value).to.equal('');
        expect(modal._eventForm.attendees).to.deep.equal([]);
        expect(modal._eventForm.description).to.equal('');
        expect(modal._eventMetadata).to.deep.equal({});
        expect(modal._eventAttachments).to.deep.equal([]);
        expect(root.querySelector('.event-compose-row platform-button')).to.exist;
        const close = qs(root, '.event-dialog-icon-btn');
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
        expect(close.offsetWidth).to.equal(size);
        expect(close.offsetHeight).to.equal(size);
        close.click();
        await elementUpdated(modal);
        expect(root.querySelector('.event-compose')).to.equal(null);
        expect(api.calls.some(call => call.url.endsWith('/calendar/events'))).to.equal(false);
    });

    it('embeds the same calendar for meetings without the mail rail or a nested modal', async () => {
        document.querySelector('platform-calendar-modal')?.remove();
        modal = await fixture<TestEl>(html`<platform-calendar meetings-only style="height: 100dvh"></platform-calendar>`);
        const root = shadow(modal);
        await waitUntil(() => !!root.querySelector('.day-empty platform-button'));
        expect(root.querySelector('platform-mail-calendar-rail, .integrations-menu-anchor, .modal')).to.equal(null);
        qs(root, '.day-empty platform-button').click();
        await elementUpdated(modal);
        expect(qs<HTMLInputElement>(root, '.event-compose-title-input').value).to.equal('');
        expect(root.querySelector('.event-compose-select')).to.equal(null);
        loadMeetings(2);
        await elementUpdated(modal);
        expect(root.querySelector('.event-chip')).to.equal(null);
        for (const [width, height] of [[320, 568], [740, 360]] as const) {
            await setViewport({ width, height });
            await Promise.all(modal.getAnimations({ subtree: true }).filter(animation =>
                animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished));
            const form = qs(root, '.event-compose');
            expect(form.scrollWidth).to.be.at.most(form.clientWidth + 1);
            const button = qs(root, '.event-compose-submit-btn').getBoundingClientRect();
            expect(button.bottom).to.be.at.most(height);
            expect(form.clientHeight).to.be.greaterThan(120);
        }
    });

    it('rejects instant strings and non-existent dates before changing the visible day', () => {
        const anchor = modal._anchorDate;
        for (const value of ['2026-02-29', '2026-05-16T12:00:00Z', '2026-01-32', '0000-01-01']) {
            expect(() => modal._selectDate(value)).to.throw(RangeError);
            expect(modal._anchorDate).to.equal(anchor);
        }
    });

    it('resolves a whole date when local clocks skip midnight, and rejects the missing minute', async () => {
        modal._openCreateEventDialog();
        modal._onEventFormChange('timezone', 'America/Santiago');
        modal._onEventFormChange('start_at', '2024-09-08T00:00');
        modal._onEventFormChange('end_at', '2024-09-08T00:00');
        modal._onEventFormChange('all_day', true);
        await elementUpdated(modal);
        expect(modal._resolveTime('start_at').value).to.equal('2024-09-08T04:00:00Z');
        expect(modal._resolveTime('end_at').value).to.equal('2024-09-09T03:00:00Z');
        expect(shadow(modal).querySelector('.clock-notice')).to.equal(null);
        modal._onEventFormChange('all_day', false);
        await elementUpdated(modal);
        expect(modal._resolveTime('start_at').value).to.equal(null);
        expect(shadow(modal).querySelector('.clock-notice [role=alert]')).to.exist;
    });

    it('opens the calendar date of a saved all-day event across the date line', async () => {
        modal._eventRequestId = 'date-line';
        const event = {
            event_id: 'holiday', title: 'Holiday', timezone: 'Pacific/Kiritimati', all_day: true,
            start_at: '2026-12-15T10:00:00Z', end_at: '2026-12-16T10:00:00Z',
        };
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENT_CREATED, { event }, { causation_id: 'date-line' });
        await elementUpdated(modal);
        expect(modal._anchorDate).to.equal('2026-12-16');
    });

    it('protects pending changes until the matching outcome or disconnect', async () => {
        const prompts = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
        expect(prompts()).to.be.false;
        modal._eventRequestId = 'editing';
        await elementUpdated(modal);
        expect(prompts()).to.be.true;
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENT_DELETED, { event_id: 'other' }, { causation_id: 'unrelated' });
        await elementUpdated(modal);
        expect(prompts()).to.be.true;
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENT_DELETED, { event_id: 'current' }, { causation_id: 'editing' });
        await elementUpdated(modal);
        expect(prompts()).to.be.false;
        modal._eventRequestId = 'another-edit';
        await elementUpdated(modal);
        modal.remove();
        expect(prompts()).to.be.false;
    });

    it('keeps event fields and footer actions aligned across breakpoints', async () => {
        modal._fillFormFromEvent({
            event_id: 'edit', source: 'platform', title: 'Review', kind: 'event', timezone: 'UTC',
            start_at: '2026-12-16T10:00:00Z', end_at: '2026-12-16T11:00:00Z',
        });
        await elementUpdated(modal);
        const root = shadow(modal);
        const target = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
        for (const width of [1280, 900, 320]) {
            await setViewport({ width, height: 680 });
            const footer = qs(root, '.event-compose-footer');
            const controls = ['.event-compose-title-input', '.event-compose-select', '.event-compose-footer .btn-danger', '.event-compose-submit-btn'];
            for (const selector of controls) {
                const control = qs(root, selector);
                expect(control.offsetHeight, selector).to.equal(target);
                expect(getComputedStyle(control).borderRadius, selector).to.equal('10px');
            }
            const remove = qs(footer, '.btn-danger');
            const save = qs(footer, '.event-compose-submit-btn');
            expect(remove.offsetWidth).to.equal(save.offsetWidth);
            expect(remove.offsetTop).to.equal(save.offsetTop);
            expect(footer.scrollWidth).to.equal(footer.clientWidth);
            if (width === 320) {
                const suffix = document.createTextNode(' изменения встречи');
                save.append(suffix);
                expect(save.scrollWidth).to.equal(save.clientWidth);
                expect(remove.offsetHeight).to.equal(save.offsetHeight);
                suffix.remove();
            }
        }
    });

    it('preserves the open editor on unrelated calendar updates', async () => {
        const root = shadow(modal);
        modal._openCreateEventDialog();
        await elementUpdated(modal);
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENT_CREATED, { event: { event_id: 'other', timezone: 'UTC', start_at: '2026-12-16T10:00:00Z', end_at: '2026-12-16T11:00:00Z' } });
        await elementUpdated(modal);
        expect(root.querySelector('.event-compose')).to.exist;
    });

    it('uses full width for the week and keeps creation reachable on an empty day', async () => {
        getPlatformBus().dispatch(CALENDAR_EVENTS.EVENTS_LOADED, { items: [] });
        await elementUpdated(modal);
        const root = shadow(modal);
        expect(root.querySelectorAll('.strip-day')).to.have.length(7);
        expect(root.querySelectorAll('.strip-day[aria-pressed=true]')).to.have.length(1);
        expect(qs(root, '.calendar-main').clientWidth).to.be.greaterThan(310);
        expect(root.querySelector('platform-mail-calendar-rail')).to.equal(null);
        qs(root, '.integrations-menu-anchor > button').click();
        await elementUpdated(modal);
        expect(qs(root, '.integrations-dropdown platform-mail-calendar-rail')).to.exist;
        qs(root, '.integrations-menu-anchor > button').click();
        qs(root, '.day-empty platform-button').click();
        await elementUpdated(modal);
        const submit = qs(root, '.event-compose-submit-btn').getBoundingClientRect();
        expect(submit.bottom).to.be.at.most(600);
        expect(submit.top).to.be.greaterThan(0);
    });

    it('positions overlapping meetings side by side after async load and reuses the week', async () => {
        const root = shadow(modal);
        // Wait for the first range response before delivering the update for the same week.
        await waitUntil(() => api.calls.some(call => call.url.endsWith('/calendar/events/list'))
            && !getPlatformBus().getState().calendar.loading && !!root.querySelector('.day-empty'));
        loadMeetings(2, modal._anchorDate);
        await waitUntil(() => root.querySelectorAll('.day-event-block').length === 2);
        const bounds = Array.from(root.querySelectorAll('.day-event-block'), el => el.getBoundingClientRect());
        expect(bounds).to.have.length(2);
        const [first, second] = bounds;
        if (!first || !second) throw new Error('missing meeting');
        expect(first.right).to.be.at.most(second.left);
        expect(qs(root, '.day-timeline-scroll').scrollTop).to.be.greaterThan(0);
        const toolbar = qs(root, '.toolbar');
        expect(toolbar.scrollWidth).to.be.at.most(toolbar.clientWidth);
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
        for (const selector of ['.period-date-btn', '.btn-calendar-create', '.btn-icon']) {
            const action = qs(toolbar, selector);
            expect(action.offsetHeight, selector).to.equal(size);
            if (selector !== '.period-date-btn') expect(action.offsetWidth, selector).to.equal(size);
            expect(getComputedStyle(action).borderRadius, selector).to.equal('9999px');
        }
        const meeting = qs(root, '.day-event-block');
        meeting.setPointerCapture = () => {};
        const pointer = (type: string, dy: number) => meeting.dispatchEvent(new PointerEvent(type, {
            pointerId: 1, clientX: first.left + 18, clientY: first.top + dy,
        }));
        pointer('pointerdown', 8);
        await elementUpdated(modal);
        pointer('pointermove', 28);
        pointer('pointermove', 55);
        expect(modal.isUpdatePending).to.be.false;
        expect(qs(root, '.drag-ghost').style.translate).to.not.equal('');
        pointer('pointercancel', 55);
        await elementUpdated(modal);
        expect(root.querySelector('.drag-ghost')).to.equal(null);
        qs(root, '.strip-day:not(.has-events)').click();
        await elementUpdated(modal);
        expect(qs(root, '.day-empty')).to.exist;
        qs(root, '.strip-day.has-events').click();
        await elementUpdated(modal);
        expect(root.querySelectorAll('.day-event-block')).to.have.length(2);
        expect(api.calls.filter(call => call.url.endsWith('/calendar/events/list'))).to.have.length(1);
    });

    it('keeps busy month cells inside the grid and opens the selected day', async () => {
        await setViewport({ width: 920, height: 700 });
        const root = shadow(modal);
        await waitUntil(() => !!root.querySelector('.view-segment'));
        const segment = qs(root, '.view-segment');
        expect(getComputedStyle(segment).borderRadius).to.equal('9999px');
        expect(segment.querySelectorAll('button[aria-pressed="true"]')).to.have.length(1);
        for (const button of segment.querySelectorAll('button')) {
            expect(getComputedStyle(button).borderRadius).to.equal('9999px');
        }
        modal._view = 'month';
        modal._anchorDate = '2026-12-01';
        loadMeetings(5);
        await elementUpdated(modal);
        expect(root.querySelectorAll('.month-cell')).to.have.length(35);
        expect(modal._monthCells('2026-03-01')).to.have.length(42);
        const cell = qs(root, '.month-cell[data-iso="2026-12-16"]');
        expect(cell.querySelectorAll('.event-chip')).to.have.length(2);
        const more = qs(root, '.month-more');
        expect(more.textContent).to.contain('3');
        expect(more.getBoundingClientRect().bottom).to.be.at.most(cell.getBoundingClientRect().bottom);
        more.click();
        await elementUpdated(modal);
        expect(modal._anchorDate).to.equal('2026-12-16');
        expect(modal._view).to.equal('day');
        expect(root.querySelector('.event-dialog')).to.equal(null);
    });
});
