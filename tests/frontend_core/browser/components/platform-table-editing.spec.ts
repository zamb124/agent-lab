import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { sendKeys } from '@web/test-runner-commands';
import '@platform/lib/components/platform-data-table-host.js';

describe('platform table-editing', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    const rows = [1, 2].map(row_id => ({ row_id, values: { name: 'row-' + row_id } }));
    const openConfig = { handler: 'data_table', data_table: {
        rows_url: '/tables', mutate_url: '/update',
        schema_snapshot: { tables: [{ name: 'items', columns: ['name', 'description', 'size', 'category']
            .map(name => ({ name, column_type: 'text' })) }] },
    } };

    it('edits by row ID across reordering, keeps scrolling local and restores the edited cell on Escape', async () => {
        const requests: string[] = [];
        const documents = { request: async (url: string) => { requests.push(url); return { items: rows }; } };
        const el = await fixture<TestEl>(html`<platform-data-table-host style="width: 290px"
            .openConfig=${openConfig} .documents=${documents}></platform-data-table-host>`);
        const root = shadow(el);
        await waitUntil(() => !!root.querySelector('td.cell-editable'));
        const grid = qs(root, '.grid-wrap');
        expect(grid.scrollWidth).to.be.greaterThan(grid.clientWidth);
        expect(el.scrollWidth).to.be.at.most(el.clientWidth + 1);
        const cell = qs(root, 'td.cell-editable');
        cell.focus();
        await sendKeys({ press: 'F2' });
        const input = qs<HTMLInputElement>(root, 'td.cell-editing input');
        expect(root.activeElement).to.equal(input);
        input.value = 'draft';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.setSelectionRange(1, 4);
        el._rows = [...rows].reverse();
        await elementUpdated(el);
        expect(qs(root, 'td.cell-editing input')).to.equal(input);
        expect(root.activeElement).to.equal(input);
        expect(input.value).to.equal('draft');
        expect([input.selectionStart, input.selectionEnd]).to.deep.equal([1, 4]);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true }));
        await sendKeys({ press: 'Escape' });
        await elementUpdated(el);
        expect(root.activeElement).to.equal(qs(root, 'tbody tr:last-child td.cell-editable'));
        expect(root.activeElement?.textContent?.trim()).to.equal('row-1');
        expect(requests).to.have.length(1);
    });

    it('ignores a superseded response even when both requests target the same table', async () => {
        const pending: Array<(data: unknown) => void> = [];
        const documents = { request: () => new Promise(resolve => pending.push(resolve)) };
        const el = await fixture<TestEl>(html`<platform-data-table-host
            .openConfig=${openConfig} .documents=${documents}></platform-data-table-host>`);
        await waitUntil(() => pending.length === 1);
        el.openConfig = { ...openConfig };
        expect(await el.updateComplete).to.be.true;
        expect(pending).to.have.length(2);
        pending[1]!({ items: [rows[1]] });
        await waitUntil(() => !!shadow(el).querySelector('tbody td.sys'));
        pending[0]!({ items: [rows[0]] });
        await elementUpdated(el);
        expect(qsa(shadow(el), 'tbody td.sys').map(td => td.textContent.trim())).to.deep.equal(['2']);
    });
});
