/**
 * platform.file_picker — выбор из Documents или upload через uploadSpec.
 */

import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import {
    createAsyncOp,
    getPlatformBus,
    CoreEvents,
} from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import { HttpError } from '@platform/lib/events/http.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import '@platform/lib/components/platform-file-picker-modal.js';
import { buildSyncMessageFileCreateSpecJson, buildWikiPageFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import {q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

let folderReads = 0;
let denyFolder = false;

const catalogsOp = createAsyncOp({
    name: 'test/picker_catalogs',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/catalogs', service: 'office' },
    request: async () => {
        folderReads++;
        return { items: [
            { catalog_id: 'cat-1', title: 'Wiki', file_count: 2 },
            { catalog_id: 'cat-2', title: 'Archive', file_count: 1 },
        ] };
    },
});

const documentsOp = createAsyncOp({
    name: 'test/picker_documents',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/documents', service: 'office' },
    request: async ({ payload }: { payload: any }) => {
        if (
            !payload
            || !Array.isArray(payload.catalog_ids)
            || payload.catalog_ids.length === 0
            || typeof payload.catalog_ids[0] !== 'string'
            || payload.catalog_ids[0].length === 0
        ) {
            throw new Error('test/picker_documents: catalog_ids required');
        }
        if (payload.catalog_ids[0] === 'cat-2') {
            if (denyFolder) throw new HttpError('private denial', 403, {});
            return { items: [{ file_id: 'doc-2', title: 'archive.png', file_category: 'image', file_size: 1024 }] };
        }
        return {
            items: [
                {
                    file_id: 'doc-image-1',
                    title: 'cover.png',
                    file_category: 'image',
                    file_size: 2048,
                    updated_at: '2026-07-28T12:00:00Z',
                },
                {
                    file_id: 'doc-pdf-1',
                    title: 'report.pdf',
                    file_category: 'file',
                    file_size: 4096,
                    updated_at: '2026-07-28T12:00:00Z',
                },
            ],
        };
    },
});

const searchOp = createAsyncOp({
    name: 'test/picker_search',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/documents/search', service: 'office' },
    request: async () => ({ items: [] }),
});

function jsonResponse(body: any, status = 200) {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json; charset=utf-8' },
    });
}

function installFetchMock() {
    const previousFetch = window.fetch;
    const transfers: string[] = [];
    let denied = false;
    let onPart: (() => void) | undefined;
    window.fetch = async (rawUrl, init: any = {}) => {
        const method = (init.method || 'GET').toUpperCase();
        const url = new URL(String(rawUrl), window.location.href);

        if (method === 'GET' && url.pathname === '/documents/api/v1/files/download/doc-image-1') {
            transfers.push('read');
            if (denied) return jsonResponse({}, 403);
            return new Response('png', {headers: {'content-type': 'image/png'}});
        }
        if (method === 'POST' && url.pathname.endsWith('/files/uploads')) {
            const request = JSON.parse(init.body);
            if (transfers.includes('read')) {
                expect(request.spec.source_kind).to.equal('sync_message');
                expect(request.spec.source_ref.channel_id).to.equal('ch-1');
                expect(request.original_name).to.equal('cover.png');
            } else {
                expect(request.spec.source_kind).to.equal('wiki_page');
                expect(request.spec.source_ref.wiki_page_id).to.equal('page-1');
                expect(request.original_name).to.equal('logo.png');
            }
            transfers.push('start');
            return jsonResponse({ upload_id: 'sample', chunk_size_bytes: 2 });
        }
        if (method === 'PUT' && url.pathname.includes('/files/uploads/sample/parts/')) {
            transfers.push(url.pathname.split('/').pop() + '=' + await init.body.text());
            onPart?.();
            return jsonResponse({});
        }
        if (method === 'DELETE' && url.pathname.endsWith('/files/uploads/sample')) {
            transfers.push('abort');
            return jsonResponse({});
        }
        if (method === 'POST' && url.pathname.endsWith('/files/uploads/sample/complete')) {
            transfers.push('complete');
            return jsonResponse({
                file_id: 'uploaded-1', original_name: 'logo.png', content_type: 'image/png', file_size: 3, is_public: false,
            });
        }
        if (method === 'GET' && url.pathname.startsWith('/api/i18n/')) {
            return jsonResponse({
                platform: {
                    modal: { close: 'Close' },
                    file_picker: {
                        title: 'Choose a file',
                        copy_notice: 'Copy to {destination}',
                        preview: 'Preview',
                        attach_copy: 'Attach a copy',
                        back: 'Back',
                        upload_failed: 'Failed',
                        catalogs: 'Folders',
                        no_catalogs: 'No folders yet',
                        search_label: 'Search',
                        search_placeholder: 'Search files…',
                        upload: 'Upload',
                        drop_title: 'Drop a file here or click to upload',
                        drop_hint: 'The file will appear in Documents',
                        uploading: 'Uploading…',
                        error_single_file: 'Choose a single file',
                        load_failed: 'Could not load files',
                        retry: 'Retry',
                        loading: 'Loading files…',
                        empty: 'No files in this folder',
                        cancel: 'Cancel',
                        error_not_image: 'Only images can be used here',
                        error_type_mismatch: 'This file type is not allowed',
                    },
                },
            });
        }
        if (method === 'GET' && url.pathname.startsWith('/static/core/assets/icons/')) {
            return new Response('<svg xmlns="http://www.w3.org/2000/svg"></svg>', {
                status: 200,
                headers: { 'content-type': 'image/svg+xml' },
            });
        }
        return previousFetch(rawUrl, init);
    };
    return {
        transfers,
        denyRead(value: boolean) { denied = value; },
        afterPart(callback: () => void) {
            onPart = callback;
        },
        uninstall() {
            window.fetch = previousFetch;
        },
    };
}

function openPicker(props: any) {
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
        kind: 'platform.file_picker',
        props: {
            uploadOpName: 'platform/file_create',
            uploadSpec: buildWikiPageFileCreateSpecJson({
                wikiPageId: 'page-1',
                namespaceId: 'knowledge',
            }),
            catalogsOpName: 'test/picker_catalogs',
            documentsOpName: 'test/picker_documents',
            searchOpName: 'test/picker_search',
            ...props,
        },
    });
}

describe('platform-file-picker-modal', () => {
    let fetchMock: ReturnType<typeof installFetchMock>;

    beforeEach(() => {
        folderReads = 0;
        denyFolder = false;
        resetPlatformState();
        bootstrapTestBus({
            factories: [catalogsOp, documentsOp, searchOp, platformFileCreateOp],
        });
        fetchMock = installFetchMock();
    });

    afterEach(() => {
        fetchMock.uninstall();
        qsa(document!, 'platform-file-picker-modal').forEach((node) => node.remove());
    });

    it('buildWikiPageFileCreateSpecJson задаёт wiki_page source', () => {
        const spec = JSON.parse(buildWikiPageFileCreateSpecJson({
            wikiPageId: 'page-1',
            namespaceId: 'knowledge',
            metadata: { purpose: 'wiki_cover' },
        }));
        expect(spec.source_kind).to.equal('wiki_page');
        expect(spec.source_ref.wiki_page_id).to.equal('page-1');
        expect(spec.source_ref.namespace_id).to.equal('knowledge');
        expect(spec.metadata.purpose).to.equal('wiki_cover');
    });

    async function selectForCopy(signal: AbortSignal, selected: string[]) {
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        openPicker({
            copyDestination: 'Test @company',
            destinationSignal: signal,
            uploadSpec: buildSyncMessageFileCreateSpecJson({channelId: 'ch-1'}),
            onSelect: (file: {file_id: string}) => selected.push(file.file_id),
        });
        await waitUntil(() => q(document!, 'platform-file-picker-modal[open]'));
        const root = shadow(qs(document!, 'platform-file-picker-modal'));
        await waitUntil(() => q(root, 'platform-file-card'));
        qs(shadow(qs(root, 'platform-file-card')), '.card').click();
        await waitUntil(() => q(root, '.confirm-copy'));
        expect(qs(root, '.copy-preview').textContent).to.contain('cover.png');
        expect(qs(root, '.copy-preview').textContent).to.contain('Test @company');
        expect(fetchMock.transfers).to.deep.equal([]);
        expect(selected).to.deep.equal([]);
        return root;
    }

    it('выбор документа требует согласия, чтения оригинала и новой записи в канале', async () => {
        const selected: string[] = [];
        const root = await selectForCopy(new AbortController().signal, selected);
        fetchMock.denyRead(true);
        qs(root, '.confirm-copy').click();
        await waitUntil(() => q(root, '[role="alert"]'));
        expect(selected).to.deep.equal([]);
        expect(fetchMock.transfers).to.deep.equal(['read']);
        fetchMock.denyRead(false);
        qs(root, '.confirm-copy').click();
        qs(root, '.confirm-copy').click();
        await waitUntil(() => selected.length > 0);
        expect(selected).to.deep.equal(['uploaded-1']);
        expect(fetchMock.transfers).to.deep.equal(['read', 'read', 'start', '1=pn', '2=g', 'complete']);
    });

    it('смена чата отменяет перенос и не отправляет файл другой компании', async () => {
        const selected: string[] = [];
        const controller = new AbortController();
        const root = await selectForCopy(controller.signal, selected);
        fetchMock.afterPart(() => controller.abort());
        qs(root, '.confirm-copy').click();
        await waitUntil(() => fetchMock.transfers.includes('abort'));
        expect(fetchMock.transfers).to.deep.equal(['read', 'start', '1=pn', 'abort']);
        expect(selected).to.deep.equal([]);
    });

    it('выбор карточки вызывает onSelect и закрывает модалку', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        let selected: { file_id?: string; original_name?: string; content_type?: string; is_public?: boolean } | null = null;
        openPicker({
            acceptMimePrefix: 'image/',
            onSelect: (file: any) => {
                selected = file;
            },
        });
        await elementUpdated(stack);

        await waitUntil(
            () => q(document!, 'platform-file-picker-modal') !== null,
            'file picker mounted',
        );
        const modal = qs(document!, 'platform-file-picker-modal');
        expect(modal).to.exist;

        await waitUntil(
            () => qsa(shadow(modal), 'platform-file-card').length > 0,
            'document cards rendered',
        );
        await elementUpdated(modal);

        const search = qs(shadow(modal), 'platform-field[input-type="search"]');
        const field = qs(shadow(search), 'platform-field-string');
        const input = qs<HTMLInputElement>(shadow(field), 'input[type="search"]');
        expect(input.disabled).to.equal(false);
        expect(input.getAttribute('aria-label')).to.equal('Search');

        const cards = qsa(shadow(modal), 'platform-file-card');
        expect(cards.length).to.equal(1);
        expect(cards[0]!.fileName).to.equal('cover.png');

        qs(shadow(cards[0]!), '.card').click();
        await waitUntil(() => selected !== null, 'onSelect called');
        expect(selected!.file_id).to.equal('doc-image-1');
        expect(fetchMock.transfers).to.deep.equal([]);
        expect(selected!.original_name).to.equal('cover.png');

        await waitUntil(
            () => q(document!, 'platform-file-picker-modal[open]') === null,
            'picker closed after select',
        );
    });

    it('does not offer a stale file after access is denied and retries only the selected folder', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const picked: string[] = [];
        openPicker({ acceptMimePrefix: 'image/', onSelect: (file: {file_id: string}) => picked.push(file.file_id) });
        await elementUpdated(stack);
        await waitUntil(() => q(document!, 'platform-file-picker-modal[open]'));
        const root = shadow(qs(document!, 'platform-file-picker-modal'));
        await waitUntil(() => q(root, 'platform-file-card'));
        const previous = qs(root, 'platform-file-card');
        const folder = qsa(root, '.catalog-btn')[1]!;
        denyFolder = true;
        folder.click();
        await waitUntil(() => q(root, '[role="alert"]'));
        expect(folder.getAttribute('aria-pressed')).to.equal('true');
        expect(q(root, 'platform-file-card')).to.equal(null);
        await waitUntil(() => q(root, '[role="alert"]')?.textContent === 'Could not load files', 'localized read failure');
        previous.dispatchEvent(new CustomEvent('open'));
        expect(picked).to.deep.equal([]);
        denyFolder = false;
        qs(shadow(qs(root, '.retry')), 'button').click();
        await waitUntil(() => q(root, 'platform-file-card')?.fileName === 'archive.png');
        expect(folderReads).to.equal(1);
        expect(q(root, '[role="alert"]')).to.equal(null);
        qs(shadow(qs(root, 'platform-file-card')), '.card').click();
        await waitUntil(() => picked.length === 1);
        expect(picked).to.deep.equal(['doc-2']);
    });

    it('rejects a multi-file drop without silently transferring the first file', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const picked: unknown[] = [];
        openPicker({ acceptMimePrefix: 'image/', onSelect: (file: unknown) => picked.push(file) });
        await elementUpdated(stack);
        await waitUntil(() => q(document!, 'platform-file-picker-modal[open]'));
        const root = shadow(qs(document!, 'platform-file-picker-modal'));
        const dataTransfer = new DataTransfer();
        for (const name of ['logo.png', 'second.png']) {
            dataTransfer.items.add(new File(['png'], name, { type: 'image/png' }));
        }
        const drop = new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true });
        qs(root, '.drop-zone').dispatchEvent(drop);
        expect(drop.defaultPrevented).to.equal(true);
        await waitUntil(() => q(root, '[role="alert"]')?.textContent === 'Choose a single file', 'translated single-file warning');
        expect(fetchMock.transfers).to.deep.equal([]);
        expect(picked).to.deep.equal([]);
    });

    it('при закрытии после вставки удаляет незавершённую загрузку и не выбирает файл', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        let selected = false;
        openPicker({ acceptMimePrefix: 'image/', onSelect: () => { selected = true; } });
        await elementUpdated(stack);
        await waitUntil(() => q(document!, 'platform-file-picker-modal[open]') !== null, 'picker is open');
        const modal = qs(document!, 'platform-file-picker-modal');
        await elementUpdated(modal);
        fetchMock.afterPart(() => qs(shadow(modal), 'platform-button[variant="ghost"]').click());
        const transfer = new DataTransfer();
        transfer.items.add(new File(['png'], 'logo.png', { type: 'image/png' }));
        qs(shadow(modal), '.drop-zone').dispatchEvent(new ClipboardEvent('paste', {
            bubbles: true, cancelable: true, clipboardData: transfer,
        }));
        await waitUntil(() => fetchMock.transfers.includes('abort'), 'upload aborted');
        expect(fetchMock.transfers).to.deep.equal(['start', '1=pn', 'abort']);
        expect(selected).to.equal(false);
    });

    for (const source of ['input', 'paste', 'drop']) {
        it(`загрузка через ${source} использует выбранное назначение`, async () => {
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            const selected: Array<{ file_id: string; original_name: string; content_type: string }> = [];
            openPicker({ acceptMimePrefix: 'image/', onSelect: (file: any) => selected.push(file) });
            await elementUpdated(stack);
            await waitUntil(() => q(document!, 'platform-file-picker-modal[open]') !== null, 'picker is open');
            const modal = qs(document!, 'platform-file-picker-modal');
            await elementUpdated(modal);
            const zone = qs(shadow(modal), '.drop-zone');
            const transfer = new DataTransfer();
            transfer.items.add(new File(['png'], 'logo.png', { type: 'image/png' }));
            if (source === 'input') {
                const input = qs<HTMLInputElement>(shadow(modal), 'input[type="file"]');
                input.files = transfer.files;
                input.dispatchEvent(new Event('change', { bubbles: true }));
            } else {
                const options = { bubbles: true, cancelable: true };
                const event = source === 'paste'
                    ? new ClipboardEvent('paste', { ...options, clipboardData: transfer })
                    : new DragEvent('drop', { ...options, dataTransfer: transfer });
                zone.dispatchEvent(event);
                expect(event.defaultPrevented).to.equal(true);
            }
            await waitUntil(() => selected.length > 0, 'upload onSelect called');
            expect(selected).to.have.length(1);
            expect(fetchMock.transfers).to.deep.equal(['start', '1=pn', '2=g', 'complete']);
            expect(selected[0]!.file_id).to.equal('uploaded-1');
            expect(selected[0]!.original_name).to.equal('logo.png');
            expect(selected[0]!.content_type).to.equal('image/png');
        });
    }
});
