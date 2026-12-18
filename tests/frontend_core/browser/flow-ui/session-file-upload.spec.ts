import { PlatformFlowUI } from '../../../../core/frontend/static/lib/flow-ui/components/platform-flow-ui.js';
import { expect } from '../helpers/render.js';

describe('Session file ownership', () => {
    it('discards a delayed selection on navigation without clearing the new upload', async () => {
        const view = new PlatformFlowUI();
        view.store.interface = {
            flow_id: 'contracts', capabilities: { files: true },
            document: { pages: [], start_page_id: '' },
        };
        const field = { type: 'file', field: 'attachment' };
        const file = { file_id: 'a', original_name: 'report.pdf', content_type: 'application/pdf', file_size: 20 };
        const updates: Event[] = [];
        view.addEventListener('flow-ui-files-ready', event => updates.push(event));
        view.contextId = 'a';
        const pending = view.uploadFieldFiles(field, [file]);
        view.contextId = 'b';
        view.store.resetContext('b');
        const initial = view.store.fieldValue(field.field);
        view.store.setUploading(field.field, true);
        await pending;
        expect(view.store.uploading.has(field.field)).to.equal(true);
        expect(view.store.fieldValue(field.field)).to.deep.equal(initial);
        expect(updates).to.have.length(0);
        await view.uploadFieldFiles(field, [{ ...file, file_id: 'b' }]);
        expect(view.store.fieldValue(field.field)).to.deep.equal([{ ...file, file_id: 'b', url: null }]);
        expect(view.store.uploading.has(field.field)).to.equal(false);
        expect(updates).to.have.length(1);
    });
});
