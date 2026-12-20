/**
 * Заголовок поиска wiki и каталога RAG совпадает с page-header:
 * один кегль, вес и трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import ragEn from '../../../../core/i18n/translations/en/rag.json' with { type: 'json' };
import { wikiSearchOp } from '../../../../apps/wiki/ui/events/resources/page-extras.resource.js';
import { documentsResource, documentUploadOp, documentRemoveOp } from '@platform/lib/events/resources/rag-documents.resource.js';
import { namespacesResource } from '@platform/lib/events/resources/rag-namespaces.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/wiki/ui/pages/wiki-search-page.js';
import '../../../../apps/rag/ui/pages/namespace-page.js';
import { metrics, titleOf } from '../helpers/page-header.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/page-title-pages.png';
const realRequest = platformWs.request;

function seedBundles() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, platform: platformEn, wiki: wikiEn, rag: ragEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'wiki' },
        { source: 'system' },
    );
}

describe('workspace page titles', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'rag/namespaces/list_requested') {
                return Promise.resolve({ items: [{ name: 'docs' }], total: 1, limit: 50, offset: 0 });
            }
            if (opts.type === 'rag/documents/list_requested') {
                return Promise.resolve({ items: [], total: 0, offset: 0, limit: 100 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({
            factories: [wikiSearchOp, namespacesResource, documentsResource, documentUploadOp, documentRemoveOp],
        });
        seedBundles();
        await ensureTokensLoaded();
        await setViewport({ width: 2600, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('opens the same RAG file input from the keyboard and the header at 320px', async () => {
        await setViewport({ width: 320, height: 640 });
        const host = await fixture<TestEl>(html`<rag-namespace-page .namespaceId=${'docs'}></rag-namespace-page>`);
        const root = shadow(host);
        await waitUntil(() => !!root.querySelector('.drop-zone'));
        const button = qs(root, '.drop-zone');
        expect(button).to.be.instanceOf(HTMLButtonElement);
        expect(host.scrollWidth).to.be.at.most(host.clientWidth);
        expect(getComputedStyle(button).boxShadow).to.include('inset');
        let picked = 0;
        qs(root, 'input[type="file"]').addEventListener('click', (event: Event) => {
            event.preventDefault();
            picked++;
        });
        button.focus();
        await sendKeys({ press: 'Enter' });
        await sendKeys({ press: 'Space' });
        expect(picked).to.equal(2);
        qs(shadow(qs(root, '[icon="upload"]')), 'button').click();
        expect(picked).to.equal(3);
    });

    it('distinguishes a denied listing from an empty index and retries only the current namespace', async () => {
        const list = platformWs.request;
        let attempts = 0;
        platformWs.request = opts => {
            if (opts.type !== 'rag/documents/list_requested') return list(opts);
            attempts++;
            if (attempts === 1) return Promise.reject(new WsTransportError('private denial', 'forbidden'));
            return Promise.resolve({ items: [{ name: 'policy.pdf', document_id: 'd1', status: 'completed' }], total: 1, offset: 0, limit: 100 });
        };
        const host = await fixture<TestEl>(html`<rag-namespace-page .namespaceId=${'docs'}></rag-namespace-page>`);
        const root = shadow(host);
        await waitUntil(() => root.querySelector('[role="alert"]'));
        expect(qs(root, '[role="alert"]').textContent).to.equal(platformEn.rag_documents.unavailable);
        expect(root.querySelector('.drop-zone, platform-file-card')).to.equal(null);
        qs(shadow(qs(root, '.doc-feedback platform-button')), 'button').click();
        await waitUntil(() => root.querySelector('platform-file-card'));
        expect(attempts).to.equal(2);
        expect(qs(root, 'platform-file-card').fileName).to.equal('policy.pdf');
        expect(root.querySelector('[role="alert"]')).to.equal(null);
    });

    it('keeps the server total, offset and knowledge base when retrying a later page at 320px', async () => {
        await setViewport({ width: 320, height: 640 });
        const list = platformWs.request;
        const queries: unknown[] = [];
        platformWs.request = opts => {
            if (opts.type !== 'rag/documents/list_requested') return list(opts);
            queries.push(opts.payload);
            if (queries.length === 2) return Promise.reject(new WsTransportError('offline', 'unavailable'));
            const offset = queries.length === 3 ? 1 : 0;
            const items = [{ document_id: String(offset), name: `policy-${offset}.pdf`, status: 'completed' }];
            return Promise.resolve({ items, total: 2, offset, limit: 1 });
        };
        const host = await fixture<TestEl>(html`<rag-namespace-page .namespaceId=${'docs'}></rag-namespace-page>`);
        const root = shadow(host);
        const card = () => root.querySelector<TestEl>('platform-file-card');
        await waitUntil(() => card()?.fileName === 'policy-0.pdf');
        expect(qs(root, 'page-header').subtitle).to.include('2');
        expect(qs(root, '.doc-pages [role="status"]').textContent).to.equal('1–1 of 2');
        expect(host.scrollWidth).to.be.at.most(host.clientWidth);
        const next = qs(shadow(qs(root, '.doc-pages [icon="chevron-right"]')), 'button');
        next.click();
        next.click();
        await waitUntil(() => root.querySelector('[role="alert"]'));
        expect(card()).to.equal(null);
        expect(qs(root, 'page-header').subtitle).to.equal('');
        qs(shadow(qs(root, '.doc-feedback platform-button')), 'button').click();
        await waitUntil(() => card()?.fileName === 'policy-1.pdf');
        expect(qs(root, '.doc-pages [icon="chevron-right"]').disabled).to.be.true;
        qs(shadow(qs(root, '.doc-pages [icon="chevron-left"]')), 'button').click();
        await waitUntil(() => card()?.fileName === 'policy-0.pdf');
        expect(queries).to.deep.equal([
            { namespace_id: 'docs' },
            { namespace_id: 'docs', offset: 1, limit: 1 },
            { namespace_id: 'docs', offset: 1, limit: 1 },
            { namespace_id: 'docs', offset: 0, limit: 1 },
        ]);
    });

    it('поиск wiki и каталог RAG стоят тем же заголовком, что и page-header', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;width:760px;height:280px;">
                    <page-header id="tasks" title="Задачи" subtitle="Остров"></page-header>
                </platform-island>
                <platform-island padding="none" style="display:block;width:760px;height:280px;">
                    <wiki-search-page id="wiki" style="display:block;height:100%;"></wiki-search-page>
                </platform-island>
                <platform-island style="display:block;width:760px;height:280px;">
                    <rag-namespace-page id="rag" .namespaceId=${'docs'} style="display:block;height:100%;"></rag-namespace-page>
                </platform-island>
            </div>
        `);
        seedBundles();
        await waitUntil(
            () => titleOf('#tasks').textContent === 'Задачи'
                && titleOf('#wiki').textContent === 'Search the knowledge base'
                && titleOf('#rag').textContent === 'docs',
            'titles ready',
            { timeout: 4000 },
        );
        seedBundles();

        const tasks = metrics(titleOf('#tasks'));
        const wiki = metrics(titleOf('#wiki'));
        const rag = metrics(titleOf('#rag'));
        expect(tasks.size).to.equal(wiki.size);
        expect(tasks.size).to.equal(rag.size);
        expect(tasks.weight).to.equal(wiki.weight);
        expect(tasks.weight).to.equal(rag.weight);
        expect(tasks.tracking).to.equal(wiki.tracking);
        expect(tasks.tracking).to.equal(rag.tracking);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
