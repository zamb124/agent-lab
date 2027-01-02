import { expect } from '../helpers/render.js';
import { createEvent } from '@platform/lib/events/contract.js';
import { sortByInstant } from '@platform/lib/utils/instant.js';
import { wikiPagesResource } from '../../../../apps/wiki/ui/events/resources/pages.resource.js';

describe('Wiki UTC ordering', () => {
    const { slice, events } = wikiPagesResource;
    const page = {
        wiki_page_id: 'one', namespace: 'default', root_page_id: 'one',
        title: 'Original', updated_at: '2026-10-25T01:30:00Z', last_edited_by_user_id: 'owner',
    };
    const newer = { ...page, title: 'Next', updated_at: '2026-10-25T01:30:00.000001Z' };
    const list = (item: typeof page) => slice.reducer(slice.initial,
        createEvent(events.LIST_LOADED, { items: [item], total: 1 }));
    const update = (item: typeof page) => createEvent('wiki/page/updated', { page: item }, { source: 'ws' });

    it('sorts exact instants stably without mutating the source', () => {
        const equal = { ...page, title: 'Equal', updated_at: '2026-10-25T01:30:00.000000Z' };
        const source = Object.freeze([page, newer, equal]);
        expect(sortByInstant(source, item => item.updated_at, 'asc')).to.deep.equal([page, equal, newer]);
        expect(sortByInstant(source, item => item.updated_at, 'desc')).to.deep.equal([newer, page, equal]);
    });

    it('keeps the newer version in both the tree and the index after a late event', () => {
        const initial = list(page);
        expect(initial.items).to.deep.equal([page]);
        const next = slice.reducer(initial, update(newer));
        expect(next.items).to.deep.equal([newer]);
        expect(next.byId.one).to.deep.equal(newer);
        expect(slice.reducer(next, update(page))).to.equal(next);
    });

    it('never inserts another workspace or an unseen page from a company broadcast', () => {
        const initial = list(page);
        const foreign = { ...newer, namespace: 'other' };
        for (const event of [
            update(foreign), update({ ...newer, wiki_page_id: 'unseen' }),
            createEvent('wiki/page/moved', { page: foreign, previous_namespace: 'default' }, { source: 'ws' }),
            createEvent('wiki/page/created', { page: foreign }, { source: 'ws' }),
        ]) expect(slice.reducer(initial, event)).to.equal(initial);
    });

    it('rejects non-UTC timestamps in lists, updates and single-row sorts', () => {
        for (const updated_at of ['2026-10-25T01:30:00', '2026-10-25T03:30:00+02:00', '2026-10-25T01:30:00+00:00']) {
            const invalid = { ...page, updated_at };
            expect(() => list(invalid)).to.throw();
            expect(() => slice.reducer(list(page), update(invalid))).to.throw();
            expect(() => sortByInstant([invalid], item => item.updated_at, 'desc')).to.throw();
        }
    });
});
