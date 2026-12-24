import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { notesListResource } from '../../../../apps/networkle/ui/events/resources/notes.resource.js';
import { resetFactories } from '../../helpers/factory-fixtures.js';
import { prop } from '../../helpers/prop.js';
import { testEvent } from '../../helpers/bus-fixtures.js';

beforeEach(() => {
    resetFactories();
});

afterEach(() => {
    resetFactories();
});

describe('networkle/notes_list push merge', () => {
    it('preserves search ranking on push and removes notes that lost the selected tag', () => {
        const note = { entity_id: 'n1', namespace: 'default', tags: ['ideas'], name: 'Research' };
        const state = {
            ...notesListResource.slice.initial,
            filters: { namespace: 'default', q: 'paper', tags: ['ideas'] },
            items: [note],
        };
        const next = notesListResource.reducer(state, testEvent('networkle/note/updated', {
            note_id: 'n2', action: 'updated', note: { ...note, entity_id: 'n2' },
        }));
        expect(next.items).toEqual([note]);
        const removed = notesListResource.reducer(next, testEvent('networkle/note/updated', {
            note_id: 'n1', action: 'updated', note: { ...note, tags: ['work'] },
        }));
        expect(removed.items).toEqual([]);
    });

    it('merges note snapshot into items on networkle/note/updated', () => {
        const state = {
            ...notesListResource.slice.initial,
            items: [
                {
                    entity_id: 'note_1',
                    namespace: 'default',
                    entity_subtype: 'meeting',
                    note_date: '2026-07-20',
                    name: 'Old',
                },
            ],
            filters: {
                namespace: 'default',
                date_from: '2026-07-01',
                date_to: '2026-07-31',
            },
        };
        const next = notesListResource.reducer(state, testEvent('networkle/note/updated', {
                note_id: 'note_1',
                action: 'updated',
                note: {
                    entity_id: 'note_1',
                    namespace: 'default',
                    entity_subtype: 'meeting',
                    note_date: '2026-07-20',
                    name: 'New title',
                },
            }));
        expect(next.items).toHaveLength(1);
        expect(prop(next.items[0], 'name')).toBe('New title');
    });

    it('removes note on deleted action', () => {
        const state = {
            ...notesListResource.slice.initial,
            items: [
                { entity_id: 'note_1', namespace: 'default', note_date: '2026-07-20', name: 'A' },
                { entity_id: 'note_2', namespace: 'default', note_date: '2026-07-21', name: 'B' },
            ],
            filters: { namespace: 'default' },
        };
        const next = notesListResource.reducer(state, testEvent('networkle/note/updated', {
                note_id: 'note_1',
                action: 'deleted',
            }));
        expect(next.items.map((item) => prop(item, 'entity_id'))).toEqual(['note_2']);
    });

    it('ignores markdown started/partial without touching items', () => {
        const state = {
            ...notesListResource.slice.initial,
            items: [{ entity_id: 'note_1', namespace: 'default', note_date: '2026-07-20', name: 'A' }],
            filters: { namespace: 'default' },
        };
        const next = notesListResource.reducer(state, testEvent('networkle/note/updated', {
                note_id: 'note_1',
                action: 'updated',
                markdown_format: { phase: 'started', chunks_done: 0, chunks_total: 0 },
                note: {
                    entity_id: 'note_1',
                    namespace: 'default',
                    note_date: '2026-07-20',
                    name: 'Changed',
                },
            }));
        expect(next).toBe(state);
    });
});
