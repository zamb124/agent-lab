/**
 * Восстановление ревизии wiki: выбранная версия и сравнение остаются,
 * пока сервер не подтвердил откат. Отказ показывает текст транспорта.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { TEAM_EVENTS } from '@platform/lib/events/reducers/team.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import {
    wikiBacklinksOp,
    wikiCommentCreateOp,
    wikiCommentResolveOp,
    wikiCommentsOp,
    wikiRevisionReadOp,
    wikiRevisionRestoreOp,
    wikiRevisionsOp,
} from '../../../../apps/wiki/ui/events/resources/page-extras.resource.js';
import { wikiPageMarkdownOp } from '../../../../apps/wiki/ui/events/resources/pages.resource.js';
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '../../../../apps/wiki/ui/components/wiki-page-panel.js';
import '../../../../apps/wiki/ui/pages/wiki-history-page.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/wiki-restore-pending.png';
const SHOT_FAILED = '/tmp/wiki-restore-failed.png';
const SHOT_DIFF_PENDING = '/tmp/wiki-restore-diff-pending.png';
const SHOT_DIFF_FAILED = '/tmp/wiki-restore-diff-failed.png';
const PAGE_ID = 'page-terms';
const REVISION_ID = 'rev-old';
const OLD_TEXT = 'Поставка была назначена на понедельник.';
const CURRENT_TEXT = 'Поставка перенесена на пятницу.';
const FAILURE = 'restore rejected';
const AUTHOR_ID = 'u-anna';

const FACTORIES = [
    wikiBacklinksOp,
    wikiCommentsOp,
    wikiCommentCreateOp,
    wikiCommentResolveOp,
    wikiRevisionsOp,
    wikiRevisionReadOp,
    wikiRevisionRestoreOp,
    wikiPageMarkdownOp,
];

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

function panelRoot(): TestEl {
    const panel = document.querySelector('wiki-page-panel');
    if (!(panel instanceof HTMLElement)) throw new Error('wiki panel required');
    return panel as TestEl;
}

function historyRoot(): TestEl {
    const page = document.querySelector('wiki-history-page');
    if (!(page instanceof HTMLElement)) throw new Error('history page required');
    return page as TestEl;
}

function chipText(root: TestEl): string {
    const chip = shadow(root).querySelector('platform-user-chip');
    if (!(chip instanceof HTMLElement) || chip.shadowRoot === null) return '';
    return chip.shadowRoot.textContent ?? '';
}

async function confirmRestore() {
    await waitUntil(() => {
        const modal = document.querySelector('platform-confirm-modal');
        if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) return false;
        return modal.shadowRoot.textContent?.includes('Restore this version?') === true;
    }, 'confirm open', { timeout: 4000 });
    const modal = document.querySelector('platform-confirm-modal');
    if (!(modal instanceof HTMLElement) || modal.shadowRoot === null) {
        throw new Error('confirm modal required');
    }
    const button = modal.shadowRoot.querySelector('.btn-primary');
    if (!(button instanceof HTMLElement)) throw new Error('confirm button required');
    button.click();
}

async function shoot(root: TestEl, selector: string, path: string) {
    const node = qs(shadow(root), selector);
    const box = node.getBoundingClientRect();
    if (box.width < 80 || box.height < 40) throw new Error(`${selector} has no box`);
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, box.x),
        y: Math.max(0, box.y),
        width: box.width,
        height: box.height,
    });
}

describe('wiki revision restore failure', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        listCalls = 0;
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/revisions/restore_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 1200);
                });
            }
            if (opts.type === 'wiki/pages/revisions_list_requested') {
                listCalls += 1;
                return Promise.resolve({
                    items: [
                        {
                            wiki_revision_id: 'rev-new',
                            title: 'Срок поставки',
                            author_user_id: AUTHOR_ID,
                            created_at: '2026-11-28T10:00:00Z',
                        },
                        {
                            wiki_revision_id: REVISION_ID,
                            title: 'Срок поставки',
                            author_user_id: AUTHOR_ID,
                            created_at: '2026-11-20T09:00:00Z',
                        },
                    ],
                });
            }
            if (opts.type === 'wiki/revisions/item_requested') {
                return Promise.resolve({
                    wiki_revision_id: REVISION_ID,
                    text_markdown: OLD_TEXT,
                });
            }
            if (opts.type === 'wiki/pages/markdown_requested') {
                return Promise.resolve({ markdown: CURRENT_TEXT });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedWikiTranslations();
        getPlatformBus().dispatch(
            TEAM_EVENTS.MEMBERS_LOADED,
            { items: [{ user_id: AUTHOR_ID, name: 'Анна Соколова', email: 'anna@example.com' }] },
            { source: 'system' },
        );
        await loadTokens();
        await setViewport({ width: 1000, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.querySelectorAll('platform-confirm-modal').forEach((node) => node.remove());
        fixtureCleanup();
    });

    it('отказ в панели оставляет выбранную версию и её текст', async () => {
        const host = await fixture<TestEl>(html`
            <div style="width:380px;padding:16px;background:var(--bg-primary);">
                <wiki-page-panel page-id=${PAGE_ID} tab="history"></wiki-page-panel>
            </div>
        `);
        await elementUpdated(host);
        seedWikiTranslations();
        await waitUntil(() => chipText(panelRoot()).includes('Анна Соколова'), 'revision author', { timeout: 4000 });
        qs(shadow(panelRoot()), `[data-wiki-revision="${REVISION_ID}"]`).click();
        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes(OLD_TEXT) === true,
            'revision preview',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        const listsBefore = listCalls;

        qs(shadow(panelRoot()), '[data-wiki-revision-restore]').click();
        await confirmRestore();
        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes('Restoring…') === true,
            'restoring',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(shadow(panelRoot()).textContent).to.include(OLD_TEXT);
        await shoot(panelRoot(), '.body', SHOT_PENDING);

        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes(FAILURE) === true,
            'restore failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(listCalls).to.equal(listsBefore);
        expect(qs(shadow(panelRoot()), `[data-wiki-revision="${REVISION_ID}"]`).classList.contains('is-selected')).to.equal(true);
        expect(shadow(panelRoot()).textContent).to.include(OLD_TEXT);
        expect(qs(shadow(panelRoot()), '.restore-error').textContent).to.include(FAILURE);
        expect(shadow(panelRoot()).textContent).to.include('Restore');
        await shoot(panelRoot(), '.body', SHOT_FAILED);
    });

    it('отказ на странице сравнения не уводит со сравнения', async () => {
        const page = await fixture<TestEl>(html`
            <wiki-history-page page-id=${PAGE_ID} style="display:block;width:920px;height:340px;"></wiki-history-page>
        `);
        await elementUpdated(page);
        seedWikiTranslations();
        await waitUntil(
            () => shadow(historyRoot()).textContent?.includes('Срок поставки') === true,
            'history list',
            { timeout: 4000 },
        );
        qs(shadow(historyRoot()), `[data-wiki-revision="${REVISION_ID}"]`).click();
        await waitUntil(
            () => shadow(historyRoot()).textContent?.includes(OLD_TEXT) === true
                && shadow(historyRoot()).textContent?.includes(CURRENT_TEXT) === true,
            'diff visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        const listsBefore = listCalls;

        qs(shadow(historyRoot()), '[data-wiki-restore]').click();
        await confirmRestore();
        await waitUntil(
            () => shadow(historyRoot()).textContent?.includes('Restoring…') === true,
            'diff restoring',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(shadow(historyRoot()).textContent).to.include(OLD_TEXT);
        expect(shadow(historyRoot()).textContent).to.include(CURRENT_TEXT);
        await shoot(historyRoot(), '.layout', SHOT_DIFF_PENDING);

        await waitUntil(
            () => shadow(historyRoot()).textContent?.includes(FAILURE) === true,
            'diff restore failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(listCalls).to.equal(listsBefore);
        expect(document.querySelector('wiki-history-page')).to.exist;
        expect(qs(shadow(historyRoot()), `[data-wiki-revision="${REVISION_ID}"]`).classList.contains('is-selected')).to.equal(true);
        expect(shadow(historyRoot()).textContent).to.include(OLD_TEXT);
        expect(shadow(historyRoot()).textContent).to.include(CURRENT_TEXT);
        expect(qs(shadow(historyRoot()), '.restore-error').textContent).to.include(FAILURE);
        await shoot(historyRoot(), '.layout', SHOT_DIFF_FAILED);
    });
});
