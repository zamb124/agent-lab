import { expect } from '../helpers/render.js';
import { createEvent } from '@platform/lib/events/contract.js';
import { dailyNotesUiSlice } from '../../../../apps/networkle/ui/events/resources/daily-notes-ui.resource.js';

describe('NETWORKLE daily notes calendar dates', () => {
    it('keeps the selected leap day and rejects times and impossible days at the event boundary', () => {
        const { slice } = dailyNotesUiSlice;
        const set = (from: string) => slice.reducer(slice.initial, createEvent(
            'networkle/daily_notes_ui/range_updated', { from, to: '2028-03-01' },
        ));
        expect(set('2028-02-29').range).to.deep.equal({ from: '2028-02-29', to: '2028-03-01' });
        for (const invalid of ['2026-02-29', '2028-02-29T00:00:00Z', '2028-W01-1', '20280229']) {
            expect(() => set(invalid)).to.throw('valid calendar days required');
        }
    });
});
