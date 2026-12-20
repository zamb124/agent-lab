import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import documents from '../../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import { documentsOp } from '../../../../apps/office/ui/events/resources/documents.resource.js';
import { documentEditorConfigOp } from '../../../../apps/office/ui/events/resources/editor.resource.js';
import '../../../../apps/office/ui/pages/document-editor-page.js';
import { ensureTokensLoaded, qs, qsa, settleAnimations, shadow, type TestEl } from '../helpers/dom.js';

function config(id: string) {
    return {
        file_id: id, title: id + ' · План поставок на первый квартал.html', handler: 'text',
        capabilities: { view: true, edit: false, preview: true },
        text: {
            stream_url: '/documents/api/v1/viewer-stream', content_type: 'text/html',
            presentation: 'html', default_view_mode: 'preview', edit_mode: false,
        },
    };
}

function reply(value: unknown, status = 200) {
    return new Response(JSON.stringify(value), { status, headers: { 'content-type': 'application/json' } });
}

async function openEditor() {
    const editor = await fixture<TestEl>(html`<office-document-editor-page .fileId=${'Q1'} style="height:100vh"></office-document-editor-page>`);
    const bus = getPlatformBus();
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { documents, platform } });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'documents' });
    await elementUpdated(editor);
    return editor;
}

describe('Office document stage', function () {
    this.timeout(20000);
    let original: typeof fetch;
    let load: (id: string) => Promise<Response>;
    const requests: string[] = [];
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus({ factories: [documentEditorConfigOp, documentsOp] });
        await ensureTokensLoaded();
        await setViewport({ width: 1120, height: 700 });
        document.body.style.cssText = 'margin:0;background:var(--bg-primary);font-family:var(--font-sans)';
        requests.length = 0;
        load = async id => reply(config(id));
        original = window.fetch;
        window.fetch = async (input, init) => {
            const path = new URL(input instanceof Request ? input.url : String(input), location.href).pathname;
            if (path.endsWith('/editor-config')) {
                const id = path.split('/').at(-2);
                if (!id) throw new Error('Missing document ID');
                requests.push(id);
                return load(id);
            }
            if (path.endsWith('/viewer-stream')) {
                return new Response('<meta charset="utf-8"><main style="max-width:42rem;margin:6vh auto;padding:0 6%;font:16px/1.55 system-ui;color:#222938"><small>ЛОГИСТИКА　/　Q1</small><h1>План поставок</h1><hr><h3>Январь</h3>Проверить остатки на складе и подтвердить первую отгрузку.<h3>Февраль</h3>Согласовать объём поставок со второй площадкой.</main>');
            }
            return original(input, init);
        };
    });
    afterEach(() => {
        window.fetch = original;
        fixtureCleanup();
    });

    it('keeps the filename visible and shares the keyboard mode switch at 320px', async () => {
        await setViewport({ width: 320, height: 568 });
        const page = await openEditor();
        const root = shadow(page);
        await waitUntil(() => root.querySelector('platform-document-viewer-host'), 'viewer');
        await document.fonts.ready;
        await settleAnimations(page);
        const bar = qs(root, '.stage-bar');
        expect(bar.scrollWidth).to.equal(bar.clientWidth);
        expect(qs(root, '.stage-title').clientWidth).to.be.at.least(200);
        expect(root.querySelector('.stage-chip')).to.equal(null);
        const mode = qs(root, 'platform-segmented-control');
        const buttons = qsa(shadow(mode), 'button');
        expect(buttons.map(b => b.getAttribute('aria-pressed'))).to.deep.equal(['true', 'false']);
        if (matchMedia('(pointer: coarse)').matches) {
            const back = qs(shadow(qs(root, '.stage-back')), 'button');
            for (const target of [back, ...buttons]) {
                const rect = target.getBoundingClientRect();
                expect(rect.width).to.be.at.least(48);
                expect(rect.height).to.be.at.least(48);
                expect(rect.right).to.be.at.most(innerWidth);
            }
            const source = qs(shadow(mode), 'button[aria-pressed="false"]').getBoundingClientRect();
            await executeServerCommand('tap-control', { x: source.left + source.width / 2, y: source.top + source.height / 2 });
        } else {
            buttons[0]?.focus();
            await sendKeys({ press: 'ArrowRight' });
        }
        await elementUpdated(page);
        expect(qs(root, 'platform-document-viewer-host').viewMode).to.equal('source');
        expect(requests).to.deep.equal(['Q1']);
        await setViewport({ width: 740, height: 360 });
        expect(bar.scrollWidth).to.equal(bar.clientWidth);
        expect(qs(root, 'platform-document-viewer-host').viewMode).to.equal('source');
        page.fileId = 'Q2';
        await waitUntil(() => root.querySelector('.stage-title')?.textContent?.includes('Q2'), 'second document');
        expect(qs(root, 'platform-document-viewer-host').viewMode).to.equal('preview');
    });

    it('returns to the original catalog only for the matching file and company', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', company_id: 'c1', raw: { user_id: 'u1' } } });
        bus.dispatch(documentsOp.actions.setActiveCatalog, { catalogId: 'current & next' });
        bus.dispatch(documentsOp.actions.recordRecentOpen, {
            fileId: 'Q1', offset: 80, companyId: 'c1', namespace: 'default', routeKey: 'documents_list',
        });
        const navigation: unknown[] = [];
        const stop = bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => navigation.push(event.payload));
        try {
            const page = await openEditor();
            const back = qs(shadow(qs(shadow(page), '.stage-back')), 'button');
            back.click();
            expect(navigation).to.deep.equal([{
                routeKey: 'documents_list', replace: true, params: {}, search: '?namespace=default&catalog_id=current+%26+next',
            }]);
            page.fileId = 'other';
            await elementUpdated(page);
            back.click();
            expect(navigation[1]).to.deep.equal({ routeKey: 'documents_list', replace: true, params: {} });
            page.fileId = 'Q1';
            bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'c2' });
            await elementUpdated(page);
            back.click();
            expect(navigation[2]).to.deep.equal({ routeKey: 'documents_list', replace: true, params: {} });
            expect(documentsOp.selectors.slice(bus.getState()).editorOrigin).to.equal(null);
        } finally {
            stop();
        }
    });

    it('never reports a save while loading or after rejection and retries in place', async () => {
        let fail!: (response: Response) => void;
        load = () => new Promise(resolve => { fail = resolve; });
        const page = await openEditor();
        const root = shadow(page);
        await waitUntil(() => requests.length === 1, 'first request');
        expect(root.textContent).not.to.contain('Сохранено');
        expect(root.querySelector('.skeleton-page')).to.exist;
        fail(reply({ detail: 'unavailable' }, 503));
        await waitUntil(() => root.querySelector('[role="alert"]'), 'local error');
        expect(root.textContent).not.to.contain('Сохранено');
        load = async id => reply(config(id));
        const retry = qs(shadow(qs(root, '.error platform-button')), 'button');
        retry.click();
        retry.click();
        await waitUntil(() => root.querySelector('platform-document-viewer-host'), 'recovered');
        expect(requests).to.deep.equal(['Q1', 'Q1']);
        expect(root.querySelector('[role="alert"]')).to.equal(null);
    });

    it('keeps the same editor mounted on error and blocks retry while changes are pending', async () => {
        const page = await openEditor();
        const root = shadow(page);
        await waitUntil(() => root.querySelector('platform-document-viewer-host'), 'viewer');
        const host = qs(root, 'platform-document-viewer-host');
        const state = (fileId: string, dirty: boolean) => host.dispatchEvent(new CustomEvent('document-state', {
            detail: { fileId, dirty },
        }));
        state('Q1', true);
        host.dispatchEvent(new CustomEvent('editor-error', { detail: { code: 'ds_error' } }));
        await elementUpdated(page);
        expect(qs(root, 'platform-document-viewer-host')).to.equal(host);
        expect(qs(root, '[role="alert"]')).to.exist;
        expect(qs(root, '.stage-chip')).to.exist;
        expect(root.querySelector('.error platform-button')).to.equal(null);
        state('Q2', false);
        await elementUpdated(page);
        expect(root.querySelector('.error platform-button')).to.equal(null);
        state('Q1', false);
        await elementUpdated(page);
        expect(qs(root, 'platform-document-viewer-host')).to.equal(host);
        expect(root.querySelector('.stage-chip')).to.equal(null);
        expect(qs(root, '.error platform-button')).to.exist;
        expect(requests).to.deep.equal(['Q1']);
    });

    it('does not mount another file after a delayed response', async () => {
        let finish!: (response: Response) => void;
        load = id => id === 'Q1' ? new Promise(resolve => { finish = resolve; }) : Promise.resolve(reply(config(id)));
        const page = await openEditor();
        const root = shadow(page);
        await waitUntil(() => requests.length === 1, 'first request');
        page.fileId = 'Q2';
        await waitUntil(() => root.querySelector('platform-document-viewer-host'), 'active document');
        const current = qs(root, 'platform-document-viewer-host');
        const bus = getPlatformBus();
        let received = false;
        const stop = bus.subscribeType(documentEditorConfigOp.events.SUCCEEDED, () => { received = true; });
        try {
            finish(reply(config('Q1')));
            await waitUntil(() => received, 'older response reached the bus');
        } finally {
            stop();
        }
        const response = documentEditorConfigOp.selectors.lastResult(bus.getState());
        expect(isPlainRecord(response) && response.file_id).to.equal('Q2');
        await elementUpdated(page);
        expect(qs(root, 'platform-document-viewer-host')).to.equal(current);
        expect(current.openConfig.file_id).to.equal('Q2');
        expect(qs(root, '.stage-title').textContent).to.contain('Q2');
    });
});
