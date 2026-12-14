import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories, CoreEvents, getPlatformBus, registerFactory } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import {
    publicSearchRunOp as search, publicSearchSerpClickOp, publicSearchSerpMoreOp as more,
    publicSearchSourceDescribeOp,
} from '../../../../apps/frontend/ui/events/resources/public-search.resource.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import landing from '../../../../core/i18n/translations/ru/landing.json' with { type: 'json' };
import '../../../../apps/frontend/ui/pages/search-page.js';

function source(rank: number) {
    return {
        rank, title: 'Vim — ' + rank, url: 'https://example.org/' + rank, display_url: 'example.org',
        snippet: 'Перемещение курсора\n\nпо строкам текста.', provider: 'index', provider_rank: rank,
        score: 1, published_at: null, source_type: 'web', site_name: 'Vim', favicon_url: '', preview_image_url: '',
    };
}

const request = { run_id: 'run1', query: 'hjkl', mode: 'quick' };
const stream = {
    ...request, phase: 'results', activity: '', task_id: '', context_id: 'ctx', task_primed: true,
    results: Array.from({ length: 12 }, (_, index) => source(index + 1)),
    providers: {}, suggestions: [], followups: [], result_insights: [], answer: 'Vim [1]', markdown_sources: '',
    completed: false, serp_cache_key: 'cache', rank_stage: 'refined', total_count: 13, has_more: true,
    results_offset: 12, page_limit: 12, research_brief: '', research_sub_questions: [], research_outline: [],
    research_steps: [], research_sources: [], report: '',
};
const append = {
    run_id: request.run_id, serp_cache_key: stream.serp_cache_key, offset: 12,
    results: [source(13)], total_count: 13, has_more: false,
};

function dispatch(type: string, payload: Record<string, unknown>) {
    getPlatformBus().dispatch(type, payload, { source: 'system' });
}

describe('Публичный поиск', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('landing');
        const factories = [search, more, publicSearchSerpClickOp, publicSearchSourceDescribeOp, publicSiteBundleOp, cookieConsentSlice];
        for (const factory of factories) registerFactory(factory);
        // Порядок поступления событий задаёт тест, без сетевых эффектов.
        bootstrapTestBus({ slices: collectFactories(factories).slices });
        await ensureTokensLoaded();
        dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { landing } });
        dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'landing' });
        dispatch(search.events.REQUESTED, request);
        dispatch('frontend/public_search_run/stream_event', { stream });
    });

    afterEach(() => fixtureCleanup());

    it('сохраняет координаты карточек при включении и снятии индикатора догрузки', async () => {
        const page = await fixture(html`<public-search-page></public-search-page>`);
        const card = page.shadowRoot?.querySelector('[data-rank="10"]');
        if (!(card instanceof HTMLElement)) throw new Error('missing result');
        card.scrollIntoView({ block: 'center' });
        await nextFrame();
        const top = card.getBoundingClientRect().top;
        dispatch(more.events.REQUESTED, { offset: 12 });
        await nextFrame();
        expect(card.getBoundingClientRect().top).to.equal(top);
        dispatch('frontend/public_search_run/serp_append', append);
        dispatch(more.events.SUCCEEDED, { result: append });
        await nextFrame();
        expect(card.getBoundingClientRect().top).to.equal(top);
        expect(page.shadowRoot?.querySelectorAll('.source-card')).to.have.length(13);
    });

    it('сохраняет следующую страницу при поступлении новых токенов и завершении ответа', async () => {
        dispatch('frontend/public_search_run/serp_append', append);
        dispatch('frontend/public_search_run/stream_event', { stream: { ...stream, answer: 'Vim [1] [2]' } });
        const slice = () => search.selectors.slice(getPlatformBus().getState()).stream;
        expect(slice()).to.deep.include({ results_offset: 13, has_more: false, answer: 'Vim [1] [2]' });
        dispatch(search.events.SUCCEEDED, { result: { ...stream, completed: true } });
        expect(slice()).to.deep.include({ results_offset: 13, has_more: false, completed: true });
    });

    it('отбрасывает устаревшие и повторные страницы', () => {
        for (const invalid of [{ run_id: 'previous' }, { serp_cache_key: 'old' }, { offset: 0 }]) {
            dispatch('frontend/public_search_run/serp_append', { ...append, ...invalid });
        }
        expect(search.selectors.slice(getPlatformBus().getState()).stream).to.deep.include({ results_offset: 12 });
        dispatch('frontend/public_search_run/serp_append', append);
        dispatch('frontend/public_search_run/serp_append', append);
        expect(search.selectors.slice(getPlatformBus().getState()).stream).to.deep.include({ results_offset: 13 });
    });

    it('при прокрутке запрашивает страницу один раз и после ошибки ждёт явного повтора', async () => {
        const bus = getPlatformBus();
        const page = await fixture(html`<public-search-page></public-search-page>`);
        const sentinel = page.shadowRoot?.querySelector('.source-scroll-sentinel');
        if (!(sentinel instanceof HTMLElement)) throw new Error('missing pagination');
        const state = () => more.selectors.slice(bus.getState());
        sentinel.scrollIntoView({ block: 'center' });
        await waitUntil(() => state().busy);
        const requestId = state().lastRequestId;
        if (!requestId) throw new Error('missing request id');
        expect(state().lastRequest?.payload).to.deep.equal({
            run_id: request.run_id, serp_cache_key: stream.serp_cache_key, offset: 12, limit: 12, mode: 'quick',
        });
        dispatch('frontend/public_search_run/stream_event', { stream: { ...stream, answer: 'Обновление' } });
        await nextFrame();
        expect(state().lastRequestId).to.equal(requestId);
        bus.dispatch(more.events.FAILED, { message: 'offline' }, { source: 'http', causation_id: requestId });
        await nextFrame();
        await nextFrame();
        expect(state().busy).to.equal(false);
        expect(sentinel.querySelector('span')?.textContent?.trim()).to.be.a('string').and.not.empty;
        const retry = sentinel.querySelector('button');
        if (!retry) throw new Error('missing retry');
        retry.click();
        await waitUntil(() => state().busy);
        expect(state().lastRequestId).not.to.equal(requestId);
    });

    it('оставляет подсветку совпадений и геометрию при сбое загрузки изображения', async () => {
        const results = [{ ...source(1), snippet: 'Сочетание **hjkl**\n\nв Vim', preview_image_url: 'data:image/png;base64,AA==' }];
        dispatch('frontend/public_search_run/stream_event', { stream: { ...stream, results, has_more: false } });
        const page = await fixture(html`<public-search-page></public-search-page>`);
        const root = page.shadowRoot;
        expect(root?.querySelector('.source-snippet mark')?.textContent).to.equal('hjkl');
        expect(root?.querySelector('.source-snippet p')).to.equal(null);
        const thumb = root?.querySelector('.source-thumb');
        if (!(thumb instanceof HTMLImageElement)) throw new Error('missing preview');
        await waitUntil(() => thumb.hidden);
        expect(thumb.parentElement?.clientHeight).to.be.at.least(64);
    });

    it('на телефоне не обрезает режимы и раскрывает длинный обзор', async () => {
        await setViewport({ width: 320, height: 844 });
        const answer = 'Перемещение по строкам текста в Vim. '.repeat(30);
        dispatch('frontend/public_search_run/stream_event', { stream: { ...stream, answer } });
        const page = await fixture(html`<public-search-page></public-search-page>`);
        const root = page.shadowRoot;
        if (!root) throw new Error('missing search page');
        await waitUntil(() => root.querySelector('.answer-toggle') !== null);
        for (const element of root.querySelectorAll('.search-shell, .mode-chip, .results-wrap')) {
            expect(element.scrollWidth).to.be.at.most(element.clientWidth + 1);
        }
        const toggle = root.querySelector('.answer-toggle');
        const overview = root.querySelector('.answer-collapse');
        if (!(toggle instanceof HTMLButtonElement) || !overview) throw new Error('missing overview controls');
        expect(overview.scrollHeight).to.be.greaterThan(overview.clientHeight);
        toggle.click();
        await nextFrame();
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        expect(overview.scrollHeight).to.equal(overview.clientHeight);
        toggle.click();
        await nextFrame();
        expect(toggle.getAttribute('aria-expanded')).to.equal('false');
    });
});
