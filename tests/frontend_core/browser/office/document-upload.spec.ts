import { catalogsResource } from '../../../../apps/office/ui/events/resources/catalogs.resource.js';
import { prices } from '../helpers/company-prices.js';
import { shot } from '../helpers/screenshot.js';
import { officeDocument } from '../helpers/records.js';
import { emulateMedia, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, qsa, shadow, settleAnimations, type TestEl } from '../helpers/dom.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { CoreEvents, getPlatformBus, platformFileCreateOp } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import { documentsOp, documentUploadOp } from '../../../../apps/office/ui/events/resources/documents.resource.js';
import '../../../../apps/office/ui/modals/document-upload-modal.js';

function reply(data: unknown, status = 200) {
    return new Response(JSON.stringify(data), { status, headers: { 'content-type': 'application/json' } });
}

function file(name: string) {
    return new File(['abc'], name, { type: 'application/pdf' });
}

async function startUpload(props: Record<string, unknown>) {
    await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
        kind: 'office.document_upload', props: { catalogId: 'team', ...props },
    });
}

async function openUpload(props: Record<string, unknown> = {}) {
    await startUpload(props);
    await waitUntil(() => document.querySelector('office-document-upload-modal'), 'upload dialog');
    const modal = qs(document, 'office-document-upload-modal');
    await elementUpdated(modal);
    return modal;
}

function drop(target: HTMLElement, files: File[]) {
    const dataTransfer = new DataTransfer();
    for (const item of files) dataTransfer.items.add(item);
    target.dispatchEvent(new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }));
}

describe('Office upload via Files', function () {
    this.timeout(20000);
    let original: typeof fetch;
    let created: string[];
    let bound: string[];
    let failFile: boolean;
    let failBinding: boolean;
    let denyBinding: boolean;
    let loseResponse: boolean;
    let aborted: number;
    let afterPart: (() => void | Promise<void>) | undefined;
    let namespaces: (string | null)[];
    beforeEach(async () => {
        const bus = await bootstrapLocalizedTestBus('documents', {
            factories: [catalogsResource, documentsOp, documentUploadOp, platformFileCreateOp],
        });
        await ensureTokensLoaded();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', company_id: 'c1', raw: { user_id: 'u1' } } });
        created = [];
        bound = [];
        namespaces = [];
        failBinding = true;
        denyBinding = false;
        failFile = false;
        aborted = 0;
        loseResponse = false;
        afterPart = undefined;
        original = window.fetch;
        window.fetch = async (input, init) => {
            const path = new URL(input instanceof Request ? input.url : String(input), location.href).pathname;
            if (path.includes('/files/uploads') || path.endsWith('/documents/api/v1/documents')) {
                namespaces.push(new Headers(init?.headers).get('X-Platform-Namespace'));
            }
            if (path.endsWith('/files/uploads')) {
                const request = JSON.parse(String(init?.body));
                created.push(request.original_name);
                return reply({ upload_id: 'file-' + created.length, chunk_size_bytes: 2 });
            }
            if (path.includes('/files/uploads/') && init?.method === 'PUT') {
                await afterPart?.();
                if (failFile) return reply({ detail: 'Unavailable' }, 503);
                return reply({});
            }
            if (path.includes('/files/uploads/') && init?.method === 'DELETE') {
                aborted++;
                return reply({});
            }
            if (path.endsWith('/complete') && loseResponse) throw new TypeError('Connection lost');
            if (path.endsWith('/complete')) return reply({ file_id: path.split('/').at(-2) });
            if (path.endsWith('/documents/api/v1/documents') && init?.method === 'POST') {
                const body = JSON.parse(String(init.body));
                bound.push(body.file_id);
                if (denyBinding) return reply({ detail: 'Forbidden' }, 403);
                if (body.file_id === 'file-2' && failBinding) return reply({ detail: 'Unavailable' }, 503);
                return reply(body);
            }
            return original(input, init);
        };
    });
    afterEach(() => {
        window.fetch = original;
        fixtureCleanup();
        qsa(document, 'office-document-upload-modal').forEach(node => node.remove());
    });

    it('shows only indexing applicable to the destination and tracks its live status before upload', async () => {
        await setViewport({width: 390, height: 794});
        const previous = platformWs.request;
        const quote = prices('c1', '0');
        quote.user_id = 'u1';
        quote.model_routes.llm_vision = 'free';
        quote.rates.push({key: 'embedding', amount: '0.003', state: 'paid', example_quantity: null, example_total: null});
        const refresh = (enabled: boolean) => getPlatformBus().dispatch(catalogsResource.events.LIST_LOADED, {
            items: [{catalog_id: 'other', rag_index_enabled: true}, {catalog_id: 'team', rag_index_enabled: enabled}],
            total: 2,
        });
        try {
            platformWs.request = async () => quote;
            refresh(false);
            const modal = await openUpload();
            const root = shadow(modal);
            drop(qs(root, '.drop-zone'), [file('Договор.pdf')]);
            const selector = 'platform-price-chip[action=indexing]';
            expect(root.querySelector(selector)).to.equal(null);
            refresh(true);
            await waitUntil(() => !!root.querySelector(selector));
            const chip = shadow(qs(root, selector));
            await waitUntil(() => qs(chip, 'button').dataset.mode === 'paid');
            expect(qs(chip, '[data-primary=embedding]').textContent).to.contain('0,003');
            expect(qs(chip, '[data-model-stage=llm_vision]').dataset.route).to.equal('free');
            const form = qs(root, '.form-grid');
            await waitUntil(() => form.getBoundingClientRect().width > 0);
            await settleAnimations(qs(root, '.modal'));
            expect(form.scrollWidth).to.be.at.most(form.clientWidth + 1);
            await shot(form, '/tmp/office-index-390.png');
            refresh(false);
            await waitUntil(() => !root.querySelector(selector));
            expect(created).to.deep.equal([]);
        } finally {
            platformWs.request = previous;
            await setViewport({width: 1280, height: 800});
        }
    });

    it('retries only the failed registration without sending the bytes twice', async () => {
        const modal = await openUpload();
        const root = shadow(modal);
        const name = 'Согласованный план поставок на первый квартал.pdf';
        drop(qs(root, '.drop-zone'), [file('Смета.pdf'), file(name)]);
        await elementUpdated(modal);
        const save = qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button');
        save.click();
        save.click();
        await waitUntil(() => root.querySelector('.failed') && !save.disabled, 'one registration failed', { timeout: 5000 });
        expect(created).to.deep.equal(['Смета.pdf', name]);
        expect(bound).to.deep.equal(['file-1', 'file-2']);
        expect(save.disabled, 'partial failure must be retryable').to.be.false;
        expect(modal.isDirty).to.be.true;
        expect(qs(root, '.form-footer').textContent).to.contain('Отмена');
        expect(Object.keys(modal.transfer.state.lastRequest.payload)).to.deep.equal(['spec']);
        failBinding = false;
        save.click();
        await waitUntil(() => !modal.isConnected, 'closed after retry', { timeout: 5000 });
        expect(created).to.have.length(2);
        expect(bound).to.deep.equal(['file-1', 'file-2', 'file-2']);
        expect(namespaces.every(value => value === 'default')).to.be.true;
    });

    it('refreshes the original catalog without changing inspection or the checked files', async () => {
        const bus = getPlatformBus();
        const previous = platformWs.request;
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            requests.push(opts.payload);
            return { items: [
                officeDocument({ file_id: 'file-1', catalog_id: 'team', title: 'New.pdf' }),
                officeDocument({ file_id: 'old', catalog_id: 'team', title: 'Existing.pdf' }),
            ] };
        };
        try {
            bus.dispatch(documentsOp.actions.setActiveCatalog, { catalogId: 'team' });
            bus.dispatch(documentsOp.actions.setSelectedFile, { fileId: 'old' });
            bus.dispatch(documentsOp.actions.setFileSelection, { fileIds: ['old'] });
            await startUpload({ initialFiles: [file('New.pdf')] });
            const state = () => documentsOp.selectors.slice(bus.getState());
            await waitUntil(() => state().items?.length === 2, 'refreshed list');
            expect(requests).to.have.length(1);
            expect(requests[0]).to.deep.include({ catalog_ids: ['team'], q: null });
            expect(state().selectedFileId).to.equal('old');
            expect(state().selectedFileIds).to.deep.equal(['old']);
            await waitUntil(() => !document.querySelector('office-document-upload-modal'), 'upload closed');
        } finally {
            platformWs.request = previous;
        }
    });

    it('explains a folder permission change and reuses the file once access is restored', async () => {
        denyBinding = true;
        const modal = await openUpload({ initialFiles: [file('access.pdf')] });
        const root = shadow(modal);
        await waitUntil(() => root.querySelector('.failed'), 'registration denied');
        expect(qs(root, '.failed .status').textContent?.trim()).to.equal(modal.t('document_upload_modal.registration_denied'));
        denyBinding = false;
        qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button').click();
        await waitUntil(() => !modal.isConnected, 'registration confirmed');
        expect(created).to.deep.equal(['access.pdf']);
        expect(bound).to.deep.equal(['file-1', 'file-1']);
    });

    it('restarts a rejected transfer and cleans up its partial upload', async () => {
        failFile = true;
        const modal = await openUpload({ initialFiles: [file('a.pdf')] });
        const root = shadow(modal);
        await waitUntil(() => root.querySelector('.failed'), 'transfer failed');
        const help = root.querySelector<HTMLAnchorElement>('a[href*="/sync/support"]');
        expect(help?.search).to.equal('?from=documents&topic=upload');
        expect(help?.rel).to.equal('noopener noreferrer');
        expect(help?.href).not.to.contain('a.pdf');
        expect(aborted).to.equal(1);
        expect(bound).to.deep.equal([]);
        failFile = false;
        failBinding = false;
        qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button').click();
        await waitUntil(() => !modal.isConnected, 'closed after retry');
        expect(created).to.deep.equal(['a.pdf', 'a.pdf']);
        expect(bound).to.deep.equal(['file-2']);
    });

    it('does not resubmit an unacknowledged completion, even when another file is added', async () => {
        loseResponse = true;
        const modal = await openUpload({ initialFiles: [file('a.pdf')] });
        const root = shadow(modal);
        await waitUntil(() => root.querySelector('.unconfirmed'), 'completion not confirmed');
        const save = qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button');
        expect(save.disabled).to.be.true;
        expect(bound).to.deep.equal([]);
        loseResponse = false;
        failBinding = false;
        drop(qs(root, '.drop-zone'), [file('b.pdf')]);
        await elementUpdated(modal);
        save.click();
        await waitUntil(() => root.querySelector('.done'), 'second file added');
        expect(created).to.deep.equal(['a.pdf', 'b.pdf']);
        expect(bound).to.deep.equal(['file-2']);
        expect(qsa(root, '.unconfirmed')).to.have.length(1);
    });

    it('shows acknowledged bytes and stops between parts when detached', async () => {
        let resume!: () => void;
        const blocked = new Promise<void>(resolve => { resume = resolve; });
        let parts = 0;
        afterPart = () => ++parts === 2 ? blocked : undefined;
        const modal = await openUpload({ initialFiles: [file('same.pdf'), file('same.pdf')] });
        const root = shadow(modal);
        try {
            await waitUntil(() => root.querySelector('[role="progressbar"][aria-valuenow="66"]'), '2/3 bytes');
            expect(qsa(root, 'platform-file-card')).to.have.length(2);
            expect(qs(root, '.drop-zone').disabled).to.be.true;
            modal.remove();
        } finally {
            resume();
        }
        await waitUntil(() => aborted === 1, 'server cleanup');
        expect(created).to.have.length(1);
        expect(bound).to.deep.equal([]);
    });

    it('stops the current transfer without losing the queue or resending completed files', async () => {
        let resume!: () => void;
        const blocked = new Promise<void>(resolve => { resume = resolve; });
        let parts = 0;
        failBinding = false;
        afterPart = () => ++parts === 3 ? blocked : undefined;
        const modal = await openUpload({ initialFiles: [file('first.pdf'), file('next.pdf'), file('last.pdf')] });
        const root = shadow(modal);
        const stop = qs(shadow(qs(root, 'platform-button[variant="ghost"]')), 'button');
        try {
            await waitUntil(() => parts === 3, 'second file in progress');
            expect(stop.disabled).to.be.false;
            stop.click();
            await elementUpdated(modal);
            expect(stop.disabled).to.be.true;
        } finally {
            resume();
        }
        await waitUntil(() => root.querySelector('.stopped') && !modal.loading, 'batch stopped');
        expect(aborted).to.equal(1);
        expect(parts).to.equal(3);
        expect(bound).to.deep.equal(['file-1']);
        expect(qsa(root, '.pending')).to.have.length(1);
        qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button').click();
        await waitUntil(() => !modal.isConnected, 'remaining files uploaded');
        expect(created).to.deep.equal(['first.pdf', 'next.pdf', 'next.pdf', 'last.pdf']);
        expect(bound).to.deep.equal(['file-1', 'file-3', 'file-4']);
    });

    it('stops before the next part when the company changes', async () => {
        let parts = 0;
        afterPart = () => {
            parts++;
            getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
                user: { user_id: 'u2', company_id: 'other', raw: { user_id: 'u2' } },
            });
        };
        await startUpload({ initialFiles: [file('one.pdf'), file('two.pdf')] });
        await waitUntil(() => aborted === 1, 'old upload cancelled');
        expect(parts).to.equal(1);
        expect(bound).to.deep.equal([]);
        expect(created).to.have.length(1);
    });

    it('shows picker hover only on fine pointing devices and inset press without moving', async () => {
        await emulateMedia({ reducedMotion: 'reduce' });
        try {
            await sendMouse({ type: 'move', position: [0, 0] });
            const dialog = await openUpload();
            const root = shadow(dialog);
            qs(root, 'input[type="file"]').addEventListener('click', (event: Event) => event.preventDefault());
            const trigger = qs(root, '.drop-zone');
            await document.fonts.ready;
            // Measure after the opening transition and the first layout with loaded fonts.
            await new Promise(resolve => requestAnimationFrame(resolve));
            await Promise.all(qs(root, '.modal').getAnimations().map(animation => animation.finished));
            const bounds = trigger.getBoundingClientRect();
            const style = getComputedStyle(trigger);
            const rest = style.backgroundColor;
            const edge = style.boxShadow;
            expect(edge).to.include('inset');
            await sendMouse({ type: 'move', position: [Math.round(bounds.x + 12), Math.round(bounds.y + 12)] });
            if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
                expect(style.backgroundColor).not.to.equal(rest);
            } else {
                expect(style.backgroundColor).to.equal(rest);
            }
            await sendMouse({ type: 'down' });
            try {
                expect(style.boxShadow).not.to.equal(edge);
                expect(style.boxShadow).to.include('inset');
                expect(trigger.getBoundingClientRect().toJSON()).to.deep.equal(bounds.toJSON());
            } finally {
                await sendMouse({ type: 'up' });
            }
            expect(style.boxShadow).to.equal(edge);
        } finally {
            await sendMouse({ type: 'move', position: [0, 0] });
            await emulateMedia({ reducedMotion: 'no-preference' });
        }
    });

    it('keeps file drag feedback across descendants and accepts a drop on the queue once', async () => {
        const dialog = await openUpload();
        const root = shadow(dialog);
        const target = qs(root, '.file-drop-target');
        const trigger = qs(root, '.drop-zone');
        const dataTransfer = new DataTransfer();
        const drag = () => trigger.dispatchEvent(new DragEvent('dragover', { dataTransfer, bubbles: true, cancelable: true }));
        dataTransfer.setData('text/plain', 'plain text');
        expect(drag()).to.be.true;
        expect(target.hasAttribute('data-drag')).to.be.false;
        dataTransfer.items.add(file('a.pdf'));
        expect(drag()).to.be.false;
        trigger.dispatchEvent(new DragEvent('dragleave', { bubbles: true, relatedTarget: qs(trigger, 'platform-icon') }));
        expect(target.hasAttribute('data-drag')).to.be.true;
        trigger.dispatchEvent(new DragEvent('dragleave', { bubbles: true }));
        expect(target.hasAttribute('data-drag')).to.be.false;
        drag();
        drop(trigger, [file('a.pdf')]);
        await elementUpdated(dialog);
        expect(target.hasAttribute('data-drag')).to.be.false;
        drop(qs(root, '.file-list'), [file('b.pdf')]);
        await elementUpdated(dialog);
        expect(root.querySelectorAll('platform-file-card')).to.have.length(2);
    });

    it('opens the picker once per keyboard action and restores focus on removal', async () => {
        const dialog = await openUpload();
        const root = shadow(dialog);
        const trigger = qs(root, '.drop-zone');
        let picks = 0;
        qs(root, 'input[type="file"]').addEventListener('click', (event: Event) => {
            event.preventDefault();
            picks++;
        });
        trigger.focus();
        await sendKeys({ press: 'Enter' });
        await sendKeys({ press: 'Space' });
        expect(picks).to.equal(2);
        drop(trigger, [file('same.pdf'), file('same.pdf')]);
        await elementUpdated(dialog);
        qs(root, '.remove').click();
        await elementUpdated(dialog);
        expect(root.activeElement).to.equal(qs(root, '.remove'));
        qs(root, '.remove').click();
        await elementUpdated(dialog);
        expect(root.activeElement).to.equal(trigger);
        expect(dialog.isDirty).to.be.false;
        expect(created).to.have.length(0);
    });
});
