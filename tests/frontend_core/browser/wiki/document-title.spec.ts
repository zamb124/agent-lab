/**
 * Заголовок страницы wiki того же кегля, веса и трекинга, что page-header.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { WikiApp } from '../../../../apps/wiki/ui/app/wiki-app.js';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/wiki/ui/pages/wiki-page-view.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/wiki-document-title.png';
const PAGE_ID = 'page-terms';
const TITLE = 'Срок поставки';

const PAGE = {
    wiki_page_id: PAGE_ID,
    company_id: 'cmp_1',
    namespace: 'docs',
    title: TITLE,
    content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Нужно уточнить дату.' }] }] },
    icon: '',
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

function seedWiki() {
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

describe('wiki document title', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/content_update_requested') {
                const data = opts.payload;
                if (!data || typeof data !== 'object' || !('title' in data)) throw new Error('missing title');
                return Promise.resolve({ page: { ...PAGE, title: data.title }, can_edit: true, can_admin: true });
            }
            if (opts.type === 'wiki/pages/item_requested') {
                return Promise.resolve({ page: PAGE, can_edit: true, can_admin: true });
            }
            if (opts.type === 'wiki/pages/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: WikiApp.factories });
        seedWiki();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('на 320px длинный заголовок переносится, а действия остаются в один ряд', async () => {
        await setViewport({ width: 320, height: 560 });
        await fixture<TestEl>(html`<wiki-page-view page-id=${PAGE_ID} style="height:560px;"></wiki-page-view>`);
        seedWiki();
        const root = shadow(viewRoot());
        await waitUntil(() => !!root.querySelector('[data-wiki-title]'));
        const title = qs<HTMLTextAreaElement>(root, '[data-wiki-title]');
        title.value = 'Руководство команды\nпроекта';
        title.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(viewRoot());
        expect(title.value).to.equal('Руководство команды проекта');
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(title.scrollHeight).to.be.at.most(title.clientHeight + 1);
        expect(title.clientHeight).to.be.greaterThan(parseFloat(getComputedStyle(title).lineHeight));
        const menu = qs(root, '[data-wiki-page-menu]');
        const comments = qs(root, '[data-wiki-panel-comments]');
        expect(menu.getBoundingClientRect().top).to.equal(comments.getBoundingClientRect().top);
        expect(menu.getBoundingClientRect().right).to.be.at.most(320);
        expect(qs(root, '[data-wiki-full-width]').getClientRects().length).to.equal(0);
        await waitUntil(() => !!root.querySelector('.save-state[data-state="done"]'));
        expect(title.value).to.equal('Руководство команды проекта');
        menu.click();
        await waitUntil(() => !!root.querySelector('platform-menu'));
        const actions = qs<HTMLElement & { items: Array<{ id: string }> }>(root, 'platform-menu');
        expect(actions.items.some(item => item.id === 'toggle_width')).to.equal(true);
    });

    it('заголовок документа совпадает с заголовком острова', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;flex-direction:column;gap:var(--space-4);padding:var(--space-6);width:760px;">
                <platform-island style="display:block;height:140px;">
                    <page-header id="island-title" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <wiki-page-view page-id=${PAGE_ID} style="display:block;height:240px;overflow:hidden;"></wiki-page-view>
            </div>
        `);
        await elementUpdated(stage);
        seedWiki();
        await waitUntil(() => {
            const input = shadow(viewRoot()).querySelector('[data-wiki-title]');
            return input instanceof HTMLTextAreaElement && input.value === TITLE;
        }, 'page open', { timeout: 4000 });
        seedWiki();

        const header = document.querySelector('#island-title');
        if (!(header instanceof HTMLElement) || header.shadowRoot === null) {
            throw new Error('page header required');
        }
        const headerTitle = header.shadowRoot.querySelector('.title');
        const input = qs<HTMLTextAreaElement>(shadow(viewRoot()), '[data-wiki-title]');
        if (!(headerTitle instanceof HTMLElement)) throw new Error('header title required');
        const headerStyle = getComputedStyle(headerTitle);
        const inputStyle = getComputedStyle(input);
        expect(inputStyle.fontSize).to.equal(headerStyle.fontSize);
        expect(inputStyle.fontWeight).to.equal(headerStyle.fontWeight);
        expect(inputStyle.letterSpacing).to.equal(headerStyle.letterSpacing);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: Math.min(box.height, 420),
        });
    });
});
