/**
 * Пометка комментария wiki решённым: кнопка говорит «Resolving…»,
 * отказ оставляет комментарий открытым и показывает причину на нём.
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
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import '../../../../apps/wiki/ui/components/wiki-page-panel.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_PENDING = '/tmp/wiki-comment-resolve-pending.png';
const SHOT_FAILED = '/tmp/wiki-comment-resolve-failed.png';
const PAGE_ID = 'page-terms';
const COMMENT_ID = 'comment-terms';
const BODY = 'Нужно уточнить срок поставки до пятницы.';
const FAILURE = 'resolve rejected';
const AUTHOR_ID = 'u-anna';

const FACTORIES = [
    wikiBacklinksOp,
    wikiCommentsOp,
    wikiCommentCreateOp,
    wikiCommentResolveOp,
    wikiRevisionsOp,
    wikiRevisionReadOp,
    wikiRevisionRestoreOp,
];

const realRequest = platformWs.request;
let listCalls = 0;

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

function chipText(): string {
    const chip = shadow(panelRoot()).querySelector('platform-user-chip');
    if (!(chip instanceof HTMLElement) || chip.shadowRoot === null) return '';
    return chip.shadowRoot.textContent ?? '';
}

async function shootBody(path: string) {
    const body = qs(shadow(panelRoot()), '.body');
    const box = body.getBoundingClientRect();
    if (box.width < 80 || box.height < 40) throw new Error('comment body has no box');
    await executeServerCommand('review-screenshot', {
        path,
        x: Math.max(0, box.x),
        y: Math.max(0, box.y),
        width: box.width,
        height: box.height + 8,
    });
}

describe('wiki comment resolve failure', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        listCalls = 0;
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/comments/resolve_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 1200);
                });
            }
            if (opts.type === 'wiki/pages/comments_list_requested') {
                listCalls += 1;
                return Promise.resolve({
                    items: [{
                        wiki_comment_id: COMMENT_ID,
                        author_user_id: AUTHOR_ID,
                        body_markdown: BODY,
                        resolved_at: null,
                        created_at: '2026-11-28T10:00:00Z',
                    }],
                });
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
        await ensureTokensLoaded();
        await setViewport({ width: 480, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('объединяет уведомления об изменениях на открытой странице', async () => {
        await fixture<TestEl>(html`<wiki-page-panel page-id=${PAGE_ID} tab="comments"></wiki-page-panel>`);
        await waitUntil(() => shadow(panelRoot()).textContent?.includes(BODY) === true, 'initial comments');
        const before = listCalls;
        const notify = (page: string) => getPlatformBus().dispatch('wiki/comment/created', {
            comment: {wiki_page_id: page, wiki_comment_id: COMMENT_ID},
        });
        notify('other');
        await elementUpdated(panelRoot());
        expect(listCalls).to.equal(before);
        notify(PAGE_ID);
        notify(PAGE_ID);
        await waitUntil(() => listCalls > before, 'refresh visible comments');
        await elementUpdated(panelRoot());
        expect(listCalls).to.equal(before + 1);
    });

    it('отказ оставляет комментарий открытым и показывает причину', async () => {
        const host = await fixture<TestEl>(html`
            <div style="width:360px;padding:16px;background:var(--bg-primary);">
                <wiki-page-panel page-id=${PAGE_ID} tab="comments"></wiki-page-panel>
            </div>
        `);
        await elementUpdated(host);
        seedWikiTranslations();
        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes(BODY) === true && chipText().includes('Анна Соколова'),
            'comment visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        const listsBefore = listCalls;

        qs(shadow(panelRoot()), `[data-wiki-comment-resolve="${COMMENT_ID}"]`).click();
        await waitUntil(() => shadow(panelRoot()).textContent?.includes('Resolving…') === true);
        seedWikiTranslations();
        expect(shadow(panelRoot()).textContent).to.include(BODY);
        expect(shadow(panelRoot()).querySelector('.comment-resolved')).to.equal(null);
        await shootBody(SHOT_PENDING);

        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes(FAILURE) === true,
            'resolve failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(listCalls).to.equal(listsBefore);
        expect(qs(shadow(panelRoot()), '.comment-error').textContent).to.include(FAILURE);
        expect(shadow(panelRoot()).textContent).to.include(BODY);
        expect(shadow(panelRoot()).textContent).to.include('Mark as resolved');
        expect(shadow(panelRoot()).querySelector('.comment-resolved')).to.equal(null);
        await shootBody(SHOT_FAILED);
    });
});
