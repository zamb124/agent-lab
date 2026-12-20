import { fixture, html, expect, elementUpdated, waitUntil } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { createAsyncOp } from '@platform/lib/events/factories/async-op.js';
import { HttpError } from '@platform/lib/events/http.js';
import '@platform/lib/components/platform-file-attachments.js';

describe('File attachments', function () {
    this.timeout(10_000);

    async function mount(upload: (file: File, signal: AbortSignal) => Promise<unknown>) {
        resetPlatformState();
        bootstrapTestBus({factories:[createAsyncOp({
            name: 'platform/file_create', transport:'http', silent:true,
            request: ({payload}: {payload:unknown}) => {
                const {file, signal} = payload as {file:File; signal:AbortSignal};
                return upload(file, signal);
            },
        })]});
        await ensureTokensLoaded();
        const host = await fixture<TestEl>(html`<platform-file-attachments upload-spec="A"></platform-file-attachments>`);
        const root = shadow(host);
        const changes: string[][] = [];
        host.addEventListener('files-change', event => {
            host.files = (event as CustomEvent).detail.files;
            changes.push(host.files.map((file: {file_id:string}) => file.file_id));
        });
        function select(name: string) {
            const transfer = new DataTransfer();
            transfer.items.add(new File(['a'],name,{type:'text/plain'}));
            const input = qs<HTMLInputElement>(root,'input');
            input.files = transfer.files;
            input.dispatchEvent(new Event('change'));
        }
        return {host, root, select, changes};
    }

    function uploaded(name: string) {
        return {file_id:name, original_name:name, file_size:1, content_type:'text/plain'};
    }

    it('keeps the first file and retries only the failed upload, without duplicate IDs', async () => {
        const attempts: string[] = [];
        const {root, select, changes} = await mount(async file => {
            attempts.push(file.name);
            if (attempts.length === 2) throw new HttpError('Rejected', 409, null);
            return uploaded(file.name);
        });
        select('one.txt');
        await waitUntil(() => changes.length === 1, 'first upload');
        select('two.txt');
        await waitUntil(() => !!root.querySelector('[role=alert]'), 'local failure');
        expect(changes).to.deep.equal([['one.txt']]);
        expect(qs(root,'[role=alert]').textContent).to.include('two.txt');
        const retry = qs(root,'.retry-btn');
        const action = qs<HTMLButtonElement>(shadow(retry),'button');
        action.click();
        action.click();
        await waitUntil(() => changes.length === 2, 'second upload');
        expect(attempts).to.deep.equal(['one.txt','two.txt','two.txt']);
        expect(changes[1]).to.deep.equal(['one.txt','two.txt']);
        select('two.txt');
        await waitUntil(() => attempts.length === 4 && !qs(root,'.attach-btn').loading, 'deduplicated result');
        expect(changes).to.have.length(2);
        expect(root.querySelector('[role=alert]')).to.equal(null);
        const remove = qs(shadow(qs(root,'.remove-btn')),'button');
        expect(remove.getAttribute('aria-label')).to.contain('one.txt');
        remove.click();
        expect(changes[2]).to.deep.equal(['two.txt']);
    });

    it('cancels on a record change and refuses late results after losing edit access', async () => {
        const pending: {signal: AbortSignal; finish: () => void}[] = [];
        const {host, root, select, changes} = await mount((file, signal) => new Promise(resolve => {
            pending.push({signal, finish: () => resolve(uploaded(file.name))});
        }));
        select('previous.txt');
        await waitUntil(() => pending.length === 1);
        host.uploadSpec = 'B';
        await elementUpdated(host);
        expect(pending[0]!.signal.aborted).to.be.true;
        select('current.txt');
        await waitUntil(() => pending.length === 2);
        pending[0]!.finish();
        await elementUpdated(host);
        expect(qs(root,'.attach-btn').loading).to.be.true;
        host.readonly = true;
        await elementUpdated(host);
        expect(pending[1]!.signal.aborted).to.be.true;
        pending[1]!.finish();
        await elementUpdated(host);
        expect(changes).to.be.empty;
        expect(root.querySelector('input, .retry-btn, .attach-btn')).to.equal(null);
    });
});
