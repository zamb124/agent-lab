/**
 * Комментарий wiki: пока команда идёт, кнопка говорит «Sending…».
 * Отказ оставляет текст в поле и не добавляет комментарий в список.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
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
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/wiki-comment-pending.png';
const SHOT_FAILED = '/tmp/wiki-comment-failed.png';
const PAGE_ID = 'page-terms';
const DRAFT = 'Нужно уточнить срок поставки.';
const FAILURE = 'comment rejected';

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

async function shootBody(path: string) {
    const body = qs(shadow(panelRoot()), '.body');
    body.scrollIntoView({ block: 'center' });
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

describe('wiki comment create failure', function () {
    this.timeout(20_000);
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/comment_create_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 1200);
                });
            }
            if (opts.type === 'wiki/pages/comments_list_requested') {
                return Promise.resolve({ items: [] });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'unavailable'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedWikiTranslations();
        await loadTokens();
        await setViewport({ width: 480, height: 640 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ оставляет черновик и не добавляет комментарий', async () => {
        const host = await fixture<TestEl>(html`
            <div style="width:360px;padding:16px;background:var(--bg-primary);">
                <wiki-page-panel page-id=${PAGE_ID} tab="comments"></wiki-page-panel>
            </div>
        `);
        await elementUpdated(host);
        seedWikiTranslations();
        await waitUntil(() => shadow(panelRoot()).textContent?.includes('No comments yet') === true);
        seedWikiTranslations();

        const field = qs<HTMLTextAreaElement>(shadow(panelRoot()), '.comment-input');
        field.value = DRAFT;
        field.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(panelRoot());
        seedWikiTranslations();

        qs(shadow(panelRoot()), '[data-wiki-comment-send]').click();
        await waitUntil(() => shadow(panelRoot()).textContent?.includes('Sending…') === true);
        seedWikiTranslations();
        expect(qs<HTMLTextAreaElement>(shadow(panelRoot()), '.comment-input').value).to.equal(DRAFT);
        expect(shadow(panelRoot()).textContent).to.include('No comments yet');
        await shootBody(SHOT_PENDING);

        await waitUntil(
            () => shadow(panelRoot()).textContent?.includes(FAILURE) === true,
            'comment failure visible',
            { timeout: 4000 },
        );
        seedWikiTranslations();
        expect(qs<HTMLTextAreaElement>(shadow(panelRoot()), '.comment-input').value).to.equal(DRAFT);
        expect(qs(shadow(panelRoot()), '.comment-error').textContent).to.include(FAILURE);
        expect(shadow(panelRoot()).textContent).to.include('No comments yet');
        expect(shadow(panelRoot()).textContent).to.include('Send');
        await shootBody(SHOT_FAILED);
    });
});
