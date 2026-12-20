import { expect, fixture, html, oneEvent } from '../helpers/render.js';
import { ensureTokensLoaded } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { PlatformDataTableHost } from '@platform/lib/components/platform-data-table-host.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import { localMinute, resolveMinute } from '@platform/lib/utils/instant.js';
import type { PlatformDatePicker } from '@platform/lib/components/platform-date-picker.js';
import '@platform/lib/components/platform-date-picker.js';
import type { PlatformField } from '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/fields/platform-field.js';
import { InstantFields, type PlatformFieldDate } from '@platform/lib/components/fields/platform-field-date.js';

describe('civil time input', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('sends only canonical UTC from grid cell edits and rejects browser-dependent strings', async () => {
        await ensureTokensLoaded();
        const host = new PlatformDataTableHost();
        const column = { name: 'meeting', column_type: 'datetime', not_null: true };
        const edit = (input: string) => host._coercePatchValue(column, input);
        expect(edit('2026-10-25T02:30:00.123456+02:00')).to.equal('2026-10-25T00:30:00.123456Z');
        expect(edit('2026-10-25T02:30:00.123456+01:00')).to.equal('2026-10-25T01:30:00.123456Z');
        for (const bad of ['2026-02-29T00:00:00Z', '2026-01-01', '2026-10-25T02:30:00',
            '2026-10-25T02:30:00-00:00', '2026-10-25T02:30:00.1234567Z', '10/25/2026 02:30']) {
            expect(() => edit(bad), bad).to.throw();
        }
    });

    it('offers an explicit replacement on a skipped hour and keeps the date label stable', async () => {
        await ensureTokensLoaded();
        const field = await fixture<PlatformFieldDate>(html`
            <platform-field-date style="width: 264px" mode="edit" datetime zone="Europe/Berlin"
                .value=${'2026-03-29T00:45:00Z'}></platform-field-date>
        `);
        const picker = field.shadowRoot!.querySelector<PlatformDatePicker>('platform-date-picker')!;
        const sent: string[] = [];
        field.addEventListener('change', e => sent.push((e as CustomEvent).detail.value));
        picker._setTimeValue(150, 'single');
        picker._applyTimeChanges();
        await field.updateComplete;
        const replacement = field.shadowRoot!.querySelector<HTMLButtonElement>('.clock-notice button')!;
        expect(replacement.textContent).to.contain('03:30');
        expect(replacement.textContent).to.contain('29');
        expect(replacement.textContent).not.to.contain('2026-03-29');
        expect(field.scrollWidth).to.be.at.most(field.clientWidth);
        expect(replacement.getBoundingClientRect().height).to.be.at.least(44);
        expect(sent).to.deep.equal([]);
        replacement.click();
        await field.updateComplete;
        expect(sent).to.deep.equal(['2026-03-29T01:30:00Z']);
        expect(field.shadowRoot!.querySelector('[role=alert]')).to.equal(null);
        field.mode = 'view';
        field.datetime = false;
        field.zone = 'America/Los_Angeles';
        field.value = '2026-01-01';
        await field.updateComplete;
        expect(field.shadowRoot!.querySelector('.field-pill-readonly-text')!.textContent).to.match(/01[./]01[./]2026/);
    });

    it('passes a Kathmandu edit through the full field as UTC on the previous day', async () => {
        const input = await fixture<PlatformField>(html`
            <platform-field type="datetime" mode="edit" .config=${{ timezone: 'Asia/Kathmandu' }}
                .value=${'2026-12-19T18:20:00.987654Z'}></platform-field>
        `);
        const field = input.shadowRoot!.querySelector<PlatformFieldDate>('platform-field-date')!;
        await field.updateComplete;
        const picker = field.shadowRoot!.querySelector<PlatformDatePicker>('platform-date-picker')!;
        await picker.updateComplete;
        expect(picker.value).to.equal('2026-12-20T00:05');
        const sent: string[] = [];
        input.addEventListener('change', e => sent.push((e as CustomEvent).detail.value));
        picker._setTimeValue(10, 'single');
        picker._applyTimeChanges();
        await input.updateComplete;
        expect(sent).to.deep.equal(['2026-12-19T18:25:00Z']);
        expect(input.value).to.equal(sent[0]);
    });

    it('emits UTC only, requires a fold choice and blocks a gap in the shared date field', async () => {
        await ensureTokensLoaded();
        const field = await fixture<PlatformFieldDate>(html`
            <platform-field-date style="width: 264px" mode="edit" datetime zone="Europe/Berlin"
                .value=${'2026-10-24T23:45:00Z'}></platform-field-date>
        `);
        const picker = field.shadowRoot!.querySelector<PlatformDatePicker>('platform-date-picker')!;
        const times = new InstantFields(field);
        field.addEventListener('instant-validity', times.onValidity as EventListener);
        const sent: string[] = [];
        field.addEventListener('change', event => sent.push((event as CustomEvent).detail.value));
        picker._setTimeValue(150, 'single');
        picker._applyTimeChanges();
        await field.updateComplete;
        expect(sent).to.deep.equal([]);
        expect(times.invalid).to.equal(true);
        const options = field.shadowRoot!.querySelectorAll<HTMLInputElement>('input[type=radio]');
        expect(options.length).to.equal(2);
        expect(field.scrollWidth).to.be.at.most(field.clientWidth);
        for (const radio of options) {
            expect(radio.closest('label')!.getBoundingClientRect().height).to.be.at.least(44);
        }
        options[1]!.click();
        await field.updateComplete;
        expect(sent).to.deep.equal(['2026-10-25T01:30:00Z']);
        expect(times.invalid).to.equal(false);
        field.value = '2026-03-29T00:45:00Z';
        await field.updateComplete;
        await picker.updateComplete;
        picker._setTimeValue(150, 'single');
        picker._applyTimeChanges();
        await field.updateComplete;
        expect(field.shadowRoot!.querySelector('[role=alert]')).to.exist;
        expect(times.invalid).to.equal(true);
        times.reset();
        await field.updateComplete;
        expect(times.invalid).to.equal(false);
        expect(field.shadowRoot!.querySelector('[role=alert]')).to.equal(null);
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
