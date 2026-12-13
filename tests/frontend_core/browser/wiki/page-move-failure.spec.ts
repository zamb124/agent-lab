/**
 * Перенос страницы wiki: модалка не закрывается при отказе,
 * выбранный родитель остаётся, причина — текст транспорта.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { wikiPagesResource, wikiPageCreateOp, wikiPageMoveOp, wikiPageMoveNamespaceOp, wikiPageDeleteOp } from '../../../../apps/wiki/ui/events/resources/pages.resource.js';
import { wikiNamespacesResource } from '../../../../apps/wiki/ui/events/resources/namespaces.resource.js';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/wiki/ui/modals/wiki-move-page-modal.js';
import '../../../../apps/wiki/ui/components/wiki-sidebar.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/wiki-move-pending.png';
const SHOT_FAILED = '/tmp/wiki-move-failed.png';
const SHOT_TREE_PENDING = '/tmp/wiki-move-tree-pending.png';
const SHOT_TREE_FAILED = '/tmp/wiki-move-tree-failed.png';
const PAGE_ID = 'page-terms';
const PARENT_ID = 'page-section';
const FAILURE = 'move rejected';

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

function seedWikiTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, wiki: wikiEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'wiki' },
        { source: 'system' },
    );
}

function modalRoot(): TestEl {
    const modal = document.querySelector('wiki-move-page-modal');
    if (!(modal instanceof HTMLElement)) throw new Error('move modal required');
    return modal as TestEl;
}

function parentField(): TestEl {
    const fields = shadow(modalRoot()).querySelectorAll('platform-field');
    const field = fields.item(1);
    if (!(field instanceof HTMLElement)) throw new Error('parent field required');
    return field as TestEl;
}

async function shootModal(path: string) {
    const panel = qs(shadow(modalRoot()), '.modal');
    const box = panel.getBoundingClientRect();
    if (box.width < 80 || box.height < 40) throw new Error('move modal has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('wiki page move failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/move_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 800);
                });
            }
            if (opts.type === 'wiki/pages/list_requested') {
                return Promise.resolve({
                    items: [
                        { wiki_page_id: PAGE_ID, title: 'Срок поставки', parent_page_id: null, namespace: 'docs', icon: '' },
                        { wiki_page_id: PARENT_ID, title: 'Раздел', parent_page_id: null, namespace: 'docs', icon: '' },
                    ],
                    total: 2,
                });
            }
            if (opts.type === 'wiki/namespaces/list_requested') {
                return Promise.resolve({ items: [{ name: 'docs' }], total: 1 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({
            factories: [syncSupportResolveOp, wikiPagesResource, wikiNamespacesResource, wikiPageCreateOp, wikiPageMoveOp, wikiPageMoveNamespaceOp, wikiPageDeleteOp],
        });
        seedWikiTranslations();
        await loadTokens();
        await setViewport({ width: 800, height: 640 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('wiki-move-page-modal, platform-modal-stack, wiki-sidebar').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('отказ оставляет модалку и выбранного родителя', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(wikiPagesResource.events.LIST_REQUESTED, {});
        getPlatformBus().dispatch(wikiNamespacesResource.events.LIST_REQUESTED, {});
        await waitUntil(() => {
            const slice = getPlatformBus().getState().wikiPages;
            return isPlainRecord(slice) && Array.isArray(slice.items) && slice.items.length === 2;
        }, 'pages loaded', { timeout: 4000 });
        seedWikiTranslations();

        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'wiki.move_page',
            props: { pageId: PAGE_ID },
        });
        await elementUpdated(stack);
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Move page') === true, 'modal open', { timeout: 4000 });
        seedWikiTranslations();

        parentField().dispatchEvent(new CustomEvent('change', { detail: { value: PARENT_ID }, bubbles: true }));
        await elementUpdated(modalRoot());
        expect(parentField().value).to.equal(PARENT_ID);

        qs(shadow(modalRoot()), '[data-wiki-move-submit]').click();
        await waitUntil(() => shadow(modalRoot()).textContent?.includes('Moving…') === true);
        seedWikiTranslations();
        expect(parentField().value).to.equal(PARENT_ID);
        await shootModal(SHOT_PENDING);

        await waitUntil(
            () => shadow(modalRoot()).textContent?.includes(FAILURE) === true,
            'move failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(document.querySelector('wiki-move-page-modal')).to.exist;
        expect(parentField().value).to.equal(PARENT_ID);
        expect(qs(shadow(modalRoot()), '.move-error').textContent).to.include(FAILURE);
        expect(shadow(modalRoot()).textContent).to.include('Move');
        await shootModal(SHOT_FAILED);
    });

    it('отказ переноса в дереве оставляет страницы и показывает причину', async () => {
        const sidebar = await fixture<TestEl>(html`<wiki-sidebar style="display:block;width:320px;height:640px"></wiki-sidebar>`);
        const treeText = () => {
            const tree = shadow(sidebar).querySelector('platform-tree');
            if (!(tree instanceof HTMLElement) || tree.shadowRoot === null) return '';
            return tree.shadowRoot.textContent ?? '';
        };
        await waitUntil(
            () => treeText().includes('Срок поставки') && treeText().includes('Раздел'),
            'tree loaded',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        const tree = qs(shadow(sidebar), 'platform-tree');
        tree.dispatchEvent(new CustomEvent('tree-move', {
            detail: { id: PAGE_ID, parent_id: PARENT_ID, position: 'inside', target_id: PARENT_ID },
            bubbles: true,
        }));
        await waitUntil(() => shadow(sidebar).textContent?.includes('Moving…') === true, 'tree moving');
        seedWikiTranslations();
        expect(treeText()).to.include('Срок поставки');
        expect(treeText()).to.include('Раздел');
        const pendingBox = sidebar.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_TREE_PENDING,
            x: pendingBox.x,
            y: pendingBox.y,
            width: pendingBox.width,
            height: pendingBox.height,
        });

        await waitUntil(
            () => shadow(sidebar).textContent?.includes(FAILURE) === true,
            'tree move failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(qs(shadow(sidebar), '.move-error').textContent).to.include(FAILURE);
        expect(treeText()).to.include('Срок поставки');
        expect(treeText()).to.include('Раздел');
        const failedBox = sidebar.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_TREE_FAILED,
            x: failedBox.x,
            y: failedBox.y,
            width: failedBox.width,
            height: failedBox.height,
        });
    });
});
