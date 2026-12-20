import { sendKeys } from '@web/test-runner-commands';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus, platformFileCreateOp } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import { documentsOp, documentUploadOp } from '../../../../apps/office/ui/events/resources/documents.resource.js';
import '../../../../apps/office/ui/modals/document-upload-modal.js';
import form_modal from '../../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import documents from '../../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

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
    let loseResponse: boolean;
    let aborted: number;
    let afterPart: (() => void | Promise<void>) | undefined;
    let namespaces: (string | null)[];
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [documentsOp, documentUploadOp, platformFileCreateOp] });
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', company_id: 'c1', raw: { user_id: 'u1' } } });
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { platform, documents, form_modal } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'documents' });
        created = [];
        bound = [];
        namespaces = [];
        failBinding = true;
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

    it('restarts a rejected transfer and cleans up its partial upload', async () => {
        failFile = true;
        const modal = await openUpload({ initialFiles: [file('a.pdf')] });
        const root = shadow(modal);
        await waitUntil(() => root.querySelector('.failed'), 'transfer failed');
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

