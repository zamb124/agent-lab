/**
 * Заголовок поиска wiki и каталога RAG совпадает с page-header:
 * один кегль, вес и трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import ragEn from '../../../../core/i18n/translations/en/rag.json' with { type: 'json' };
import { wikiSearchOp } from '../../../../apps/wiki/ui/events/resources/page-extras.resource.js';
import { documentsResource, documentUploadOp, documentRemoveOp } from '@platform/lib/events/resources/rag-documents.resource.js';
import { namespacesResource } from '@platform/lib/events/resources/rag-namespaces.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/wiki/ui/pages/wiki-search-page.js';
import '../../../../apps/rag/ui/pages/namespace-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/page-title-pages.png';
const realRequest = platformWs.request;

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedBundles() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, wiki: wikiEn, rag: ragEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'wiki' },
        { source: 'system' },
    );
}

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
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
                return Promise.resolve({ items: [] });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({
            factories: [wikiSearchOp, namespacesResource, documentsResource, documentUploadOp, documentRemoveOp],
        });
        seedBundles();
        await loadTokens();
        await setViewport({ width: 2600, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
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
