import { expect, fixture, fixtureCleanup, html } from '../helpers/render.js';
import { qs, shadow } from '../helpers/dom.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { browserTimeZone } from '@platform/lib/utils/format-platform-date.js';
import { localMinute } from '@platform/lib/utils/instant.js';

async function calendarForm(stamp: unknown, day: unknown) {
    const host = new PlatformFlowUI();
    const page = { page_id: 'schedule', title: 'Schedule', blocks: [
        { type: 'datetime_input', block_id: 'deadline', field: 'due', default: '{source.at}',
            label: 'Deadline', error_message: '', required: false },
        { type: 'date_input', block_id: 'day', field: 'day', default: '2028-02-29',
            label: 'Day', error_message: '', required: true },
    ] };
    host.store.setDocument({ start_page_id: page.page_id, pages: [page] });
    host.store.setState({ source: { at: stamp }, day });
    const view = await fixture<HTMLElement>(html`<flow-ui-page .host=${host} .page=${page}></flow-ui-page>`);
    const root = shadow(view);
    expect(root.querySelector('.fu-block-error')?.textContent).to.equal(undefined);
    return {
        root, store: host.store,
        due: qs<HTMLInputElement>(root, 'input[type="datetime-local"]'),
        date: qs<HTMLInputElement>(root, 'input[type="date"]'),
    };
}

describe('Flow UI dates in templates and submitted fields', () => {
    afterEach(() => fixtureCleanup());

    it('submits the visible defaults with the correct instant, including seconds and microseconds', async () => {
        const { store, due, date } = await calendarForm('2026-10-25T02:30:59.123456+01:00', undefined);
        const utc = '2026-10-25T01:30:59.123456Z';
        expect(due.value).to.equal(localMinute(utc, browserTimeZone()));
        expect(date.value).to.equal('2028-02-29');
        expect(store.collectFields().missing.size).to.equal(0);
        expect(store.collectFields().fields).to.deep.equal({ due: utc, day: '2028-02-29' });
        due.value = '';
        due.dispatchEvent(new Event('change', { bubbles: true }));
        expect(store.collectFields().fields).to.deep.equal({ due: '', day: '2028-02-29' });
    });

    it('rejects an unzoned instant and a timestamp smuggled into a date without breaking the form', async () => {
        const { store, root, due, date } = await calendarForm('2026-10-25T02:30:00', '2026-10-25T00:00:00Z');
        expect(root.querySelectorAll('[role="alert"]')).to.have.length(2);
        expect(due.getAttribute('aria-invalid')).to.equal('true');
        expect(date.getAttribute('aria-invalid')).to.equal('true');
        expect(store.collectFields().fields).to.deep.equal({});
        expect([...store.collectFields().missing]).to.deep.equal(['due', 'day']);
        store.setEdit('due', '2026-10-25T02:30:00+02:00');
        store.setEdit('day', '2026-02-29');
        expect([...store.collectFields().missing]).to.deep.equal(['day']);
        store.setEdit('day', '2026-02-28');
        expect(store.collectFields().fields).to.deep.equal({ due: '2026-10-25T00:30:00Z', day: '2026-02-28' });
    });
});
