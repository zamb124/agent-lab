/**
 * Ширина страницы wiki: пока команда идёт, переключатель показывает намерение.
 * Отказ возвращает подтверждённое положение и пишет текст транспорта.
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
const SHOT_PENDING = '/tmp/wiki-full-width-pending.png';
const SHOT_FAILED = '/tmp/wiki-full-width-failed.png';
const PAGE_ID = 'wpg_1';
const FAILURE = 'full width rejected';

const PAGE = {
    wiki_page_id: PAGE_ID,
    company_id: 'cmp_1',
    namespace: 'default',
    title: 'Заголовок',
    content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'текст' }] }] },
    icon: '',
    cover_url: '',
    is_published: false,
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

function widthSwitch(): TestEl {
    return qs<TestEl>(shadow(viewRoot()), '[data-wiki-full-width]');
}

async function shootBar(path: string) {
    const bar = qs(shadow(viewRoot()), '.topbar');
    bar.scrollIntoView({ block: 'center' });
    const box = bar.getBoundingClientRect();
    if (box.width < 80 || box.height < 24) throw new Error('topbar has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, box.x),
        y: Math.max(0, box.y),
        width: box.width,
        height: box.height,
    });
}

describe('wiki page full width failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/properties_update_requested') {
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
        await setViewport({ width: 980, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ ширины возвращает переключатель и показывает текст транспорта', async () => {
        const view = await fixture<TestEl>(html`
            <wiki-page-view page-id=${PAGE_ID} style="display:block;width:920px;"></wiki-page-view>
        `);
        await elementUpdated(view);
        seedWikiTranslations();
        await waitUntil(() => {
            const input = shadow(viewRoot()).querySelector('[data-wiki-title]');
            return input instanceof HTMLInputElement && input.value === 'Заголовок';
        }, 'page title', { timeout: 8000 });
        seedWikiTranslations();
        expect(widthSwitch().hasAttribute('checked')).to.equal(false);

        widthSwitch().dispatchEvent(new CustomEvent('change', { detail: { value: true }, bubbles: true }));
        await waitUntil(() => shadow(viewRoot()).textContent?.includes('Saving…') === true && widthSwitch().hasAttribute('checked'));
        seedWikiTranslations();
        await shootBar(SHOT_PENDING);

        await waitUntil(
            () => shadow(viewRoot()).textContent?.includes(FAILURE) === true,
            'properties failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(widthSwitch().hasAttribute('checked')).to.equal(false);
        expect(qs(shadow(viewRoot()), '.properties-error').textContent).to.include(FAILURE);
        await shootBar(SHOT_FAILED);
    });
});
