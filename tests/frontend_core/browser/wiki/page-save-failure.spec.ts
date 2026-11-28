/**
 * Сохранение страницы wiki: заголовок остаётся набранным,
 * отказ показывает текст транспорта под полем.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { WikiApp } from '../../../../apps/wiki/ui/app/wiki-app.js';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '../../../../apps/wiki/ui/pages/wiki-page-view.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/wiki-page-save-pending.png';
const SHOT_FAILED = '/tmp/wiki-page-save-failed.png';
const PAGE_ID = 'wpg_1';
const CONFIRMED_TITLE = 'Заголовок';
const PENDING_TITLE = 'Срок поставки';
const FAILURE = 'page save rejected';

const PAGE = {
    wiki_page_id: PAGE_ID,
    company_id: 'cmp_1',
    namespace: 'default',
    title: CONFIRMED_TITLE,
    content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'текст' }] }] },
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
    created_at: '2026-10-08T00:00:00Z',
    updated_at: '2026-10-08T00:00:00Z',
    text_markdown: 'текст',
    company_visible: true,
    link_enabled: false,
    link_permission: 'viewer',
    revision_count: 0,
    deleted_at: null,
    published_at: null,
};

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

function viewRoot(): TestEl {
    const view = document.querySelector('wiki-page-view');
    if (!(view instanceof HTMLElement)) throw new Error('wiki page required');
    return view as TestEl;
}

async function shootTitle(path: string) {
    const title = qs(shadow(viewRoot()), '.title-row');
    const status = qs(shadow(viewRoot()), '.save-state');
    title.scrollIntoView({ block: 'center' });
    const top = title.getBoundingClientRect();
    const bottom = status.getBoundingClientRect();
    const x = Math.min(top.x, bottom.x);
    const y = top.y;
    const width = Math.max(top.right, bottom.right) - x;
    const height = bottom.bottom - y;
    if (width < 80 || height < 24) throw new Error('title frame has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, x - 8),
        y: Math.max(0, y - 8),
        width: width + 16,
        height: height + 16,
    });
}

describe('wiki page save failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/content_update_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 800);
                });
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
        seedWikiTranslations();
        await loadTokens();
        await setViewport({ width: 900, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ оставляет новый заголовок и показывает текст транспорта', async () => {
        const view = await fixture<TestEl>(html`
            <wiki-page-view page-id=${PAGE_ID} style="display:block;width:720px;"></wiki-page-view>
        `);
        await elementUpdated(view);
        seedWikiTranslations();
        await waitUntil(() => {
            const input = shadow(viewRoot()).querySelector('[data-wiki-title]');
            return input instanceof HTMLInputElement && input.value === CONFIRMED_TITLE;
        });
        seedWikiTranslations();

        const title = qs<HTMLInputElement>(shadow(viewRoot()), '[data-wiki-title]');
        title.value = PENDING_TITLE;
        title.dispatchEvent(new Event('input', { bubbles: true }));
        await waitUntil(() => shadow(viewRoot()).textContent?.includes('Saving…') === true);
        seedWikiTranslations();
        expect(qs<HTMLInputElement>(shadow(viewRoot()), '[data-wiki-title]').value).to.equal(PENDING_TITLE);
        await shootTitle(SHOT_PENDING);

        await waitUntil(
            () => shadow(viewRoot()).textContent?.includes(FAILURE) === true,
            'save failure visible',
            { timeout: 5000 },
        );
        seedWikiTranslations();
        expect(qs<HTMLInputElement>(shadow(viewRoot()), '[data-wiki-title]').value).to.equal(PENDING_TITLE);
        expect(qs(shadow(viewRoot()), '.save-state').textContent).to.include(FAILURE);
        expect(qs(shadow(viewRoot()), '.save-state').getAttribute('data-state')).to.equal('failed');
        await shootTitle(SHOT_FAILED);
    });
});
