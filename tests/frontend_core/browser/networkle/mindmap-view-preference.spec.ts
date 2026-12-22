import { expect } from '../helpers/render.js';
import { storageRemove } from '@platform/lib/utils/platform-storage.js';
import {
    buildMindmapViewStorageKey,
    readMindmapView,
    writeMindmapView,
} from '../../../../apps/networkle/ui/_helpers/mindmap-view-preference.js';

describe('NETWORKLE mind map', () => {
    it('restores zoom and pan independently for numeric UUIDs in full and compact views', () => {
        const id = '075fe000-1234-4567-8999-123456789abc';
        const view = { zoom: 1.5, panUx: -30, panUy: 20 };
        const compact = { ...view, zoom: 0.5 };
        try {
            writeMindmapView(id, false, view);
            writeMindmapView(id, true, compact);
            expect(readMindmapView(id, false)).to.deep.equal(view);
            expect(readMindmapView(id, true)).to.deep.equal(compact);
        } finally {
            storageRemove(buildMindmapViewStorageKey(id, false));
            storageRemove(buildMindmapViewStorageKey(id, true));
        }
    });
});
