/**
 * Удаление страницы wiki: страница остаётся, пока сервер не подтвердил.
 * Отказ показывает текст транспорта и не уводит с экрана.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { syncSupportResolveOp } from '@platform/lib/events/resources/sync-support.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { WikiApp } from '../../../../apps/wiki/ui/app/wiki-app.js';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '../../../../apps/wiki/ui/pages/wiki-page-view.js';
import '../../../../apps/wiki/ui/components/wiki-sidebar.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/wiki-delete-pending.png';
const SHOT_FAILED = '/tmp/wiki-delete-failed.png';
const SHOT_TREE_PENDING = '/tmp/wiki-delete-tree-pending.png';
const SHOT_TREE_FAILED = '/tmp/wiki-delete-tree-failed.png';
const PAGE_ID = 'page-terms';
const TITLE = 'Срок поставки';
const FAILURE = 'delete rejected';

const PAGE = {
    wiki_page_id: PAGE_ID,
    company_id: 'cmp_1',
    namespace: 'docs',
    title: TITLE,
    content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Нужно уточнить дату.' }] }] },
    icon: '📄',
    cover_url: '',
    is_published: true,
    is_full_width: false,
    is_template: false,
    parent_page_id: null,
    root_page_id: PAGE_ID,
    depth: 0,
    position: 0,
    created_by_user_id: 'usr_1',
    last_edited_by_user_id: 'usr_1',
    created_at: '2026-11-28T10:00:00Z',
    updated_at: '2026-11-28T10:00:00Z',
    text_markdown: 'Нужно уточнить дату.',
    company_visible: true,
    link_enabled: false,
    link_permission: 'viewer',
    revision_count: 1,
    deleted_at: null,
    published_at: '2026-11-28T10:00:00Z',
};

const realRequest = platformWs.request;
let listCalls = 0;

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

function viewRoot(): TestEl {
    const view = document.querySelector('wiki-page-view');
    if (!(view instanceof HTMLElement)) throw new Error('wiki page required');
    return view as TestEl;
}

async function confirmDelete() {
    await waitUntil(() => {
        const modal = document.querySelector('platform-confirm-modal');
        if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) return false;
        return modal.shadowRoot.textContent?.includes('Delete the page?') === true;
    }, 'confirm open', { timeout: 4000 });
    const modal = document.querySelector('platform-confirm-modal');
    if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) {
        throw new Error('confirm modal required');
    }
    const button = modal.shadowRoot.querySelector('.btn-danger');
    if (!(button instanceof HTMLElement)) throw new Error('confirm button required');
    button.click();
}

async function shootTitle(path: string) {
    const title = qs(shadow(viewRoot()), '.title-row');
    const status = qs(shadow(viewRoot()), '.delete-state');
    title.scrollIntoView({ block: 'center' });
    const top = title.getBoundingClientRect();
    const bottom = status.getBoundingClientRect();
    const x = Math.min(top.x, bottom.x);
    const y = top.y;
    const width = Math.max(top.right, bottom.right) - x;
    const height = bottom.bottom - y;
    if (width < 80 || height < 24) throw new Error('delete frame has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, x - 8),
        y: Math.max(0, y - 8),
        width: width + 16,
        height: height + 16,
    });
}

describe('wiki page delete failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        listCalls = 0;
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/remove_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 1200);
                });
            }
            if (opts.type === 'wiki/pages/item_requested') {
                return Promise.resolve({ page: PAGE, can_edit: true, can_admin: true });
            }
            if (opts.type === 'wiki/pages/list_requested') {
                listCalls += 1;
                return Promise.resolve({
                    items: [{
                        wiki_page_id: PAGE_ID,
                        title: TITLE,
                        parent_page_id: null,
                        namespace: 'docs',
                        icon: '📄',
                    }],
                    total: 1,
                    limit: 100,
                    offset: 0,
                });
            }
            if (opts.type === 'wiki/namespaces/list_requested') {
                return Promise.resolve({ items: [{ name: 'docs' }], total: 1 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: [syncSupportResolveOp, ...WikiApp.factories] });
        seedWikiTranslations();
        await loadTokens();
        await setViewport({ width: 900, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('platform-confirm-modal, wiki-sidebar').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('отказ оставляет открытую страницу и показывает причину', async () => {
        const view = await fixture<TestEl>(html`
            <wiki-page-view page-id=${PAGE_ID} style="display:block;width:720px;"></wiki-page-view>
        `);
        await elementUpdated(view);
        seedWikiTranslations();
        await waitUntil(() => {
            const input = shadow(viewRoot()).querySelector('[data-wiki-title]');
            return input instanceof HTMLInputElement && input.value === TITLE;
        }, 'page open', { timeout: 4000 });
        seedWikiTranslations();

        qs(shadow(viewRoot()), '[data-wiki-page-menu]').click();
        await waitUntil(
            () => shadow(viewRoot()).querySelector('platform-menu') instanceof HTMLElement,
            'page menu open',
            { timeout: 4000 },
        );
        const menu = shadow(viewRoot()).querySelector('platform-menu');
        if (!(menu instanceof HTMLElement)) throw new Error('page menu required');
        menu.dispatchEvent(new CustomEvent('menu-select', { detail: { id: 'delete' }, bubbles: true }));
        await confirmDelete();
        const listsBefore = listCalls;

        await waitUntil(
            () => shadow(viewRoot()).textContent?.includes('Deleting…') === true,
            'deleting',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(qs<HTMLInputElement>(shadow(viewRoot()), '[data-wiki-title]').value).to.equal(TITLE);
        await shootTitle(SHOT_PENDING);

        await waitUntil(
            () => shadow(viewRoot()).textContent?.includes(FAILURE) === true,
            'delete failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(listCalls).to.equal(listsBefore);
        expect(document.querySelector('wiki-page-view')).to.exist;
        expect(qs<HTMLInputElement>(shadow(viewRoot()), '[data-wiki-title]').value).to.equal(TITLE);
        expect(qs(shadow(viewRoot()), '.delete-state').textContent).to.include(FAILURE);
        expect(qs(shadow(viewRoot()), '.delete-state').getAttribute('data-state')).to.equal('failed');
        await shootTitle(SHOT_FAILED);
    });

    it('отказ в дереве оставляет страницу на месте', async () => {
        const sidebar = await fixture<TestEl>(html`<wiki-sidebar style="display:block;width:320px;height:560px"></wiki-sidebar>`);
        const treeText = () => {
            const tree = shadow(sidebar).querySelector('platform-tree');
            if (!(tree instanceof HTMLElement) || tree.shadowRoot === null) return '';
            return tree.shadowRoot.textContent ?? '';
        };
        await waitUntil(() => treeText().includes(TITLE), 'tree loaded', { timeout: 4000 });
        seedWikiTranslations();
        const listsBefore = listCalls;
        const tree = shadow(sidebar).querySelector('platform-tree');
        if (!(tree instanceof HTMLElement)) throw new Error('tree required');
        tree.dispatchEvent(new CustomEvent('tree-action', {
            detail: { action: 'delete', id: PAGE_ID },
            bubbles: true,
        }));
        await confirmDelete();

        await waitUntil(
            () => shadow(sidebar).textContent?.includes('Deleting…') === true,
            'tree deleting',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(treeText()).to.include(TITLE);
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
            'tree delete failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(listCalls).to.equal(listsBefore);
        expect(treeText()).to.include(TITLE);
        expect(qs(shadow(sidebar), '.delete-error').textContent).to.include(FAILURE);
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
