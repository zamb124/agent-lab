/**
 * Documents explorer: «Все документы» = корень namespace (каталоги, без GET /documents).
 */

import documentsEn from '../../../../core/i18n/translations/en/documents.json' with { type: 'json' };
import { officeDocument } from '../helpers/records.js';
import { prices } from '../helpers/company-prices.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { integrationStatusOp } from '../../../../apps/office/ui/events/resources/integration.resource.js';
import { namespacesResource } from '../../../../apps/office/ui/events/resources/namespaces.resource.js';
import { catalogsResource } from '../../../../apps/office/ui/events/resources/catalogs.resource.js';
import {
    documentsOp,
    deletedDocumentsOp,
    documentUploadOp,
    documentRemoveOp,
    documentRestoreOp,
    documentPermanentDeleteOp,
    documentShareCreateOp,
    documentMoveOp,
} from '../../../../apps/office/ui/events/resources/documents.resource.js';
import { catalogRagSearchOp } from '../../../../apps/office/ui/events/resources/catalog-rag-search.resource.js';
import '../../../../apps/office/ui/pages/documents-explorer-page.js';
import '../../../../apps/office/ui/components/office-sidebar.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    integrationStatusOp,
    namespacesResource,
    catalogsResource,
    documentsOp,
    deletedDocumentsOp,
    documentUploadOp,
    documentRemoveOp,
    documentRestoreOp,
    documentPermanentDeleteOp,
    documentShareCreateOp,
    documentMoveOp,
    catalogRagSearchOp,
];

const CATALOGS = [
    {
        catalog_id: 'cat-lara',
        title: 'lara',
        parent_catalog_id: null,
        file_count: 3,
        is_owner: true,
        company_visible: true,
        owner_user_id: 'u1',
        rag_index_enabled: false,
    },
    {
        catalog_id: 'cat-flows',
        title: 'Flows',
        parent_catalog_id: null,
        file_count: 1,
        is_owner: true,
        company_visible: true,
        owner_user_id: 'u1',
        rag_index_enabled: false,
    },
    {
        catalog_id: 'cat-flow-child',
        title: 'my-flow',
        parent_catalog_id: 'cat-flows',
        file_count: 1,
        is_owner: true,
        company_visible: true,
        owner_user_id: 'u1',
        rag_index_enabled: false,
    },
];

const FLOWS_DOC = officeDocument({
    file_id: 'file-in-flows', catalog_id: 'cat-flows', title: 'Data table.sqlite', file_category: 'data_table',
});

function asUrl(raw: any) {
    return new URL(String(raw), 'http://local.test');
}

function installOfficeFetch() {
    const prevFetch = window.fetch;
    window.fetch = async (url, init: any = {}) => {
        const method = (init.method || 'GET').toUpperCase();
        const raw = String(url);
        const pathname = asUrl(raw).pathname;
        if (
            pathname.startsWith('/static/core/assets/')
            || pathname.startsWith('/api/i18n/')
            || pathname.startsWith('/api/platform/')
            || pathname === '/health'
        ) {
            return prevFetch(url, init);
        }
        if (raw.includes('jsdelivr.net') || raw.startsWith('blob:')) {
            return new Response('<svg xmlns="http://www.w3.org/2000/svg"></svg>', {
                status: 200,
                headers: { 'content-type': 'image/svg+xml' },
            });
        }
        throw new Error(`fake fetch: no handler for ${method} ${raw}`);
    };
    return {
        uninstall() {
            window.fetch = prevFetch;
        },
    };
}

function installOfficeWs() {
    const files = [FLOWS_DOC, { ...FLOWS_DOC, file_id: 'second', title: 'Estimate.sqlite' }];
    const calls: any[] = [];
    const original = platformWs.request;
    platformWs.request = async (opts) => {
        if (!opts || typeof opts.type !== 'string') {
            throw new Error('office ws stub: opts.type required');
        }
        calls.push({ type: opts.type, payload: opts.payload });
        if (opts.type === 'frontend/billing/quotes_requested') return { ...prices('c1', '0'), user_id: 'u1' };
        if (opts.type === 'office/catalogs/list_requested') {
            return { items: CATALOGS };
        }
        if (opts.type === 'office/namespaces/list_requested') {
            return {
                items: [{ name: 'default', is_default: true }, { name: 'design' }],
                total: 2,
                limit: 200,
                offset: 0,
            };
        }
        if (opts.type === 'office/integration/status_requested') {
            return { configured: true };
        }
        if (opts.type === 'office/catalogs/rag_search_requested') {
            return {
                items: [{ ...FLOWS_DOC, snippet: 'Payment on delivery', page: 1, line: 3 }],
                searched: 1, complete: true,
            };
        }
        if (opts.type === 'office/documents/deleted_list_requested') {
            return { items: [{ ...FLOWS_DOC, title: 'Removed.xlsx' }] };
        }
        if (opts.type === 'office/documents/list_requested') {
            const payload = opts.payload;
            if (!payload || typeof payload !== 'object') {
                throw new Error('documents list without payload');
            }
            const catalogIds = (payload as Record<string, unknown>).catalog_ids;
            const ids: unknown[] = Array.isArray(catalogIds) ? catalogIds : [];
            if (ids.length === 0) {
                throw new Error('documents list without catalog_ids');
            }
            const items = ids.includes('cat-flows') ? files.slice() : [];
            return { items };
        }
        throw new Error(`unexpected ws: ${opts.type}`);
    };
    return {
        calls, files,
        uninstall() {
            platformWs.request = original;
        },
    };
}

function seedAuth() {
    getPlatformBus().dispatch(
        CoreEvents.AUTH_USER_LOADED,
        {
            user: {
                user_id: 'u1',
                name: 'Tester',
                company_id: 'c1',
                raw: { user_id: 'u1', emails: ['tester@example.com'] },
            },
        },
        { source: 'system' },
    );
}

function documentsListCalls(wsMock: any) {
    return wsMock.calls.filter((call: any) => call.type === 'office/documents/list_requested');
}

describe('office documents explorer root', function () {
    this.timeout(15000);
    let fetchMock: any;
    let wsMock: any;

    let originalUrl: string;
    beforeEach(async () => {
        originalUrl = location.href;
        window.localStorage.clear();
        fetchMock = installOfficeFetch();
        await bootstrapLocalizedTestBus('documents', { factories: FACTORIES, routes: [
            { key: 'documents_list', path: 'documents' },
            { key: 'document_editor', path: 'documents/edit/:fileId' },
        ] }, 'en');
        wsMock = installOfficeWs();
        seedAuth();
    });

    afterEach(() => {
        history.replaceState({}, '', originalUrl);
        fetchMock.uninstall();
        wsMock.uninstall();
        qsa(document!, 'office-documents-explorer-page, office-sidebar').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('reloads the catalog once for a change in the active company and namespace', async () => {
        const page = await fixture(html`<office-documents-explorer-page></office-documents-explorer-page>`);
        await waitUntil(() => qsa(shadow(page), 'platform-file-row[item-kind="catalog"]').length >= 2);
        expect(shadow(page).textContent).not.to.include('1 files');
        wsMock.calls.length = 0;
        const notify = (company_id: string, namespace: string, kind: 'catalog' | 'document') =>
            getPlatformBus().dispatch('office/entry/changed', { company_id, namespace, kind, entry_id: 'changed' });
        notify('other', 'default', 'catalog');
        notify('c1', 'design', 'catalog');
        notify('c1', 'default', 'document');
        await elementUpdated(page);
        const loads = () => wsMock.calls.filter((call: {type: string}) => call.type === 'office/catalogs/list_requested');
        expect(loads()).to.have.length(0);
        notify('c1', 'default', 'catalog');
        await waitUntil(() => loads().length > 0, 'reload current catalogs');
        await elementUpdated(page);
        expect(loads()).to.have.length(1);
        getPlatformBus().dispatch('office/entry/changed', {
            company_id: 'c1', namespace: 'default', kind: 'document', entry_id: 'new', counts_changed: true,
        });
        await waitUntil(() => loads().length === 2, 'refresh file counts after membership change');
        await elementUpdated(page);
        expect(loads()).to.have.length(2);
    });

    it('leaves room for documents in the root catalog at desktop and phone widths', async function () {
        await ensureTokensLoaded();
        const page = await fixture<TestEl>(html`
            <office-documents-explorer-page style="position:fixed;inset:0;background:var(--island-bg)"></office-documents-explorer-page>
        `);
        const root = shadow(page);
        await waitUntil(() => qsa(root, 'platform-file-row[item-kind="catalog"]').length >= 2);
        await document.fonts.ready;
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            for (const width of [1120, 390, 320]) {
                await setViewport({ width, height: 760 });
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                const files = qs(root, '.files-area');
                const bounds = files.getBoundingClientRect();
                const info = root.querySelector('office-file-details-panel')?.getBoundingClientRect();
                await executeServerCommand('review-screenshot', { path: `/tmp/office-catalog-${width}.png` });
                expect(files.scrollWidth).to.be.at.most(files.clientWidth + 1);
                expect(bounds.width).to.be.at.least(Math.min(files.parentElement!.clientWidth, 320) - 1);
                expect(bounds.height).to.be.at.least(160);
                if (info) expect(bounds.right <= info.left + 1 || bounds.bottom <= info.top + 1).to.equal(true);
            }
        } finally {
            await setViewport(viewport);
        }
    });

    it('корень показывает каталоги, без GET /documents; Flows и хлебная крошка корня', async () => {
        const host = await fixture<TestEl>(html`
            <div>
                <office-sidebar></office-sidebar>
                <office-documents-explorer-page></office-documents-explorer-page>
            </div>
        `);
        const page = qs(host!, 'office-documents-explorer-page');
        const sidebar = qs(host!, 'office-sidebar');
        await waitUntil(
            () => qsa(shadow(page), 'platform-file-row[item-kind="catalog"]').length >= 2,
            'root catalog rows',
            { timeout: 4000 },
        );
        await elementUpdated(page);

        expect(page._documents.state.activeCatalogId).to.equal(null);
        const rootRows = [...qsa(shadow(page), 'platform-file-row[item-kind="catalog"]')];
        const rootNames = rootRows.map((row) => row.getAttribute('file-name'));
        expect(rootNames).to.include('Flows');
        expect(rootNames).to.include('lara');
        expect(rootNames).to.not.include('my-flow');
        expect(q(shadow(page), 'platform-file-row[file-name="Data table.sqlite"]')).to.equal(null);
        expect(documentsListCalls(wsMock)).to.have.length(0);

        const toolbar = qs(shadow(page), 'office-file-toolbar');
        expect(toolbar.actionsDisabled).to.equal(true);
        const uploadBtn = qs(shadow(toolbar), 'platform-button[icon=upload]');
        expect(uploadBtn.disabled).to.equal(true);

        const flowsRow = rootRows.find((row) => row.getAttribute('file-name') === 'Flows');
        qs(shadow(flowsRow!), '.row').dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
        await waitUntil(
            () => q(shadow(page), 'platform-file-row[file-name="Data table.sqlite"]'),
            'flows catalog file row',
            { timeout: 4000 },
        );
        await elementUpdated(page);

        expect(page._documents.state.activeCatalogId).to.equal('cat-flows');
        const listCalls = documentsListCalls(wsMock);
        expect(listCalls.length).to.be.greaterThan(0);
        expect(listCalls.every((call: any) => Array.isArray(call.payload.catalog_ids) && call.payload.catalog_ids.includes('cat-flows'))).to.equal(true);
        expect(q(shadow(page), 'platform-file-row[file-name="Data table.sqlite"]')).to.exist;
        expect(q(shadow(page), 'platform-file-row[file-name="lara"]')).to.equal(null);

        const crumbs = [...qsa(shadow(toolbar), 'button.crumb')];
        expect(crumbs[0]!.disabled).to.equal(false);
        crumbs[0]!.click();
        await waitUntil(
            () => page._documents.state.activeCatalogId === null
                && q(shadow(page), 'platform-file-row[file-name="lara"]'),
            'breadcrumb back to root',
            { timeout: 4000 },
        );
        expect(q(shadow(page), 'platform-file-row[file-name="Data table.sqlite"]')).to.equal(null);

        const flowsAgain = qs(shadow(page), 'platform-file-row[file-name="Flows"]');
        qs(shadow(flowsAgain), '.row').dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
        await waitUntil(
            () => page._documents.state.activeCatalogId === 'cat-flows',
            'reopen flows catalog',
            { timeout: 4000 },
        );

        const rail = qs(shadow(sidebar), 'office-explorer-nav-rail');
        const allBtn = qs(shadow(rail), 'button.item');
        expect(allBtn).to.exist;
        (allBtn as TestEl).click();
        await waitUntil(
            () => page._documents.state.activeCatalogId === null
                && q(shadow(page), 'platform-file-row[file-name="lara"]'),
            'nav rail all documents',
            { timeout: 4000 },
        );
        expect(documentsListCalls(wsMock).every((call: any) => {
            const ids = call.payload && Array.isArray(call.payload.catalog_ids) ? call.payload.catalog_ids : [];
            return ids.length > 0;
        })).to.equal(true);
    });

    async function openFlows() {
        getPlatformBus().dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'documents_list', params: {}, pathname: '/documents',
            search: '?namespace=default&catalog_id=cat-flows',
        }, { source: 'system' });
        const page = await fixture<TestEl>(html`<office-documents-explorer-page></office-documents-explorer-page>`);
        await waitUntil(() => q(shadow(page), 'platform-file-row[item-key="second"]'), 'catalog files');
        return page;
    }

    it('returns to the opened file after reordering and keeps it visible on resize', async function () {
        this.timeout(20000);
        const files: typeof FLOWS_DOC[] = wsMock.files;
        files.push(...Array.from({ length: 40 }, (_, i) => ({ ...FLOWS_DOC, file_id: 'item-' + i, title: 'Sheet ' + i })));
        const page = await openFlows();
        page.style.cssText = 'width:1050px;height:580px';
        const target = '[item-key="item-24"]';
        const row = qs(shadow(page), target);
        const title = qs(shadow(row), '.file-name');
        qs(shadow(row), 'input').click();
        title.click();
        await elementUpdated(page);
        await document.fonts.ready;
        title.scrollIntoView({ block: 'center', behavior: 'instant' });
        const offset = (host: TestEl) => qs(shadow(host), target).getBoundingClientRect().top
            - qs(shadow(host), '.files-area').getBoundingClientRect().top;
        const previous = offset(page);
        expect(previous).to.be.greaterThan(5);
        row.dispatchEvent(new CustomEvent('activate'));
        page.remove();
        files.reverse();
        const returned = await openFlows();
        returned.style.cssText = 'width:1050px;height:580px';
        const area = qs(shadow(returned), '.files-area');
        const visible = () => offset(returned) >= -1
            && offset(returned) + qs(shadow(returned), target).offsetHeight <= area.clientHeight + 1;
        await waitUntil(() => returned._documents.state.items[0].file_id === 'item-39', 'refreshed order');
        expect(returned._documents.state.selectedFileId).to.equal('item-24');
        expect(returned._documents.state.selectedFileIds).to.deep.equal(['item-24']);
        await waitUntil(() => visible() && Math.abs(offset(returned) - previous) <= 2, 'restored file offset');
        expect(shadow(qs(shadow(returned), target)).activeElement).to.equal(qs(shadow(qs(shadow(returned), target)), '.file-name'));
        returned._documents.setViewMode({ viewMode: 'grid' });
        await elementUpdated(returned);
        await waitUntil(visible, 'same file visible in grid');
        returned.style.cssText = 'width:390px;height:680px';
        await waitUntil(visible, 'same card in narrow layout');
        area.scrollTop = 0;
        await waitUntil(() => !visible(), 'manual scroll');
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        returned.style.width = '440px';
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(area.scrollTop).to.equal(0);
    });

    it('sends external drops through the upload dialog only in a writable catalog', async () => {
        const page = await openFlows();
        const opened: unknown[] = [];
        const stop = getPlatformBus().subscribeType(CoreEvents.UI_MODAL_OPEN, event => opened.push(event.payload));
        try {
            const dataTransfer = new DataTransfer();
            const file = new File(['abc'], 'report.pdf');
            dataTransfer.items.add(file);
            const dropFiles = () => qs(shadow(page), '.page-body').dispatchEvent(
                new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }),
            );
            const drag = () => qs(shadow(page), '.page-body').dispatchEvent(
                new DragEvent('dragover', { dataTransfer, bubbles: true, cancelable: true }),
            );
            drag();
            await elementUpdated(page);
            expect(shadow(page).querySelector('.drop-overlay .index-cost')).to.equal(null);
            getPlatformBus().dispatch(catalogsResource.events.LIST_LOADED, {
                items: CATALOGS.map(item => ({...item, rag_index_enabled: item.catalog_id === 'cat-flows'})),
            });
            await waitUntil(() => shadow(page).querySelector('.drop-overlay .index-cost'));
            dropFiles();
            expect(opened).to.have.length(1);
            expect(opened[0]).to.deep.include({
                kind: 'office.document_upload', props: { catalogId: 'cat-flows', initialFiles: [file] },
            });
            dataTransfer.setData('application/x-office-file-id', 'second');
            dropFiles();
            expect(opened).to.have.length(1);
        } finally {
            stop();
        }
    });

    it('keeps inspection separate from checked files when switching layouts', async () => {
        const page = await openFlows();
        const root = shadow(page);
        const first = qs(root, 'platform-file-row[item-key="file-in-flows"]');
        const second = qs(root, 'platform-file-row[item-key="second"]');
        qs(shadow(first), '.file-name').click();
        await elementUpdated(page);
        expect(qs(shadow(first), '.file-name').getAttribute('aria-pressed')).to.equal('true');
        expect(qs(shadow(first), 'input').checked).to.equal(false);
        qs(shadow(second), 'input').click();
        await elementUpdated(page);
        expect(page._documents.state.selectedFileIds).to.deep.equal(['second']);
        expect(qs(shadow(second), '.file-name').getAttribute('aria-pressed')).to.equal('false');
        page._documents.setViewMode({ viewMode: 'grid' });
        await elementUpdated(page);
        const gridItem = qs(root, 'platform-file-card[item-key="second"]');
        const check = qs(shadow(gridItem), 'input');
        expect(check.checked).to.equal(true);
        check.click();
        await elementUpdated(page);
        expect(page._documents.state.selectedFileIds).to.deep.equal([]);
        expect(page._documents.state.selectedFileId).to.equal(FLOWS_DOC.file_id);
        expect(q(root, '.bulk-bar')).to.equal(null);
    });

    it('retains the focused file and check when the list changes order and label', async () => {
        const page = await openFlows();
        const root = shadow(page);
        const row = qs(root, 'platform-file-row[item-key="file-in-flows"]');
        qs(shadow(row), 'input').click();
        await elementUpdated(page);
        const title = qs(shadow(row), '.file-name');
        title.focus();
        const changed = { ...FLOWS_DOC, title: 'Updated.xlsx' };
        getPlatformBus().dispatch(documentsOp.events.SUCCEEDED, {
            request: { catalog_ids: ['cat-flows'] },
            result: { items: [{ ...FLOWS_DOC, file_id: 'second', title: 'Estimate.sqlite' }, changed] },
        });
        await elementUpdated(page);
        expect(qsa(root, 'platform-file-row[selectable]')[1] === row, 'same row at new position').to.be.true;
        expect(title.textContent.trim()).to.equal(changed.title);
        expect(qs(shadow(row), 'input').checked).to.be.true;
        expect(shadow(row).activeElement === title, 'filename remains focused').to.be.true;
    });

    it('clears disappeared files only on a full refresh of the same catalog', async () => {
        const page = await openFlows();
        const row = qs(shadow(page), 'platform-file-row[item-key="second"]');
        qs(shadow(row), '.file-name').click();
        qs(shadow(row), 'input').click();
        await elementUpdated(page);
        const reload = (q: string | null) => getPlatformBus().dispatch(documentsOp.events.SUCCEEDED, {
            request: { catalog_ids: ['cat-flows'], q }, result: { items: [FLOWS_DOC] },
        });
        reload('table');
        await elementUpdated(page);
        expect(page._documents.state.selectedFileIds).to.deep.equal(['second']);
        expect(page._documents.state.selectedFileId).to.equal('second');
        reload(null);
        await elementUpdated(page);
        expect(page._documents.state.selectedFileIds).to.deep.equal([]);
        expect(page._documents.state.selectedFileId).to.equal(null);
        expect(q(shadow(page), '.bulk-bar')).to.equal(null);
    });

    it('selects only visible starred files in a mixed catalog response', async () => {
        const page = await openFlows();
        const root = shadow(page);
        page._documents.toggleStarred({ fileId: 'second' });
        page._documents.setExplorerView({ explorerView: 'starred' });
        await waitUntil(() => page._documents.state.items.length === 2
            && qsa(root, 'platform-file-row[selectable]').length === 1, 'filtered list', { timeout: 4000 });
        const table = qs(root, 'platform-file-table');
        qs(shadow(table), 'input').click();
        await elementUpdated(page);
        expect(page._documents.state.selectedFileIds).to.deep.equal(['second']);
    });

    it('only offers trash actions and clears the restored file on acknowledgement', async () => {
        const page = await openFlows();
        const root = shadow(page);
        page._documents.setExplorerView({ explorerView: 'deleted' });
        const selector = 'platform-file-row[file-name="Removed.xlsx"]';
        await waitUntil(() => q(root, selector), 'deleted file available');
        const row = qs(root, selector);
        qs(shadow(row), '.file-name').click();
        qs(shadow(row), 'input').click();
        await elementUpdated(page);
        const details = shadow(qs(root, 'office-file-details-panel'));
        expect(qs(details, '.doc-title').textContent.trim()).to.equal('Removed.xlsx');
        expect(qs(details, '.btn-danger').textContent.trim()).to.equal(documentsEn.trash.deletePermanent);
        expect(qs(root, '.bulk-actions .btn-danger').textContent.trim()).to.equal(documentsEn.trash.deletePermanent);
        const trigger = qs(row, 'office-entry-actions-menu');
        qs(shadow(trigger), 'button').click();
        await elementUpdated(trigger);
        const menu = shadow(qs(shadow(trigger), 'platform-menu'));
        expect(qsa(menu, 'button.item').map(button => button.dataset.menuItem)).to.deep.equal(['restore', 'delete']);
        getPlatformBus().dispatch(documentRestoreOp.events.SUCCEEDED, { request: { file_id: FLOWS_DOC.file_id }, result: null });
        expect(page._documents.state.selectedFileId).to.equal(null);
        expect(page._documents.state.selectedFileIds).to.deep.equal([]);
    });

    it('only clears the confirmed ID, even for an empty server result', async () => {
        const page = await openFlows();
        const documents = page._documents;
        const id = FLOWS_DOC.file_id;
        documents.setSelectedFile({ fileId: id });
        documents.setFileSelection({ fileIds: [id, 'second'] });
        const bus = getPlatformBus();
        bus.dispatch(documentRemoveOp.events.FAILED, { message: 'Offline' });
        expect(documents.state.selectedFileIds).to.deep.equal([id, 'second']);
        bus.dispatch(documentRemoveOp.events.SUCCEEDED, { request: { file_id: 'second' }, result: null });
        expect(documents.state.selectedFileId).to.equal(id);
        expect(documents.state.selectedFileIds).to.deep.equal([id]);
        bus.dispatch(documentPermanentDeleteOp.events.SUCCEEDED, { request: { file_id: id }, result: null });
        expect(documents.state.selectedFileId).to.equal(null);
        expect(documents.state.selectedFileIds).to.deep.equal([]);
    });

    it('does not submit a bulk action after the visible selection changes during confirmation', async function () {
        const page = await openFlows();
        const root = shadow(page);
        page._documents.setFileSelection({ fileIds: ['second'] });
        await elementUpdated(page);
        qs(root, '.bulk-actions .btn-danger').click();
        await waitUntil(() => document.querySelector('platform-confirm-modal[open]') !== null, 'confirm dialog', { timeout: 5000 });
        const modal = qs(document, 'platform-confirm-modal');
        expect(shadow(modal).textContent).to.include('Estimate.sqlite');
        page._documents.setFileSelection({ fileIds: [FLOWS_DOC.file_id] });
        qs(shadow(modal), '.confirm-actions .btn-danger').click();
        await elementUpdated(page);
        expect(wsMock.calls.some((call: { type: string }) => call.type === 'office/documents/remove_requested')).to.be.false;
        expect(page._documents.state.selectedFileIds).to.deep.equal([FLOWS_DOC.file_id]);
    });

    it('limits text search to checked files until the user chooses the whole folder', async () => {
        getPlatformBus().dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'documents_list', params: {}, pathname: '/documents',
            search: '?namespace=default&catalog_id=cat-flows',
        }, { source: 'system' });
        const page = await fixture<TestEl>(html`<office-documents-explorer-page></office-documents-explorer-page>`);
        const root = shadow(page);
        const selector = 'platform-file-row[item-key="file-in-flows"]';
        await waitUntil(() => q(root, selector), 'catalog file available');
        qs(shadow(qs(root, selector)), 'input').click();
        await elementUpdated(page);
        const search = qs(root, '.bulk-actions .btn-secondary');
        expect(search.textContent.trim()).to.equal(documentsEn.bulk.search);
        search.click();
        await elementUpdated(page);
        const toolbar = qs(root, 'office-file-toolbar');
        expect(toolbar.getAttribute('search-mode')).to.equal('literal');
        expect(q(root, '.bulk-actions .btn-danger')).to.equal(null);
        toolbar.dispatchEvent(new CustomEvent('search-change', { detail: { searchQuery: 'Payment' } }));
        const calls = () => wsMock.calls.filter((item: { type: string }) => item.type === 'office/catalogs/rag_search_requested');
        await waitUntil(() => calls().length > 0, 'selection search');
        expect(calls()[0].payload.file_ids).to.deep.equal([FLOWS_DOC.file_id]);
        expect(calls()[0].payload.match_mode).to.equal('literal');
        const results = qs(root, 'office-catalog-semantic-search-results');
        await waitUntil(() => q(shadow(results), 'mark'), 'highlight available');
        qs(root, '.bulk-actions .btn-secondary').click();
        await waitUntil(() => calls().length > 1, 'expanded search');
        expect(calls()[1].payload.file_ids).to.equal(undefined);
        expect(calls()[1].payload.query).to.equal('Payment');
    });

    it('query catalog_id opens nested catalog after catalogs load', async () => {
        getPlatformBus().dispatch(
            CoreEvents.ROUTER_ROUTE_CHANGED,
            {
                routeKey: 'documents_list',
                params: {},
                pathname: '/documents',
                search: '?namespace=default&catalog_id=cat-flow-child',
            },
            { source: 'system' },
        );
        const host = await fixture<TestEl>(html`
            <div>
                <office-sidebar></office-sidebar>
                <office-documents-explorer-page></office-documents-explorer-page>
            </div>
        `);
        const page = qs(host!, 'office-documents-explorer-page');
        await waitUntil(
            () => page._documents.state.activeCatalogId === 'cat-flow-child',
            'deep link nested catalog',
            { timeout: 4000 },
        );
        await elementUpdated(page);
        expect(q(shadow(page), 'platform-file-row[file-name="lara"]')).to.equal(null);
        expect(q(shadow(page), 'platform-file-row[file-name="Flows"]')).to.equal(null);
        const toolbar = qs(shadow(page), 'office-file-toolbar');
        const crumbs = [...qsa(shadow(toolbar), 'button.crumb')];
        const crumbLabels = crumbs.map((crumb) => crumb.textContent.trim());
        expect(crumbLabels).to.include('my-flow');
    });

    it('releases the linked catalog on an explicit workspace switch and keeps the new scope', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'documents_list', params: {}, pathname: '/documents',
            search: '?namespace=default&catalog_id=cat-flow-child',
        }, { source: 'system' });
        const host = await fixture<TestEl>(html`
            <div>
                <office-sidebar></office-sidebar>
                <office-documents-explorer-page></office-documents-explorer-page>
            </div>
        `);
        const page = qs(host, 'office-documents-explorer-page');
        await waitUntil(() => page._documents.state.activeCatalogId === 'cat-flow-child');
        const picker = qs(shadow(qs(host, 'office-sidebar')), 'platform-sidebar-namespace-select');
        qs(shadow(picker), 'button[data-namespace]').click();
        await elementUpdated(picker);
        qs(shadow(qs(shadow(picker), 'platform-menu')), '[data-menu-item="design"]').click();
        await waitUntil(() => bus.getState().router.search === '' && page._documents.state.activeCatalogId === null);
        await elementUpdated(page);
        expect(bus.getState().ui.namespace.selectionByCompany.c1).to.equal('design');
        expect(qs(shadow(picker), 'button[data-namespace]').textContent?.trim()).to.equal('design');
    });

    it('query catalog_id without namespace opens catalog in default workspace', async () => {
        getPlatformBus().dispatch(
            CoreEvents.ROUTER_ROUTE_CHANGED,
            {
                routeKey: 'documents_list',
                params: {},
                pathname: '/documents',
                search: '?catalog_id=cat-flow-child',
            },
            { source: 'system' },
        );
        const host = await fixture<TestEl>(html`
            <div>
                <office-sidebar></office-sidebar>
                <office-documents-explorer-page></office-documents-explorer-page>
            </div>
        `);
        const page = qs(host!, 'office-documents-explorer-page');
        await waitUntil(
            () => page._documents.state.activeCatalogId === 'cat-flow-child',
            'deep link catalog without namespace',
            { timeout: 4000 },
        );
        await elementUpdated(page);
        expect(q(shadow(page), 'platform-file-row[file-name="lara"]')).to.equal(null);
        const toolbar = qs(shadow(page), 'office-file-toolbar');
        const crumbs = [...qsa(shadow(toolbar), 'button.crumb')];
        const crumbLabels = crumbs.map((crumb) => crumb.textContent.trim());
        expect(crumbLabels).to.include('my-flow');
    });
});
