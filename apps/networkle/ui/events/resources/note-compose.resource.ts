// One-shot input for the journal editor, scoped like the persisted tab draft.
import { createSlice } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { NetworkleNoteComposeSlice } from '../networkle.types.js';

export const noteComposeSlice = createSlice({
    name: 'networkle/note_compose',
    extraInitial: { seed: null },
    extraEvents: { SEED_SET: 'seed_set' },
    actions: { setSeed: 'seed_set' },
    extraReducer: (state: NetworkleNoteComposeSlice, event) => {
        if (event.type !== 'networkle/note_compose/seed_set') return state;
        const payload = event.payload;
        if (!isPlainRecord(payload)) throw new Error('note_compose: seed payload required');
        if (payload.reset === true) return { ...state, seed: null };
        const { draftId, title, description } = payload;
        if (typeof draftId !== 'string' || typeof title !== 'string' || typeof description !== 'string') {
            throw new Error('note_compose: invalid note seed');
        }
        return { ...state, seed: { draftId, title, description } };
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/note_compose': typeof noteComposeSlice;
    }
}
