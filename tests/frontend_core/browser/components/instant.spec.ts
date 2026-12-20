import { expect, fixture, html, oneEvent } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import { localMinute, resolveMinute } from '@platform/lib/utils/instant.js';
import type { PlatformDatePicker } from '@platform/lib/components/platform-date-picker.js';
import '@platform/lib/components/platform-date-picker.js';
import type { PlatformFieldDate } from '@platform/lib/components/fields/platform-field-date.js';
import '@platform/lib/components/fields/platform-field-date.js';

describe('civil time input', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('emits UTC only, requires a fold choice and blocks a gap in the shared date field', async () => {
        const field = await fixture<PlatformFieldDate>(html`
            <platform-field-date mode="edit" datetime zone="Europe/Berlin"
                .value=${'2026-10-24T23:45:00Z'}></platform-field-date>
        `);
        const picker = field.shadowRoot!.querySelector<PlatformDatePicker>('platform-date-picker')!;
        const sent: string[] = [];
        field.addEventListener('change', event => sent.push((event as CustomEvent).detail.value));
        picker._setTimeValue(150, 'single');
        picker._applyTimeChanges();
        await field.updateComplete;
        expect(sent).to.deep.equal([]);
        const options = field.shadowRoot!.querySelectorAll<HTMLInputElement>('input[type=radio]');
        expect(options.length).to.equal(2);
        options[1]!.click();
        await field.updateComplete;
        expect(sent).to.deep.equal(['2026-10-25T01:30:00Z']);
        field.value = '2026-03-29T00:45:00Z';
        await field.updateComplete;
        await picker.updateComplete;
        picker._setTimeValue(150, 'single');
        picker._applyTimeChanges();
        await field.updateComplete;
        expect(field.shadowRoot!.querySelector('[role=alert]')).to.exist;
        expect(sent).to.deep.equal(['2026-10-25T01:30:00Z']);
    });

    it('retains the chosen wall time until the event zone is known', async () => {
        const picker = await fixture<PlatformDatePicker>(html`
            <platform-date-picker mode="datetime" value-format="iso" .value=${'2026-03-08T02:30'}></platform-date-picker>
        `);
        expect(picker._buildExternalSingleValue()).to.equal('2026-03-08T02:30');
        picker._setTimeValue(165, 'single');
        const event = oneEvent(picker, 'change');
        picker._applyTimeChanges();
        await event;
        expect(picker.value).to.equal('2026-03-08T02:45');
        expect(resolveMinute(String(picker.value), 'America/New_York').value).to.equal(null);
        expect(resolveMinute(String(picker.value), 'Europe/Berlin').value).to.equal('2026-03-08T01:45:00Z');
    });

    it('does not submit the stale value of an optional Flow UI input while choosing a fold', () => {
        const store = new FlowUIStore();
        store.setDocument({ start_page_id: 'one', pages: [{ page_id: 'one', blocks: [
            { type: 'datetime_input', block_id: 'when', field: 'deadline', required: false },
        ] }] });
        store.setEdit('deadline', '2026-10-24T18:45:00.123456+05:45');
        expect(store.collectFields().fields).to.deep.equal({ deadline: '2026-10-24T13:00:00.123456Z' });
        const state = store.localState('when');
        const minute = '2026-10-25T02:30';
        state.pendingMinute = minute;
        expect(store.collectFields().missing.has('deadline')).to.equal(true);
        expect(store.collectFields().fields).to.deep.equal({});
        delete state.pendingMinute;
        const chosen = resolveMinute(minute, 'Europe/Berlin', '+01:00');
        store.setEdit('deadline', chosen.value);
        expect(store.collectFields().missing.size).to.equal(0);
        expect(store.collectFields().fields).to.deep.equal({ deadline: '2026-10-25T01:30:00Z' });
        expect(localMinute(String(store.fieldValue('deadline')), 'Asia/Kathmandu')).to.equal('2026-10-25T07:15');
    });
});
