import { expect } from '../../../../frontend_core/browser/helpers/render.js';
import { testEvent } from '../../../../frontend_core/helpers/bus-fixtures.js';
import { calendarReducer, initialCalendarState, CALENDAR_EVENTS } from '@platform/lib/events/reducers/calendar.js';
import { PlatformCalendar } from '@platform/lib/components/platform-calendar.js';

describe('platform-calendar', () => {
    it('uses the registered Core component for embedded schedules', () => {
        expect(customElements.get('platform-calendar')).to.equal(PlatformCalendar);
        const calendar = new PlatformCalendar();
        calendar.setAttribute('meetings-only', '');
        expect(calendar.meetingsOnly).to.equal(true);
        expect(calendar.dismissible).to.equal(false);
    });

    it('keeps the scheduled selection separate until Sync authorizes a new range', () => {
        const meeting = { event_id: 'existing' };
        const loaded = calendarReducer(initialCalendarState, testEvent(CALENDAR_EVENTS.EVENTS_LOADED, {
            scheduled_meetings_only: true, items: [meeting],
        }));
        const changed = calendarReducer(loaded, testEvent(CALENDAR_EVENTS.EVENT_CREATED, {
            event: { event_id: 'private' },
        }));
        expect(changed.scheduled.events).to.deep.equal([meeting]);
        expect(changed.scheduleRevision).to.be.greaterThan(loaded.scheduleRevision);
        const deleted = calendarReducer(changed, testEvent(CALENDAR_EVENTS.EVENT_DELETED, meeting));
        expect(deleted.scheduled.events).to.deep.equal([]);
    });
});
