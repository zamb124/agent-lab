import { initialPlatformTheme } from '@platform/lib/utils/platform-theme-dom.js';
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { extendSearchTrail, fitSearchTrail, parentSearchRoutes, parseSearchRoute, publicSearchUrl, type SearchTurn } from '../../../../apps/frontend/ui/_helpers/public-search-route.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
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

const request = { parents: [], language: 'ru', cacheKey: 'ru?q=hjkl&mode=quick', history: [], run_id: 'run1', query: 'hjkl', mode: 'quick' };
const stream = {
    ...request, phase: 'results', activity: '', task_id: '', context_id: 'ctx', task_primed: true,
    results: Array.from({ length: 12 }, (_, index) => source(index + 1)),
    providers: {}, suggestions: [], followups: [], result_insights: [], answer: 'Vim [1]', markdown_sources: '', effective_query: 'hjkl',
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
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    beforeEach(async () => {
        localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, 'ru');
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

    afterEach(() => {
        fixtureCleanup();
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
    });

    it('показывает остаток гостю, включая ноль, и убирает его при входе или возврате к истории', async () => {
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const quota = () => root.querySelector('.question [role="status"]')?.textContent;
        expect(quota()).to.be.undefined;
        const guest = { ...stream, query: 'Как открыть кофейню?', remaining_units: 0, research_units: 5 };
        dispatch('frontend/public_search_run/stream_event', { stream: guest });
        await nextFrame();
        expect(quota()).to.include('Гостевой лимит исчерпан');
        dispatch('frontend/public_search_run/stream_event', { stream: { ...guest, remaining_units: 15 } });
        await nextFrame();
        expect(quota()).to.include('Осталось 15').and.include('исследование — 5');
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            for (const width of [320, 1280]) {
                await setViewport({ width, height: 800 });
                await document.fonts.ready;
                await nextFrame();
                const question = root.querySelector('.question');
                if (!(question instanceof HTMLElement)) throw new Error('missing search question');
                expect(question.scrollWidth).to.be.at.most(question.clientWidth + 1);
                const title = question.querySelector('h1')?.getBoundingClientRect();
                const caption = question.querySelector('[role="status"]')?.getBoundingClientRect();
                if (!title || !caption) throw new Error('missing search allowance');
                expect(caption.top).to.be.at.least(title.bottom);
                expect(caption.left).to.be.closeTo(title.left, 1);
                const box = question.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/public-search-guest-${width}.png`,
                    x: 0, y: Math.max(0, box.top - 10), width, height: box.height + 70,
                });
            }
        } finally {
            await setViewport(viewport);
        }
        dispatch(search.events.SUCCEEDED, { result: { ...guest, completed: true } });
        dispatch(search.events.REQUESTED, request);
        dispatch('frontend/public_search_run/stream_event', { stream });
        await nextFrame();
        expect(quota()).to.be.undefined;
        dispatch('frontend/public_search_run/restore', { key: request.cacheKey });
        await nextFrame();
        expect(quota()).to.be.undefined;
    });

    it('измеряет обновления DOM во время поиска без накопления записей или текста', async () => {
        const name = 'linnex.a2a.search.render';
        performance.clearMeasures(name);
        await fixture(html`<public-search-page></public-search-page>`);
        for (const answer of ['ответ', 'ответ готов']) {
            dispatch('frontend/public_search_run/stream_event', { stream: { ...stream, answer } });
            await nextFrame();
            const measurements = performance.getEntriesByName(name, 'measure');
            expect(measurements).to.have.length(1);
            expect(measurements[0]!.duration).to.be.at.least(0);
            expect(JSON.stringify(measurements)).not.to.contain(answer);
        }
    });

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

    it('обновляет текст выдачи при догрузке переводов без смены языка', async () => {
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const label = () => qs(root, '.sources-panel').getAttribute('aria-label');
        expect(label()).to.equal(landing.search_page.sources_label);
        const updated = { ...landing, search_page: { ...landing.search_page, sources_label: 'Источники ответа' } };
        dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { landing: updated } });
        await nextFrame();
        expect(label()).to.equal(updated.search_page.sources_label);
    });

    it('переключает тему из шапки, сохраняет выбор и оставляет черновик', async () => {
        const original = initialPlatformTheme().mode;
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const header = shadow(qs(root, 'landing-header'));
        const toggle = qs<HTMLButtonElement>(header, '.theme-toggle');
        const box = qs<HTMLInputElement>(root, '[data-role="public-search-input"]');
        box.value = 'Что посмотреть ещё?';
        box.dispatchEvent(new Event('input'));
        const start = getPlatformBus().getState().theme.mode;
        const target = start === 'dark' ? 'light' : 'dark';
        try {
            toggle.click();
            await waitUntil(() => document.documentElement.dataset.theme === target);
            expect(initialPlatformTheme().mode).to.equal(target);
            expect(box.value).to.equal('Что посмотреть ещё?');
            expect(qs(header, '.theme-toggle platform-icon').getAttribute('name')).to.equal(target === 'dark' ? 'sun' : 'moon');
            toggle.click();
            await waitUntil(() => document.documentElement.dataset.theme === start);
            expect(initialPlatformTheme().mode).to.equal(start);
        } finally {
            dispatch(CoreEvents.THEME_SET_REQUESTED, { mode: original });
        }
    });

    it('оставляет место для уведомления о cookie под поиском на низком экране', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        dispatch('frontend/public_search_run/reset', {});
        try {
            await setViewport({ width: 740, height: 360 });
            const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
            await document.fonts.ready;
            const header = qs<HTMLElement>(root, 'landing-header');
            // На страницах с cosmic-scope фон самой страницы прозрачен.
            header.style.setProperty('--marketing-page-bg', 'transparent');
            expect(getComputedStyle(header).backgroundColor).not.to.equal('rgba(0, 0, 0, 0)');
            const top = header.getBoundingClientRect().top;
            const form = qs(root, '.search-shell');
            expect(form.getBoundingClientRect().bottom - top).to.be.at.most(220);
            const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 44;
            for (const selector of ['.send-button', '.icon-tool']) {
                const command = qs(form, selector);
                expect(command.offsetWidth).to.equal(size);
                expect(command.offsetHeight).to.equal(size);
            }
            expect(form.scrollWidth).to.be.at.most(form.clientWidth + 1);
        } finally {
            await setViewport(viewport);
        }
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

    it('уточняет в выбранном режиме, восстанавливает ответ без нового запуска и очищает контекст', async () => {
        dispatch(search.events.SUCCEEDED, { result: { ...stream, completed: true } });
        const bus = getPlatformBus();
        const starts: unknown[] = [];
        const urls: string[] = [];
        bus.subscribeAny((event) => {
            if (event.type === search.events.REQUESTED) starts.push(event.payload);
            if (event.type === CoreEvents.ROUTER_NAVIGATE_REQUESTED && isPlainRecord(event.payload)) {
                urls.push(String(event.payload.search));
            }
        });
        const visit = async (search: string) => {
            dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'search', search, pathname: '/search' });
            await nextFrame();
            await nextFrame();
        };
        await visit('?q=hjkl&mode=quick');
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const box = qs<HTMLInputElement>(root, '[data-role="public-search-input"]');
        expect(box.value).to.equal('');
        expect(qs(root, 'h1').textContent).to.equal('hjkl');
        qs<HTMLButtonElement>(root, '.mode-chip:nth-child(2)').click();
        box.value = 'А в Vim?';
        box.dispatchEvent(new Event('input'));
        await nextFrame();
        qs<HTMLFormElement>(root, 'form').requestSubmit();
        const url = urls.pop();
        if (!url) throw new Error('missing follow-up url');
        expect(new URLSearchParams(url).getAll('prev')).to.deep.equal(['quick:hjkl']);
        expect(decodeURIComponent(url)).not.to.contain('[1]');
        await visit(url);
        expect(starts).to.have.length(1);
        expect(starts[0]).to.deep.include({
            query: 'А в Vim?', mode: 'deep', language: 'ru', history: [{ question: 'hjkl', answer: 'Vim [1]' }],
        });
        const current = search.selectors.slice(bus.getState()).stream;
        dispatch(search.events.SUCCEEDED, { result: {
            ...stream, ...current, answer: 'Движение курсора', effective_query: 'hjkl в Vim', completed: true, phase: 'completed',
        } });
        await nextFrame();
        expect(qs(root, '.resolved-query').textContent).to.contain('hjkl в Vim');
        const history = qs<HTMLDetailsElement>(root, '.conversation');
        qs<HTMLElement>(history, 'summary').click();
        expect(history.open).to.equal(true);
        expect(qs(history, '.turn-question').textContent).to.equal('hjkl');
        qs<HTMLButtonElement>(history, 'button').click();
        expect(urls.pop()).to.equal('?q=hjkl&mode=quick');
        await visit('?q=hjkl&mode=quick');
        expect(qs(root, '.answer-text').textContent).to.contain('Vim');
        expect(starts).to.have.length(1);
        box.value = 'Черновик';
        box.dispatchEvent(new Event('input'));
        await nextFrame();
        qs<HTMLButtonElement>(root, '.question-title button').click();
        await nextFrame();
        expect(box.value).to.equal('hjkl');
        expect(root.activeElement).to.equal(box);
        box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await nextFrame();
        expect(box.value).to.equal('Черновик');
        qs<HTMLButtonElement>(root, '.start-over').click();
        await visit('');
        expect(search.selectors.slice(bus.getState()).recent).to.deep.equal([]);
        expect(root.querySelector('.results-wrap')).to.equal(null);
        expect(box.value).to.equal('');
    });

    it('отделяет уточнения от самостоятельных запросов и привязывает цитаты к выдаче', async () => {
        const suggestion = (text: string) => ({ text, kind: 'follow_up', score: 1 });
        dispatch(search.events.SUCCEEDED, { result: {
            ...stream, completed: true, answer: 'Vim [1] [14]',
            followups: ['hjkl', 'А в редакторе?', 'а в редакторе?'].map(suggestion),
            suggestions: ['А в редакторе?', 'vim commands'].map(suggestion),
        } });
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const urls: unknown[] = [];
        getPlatformBus().subscribeAny((event) => {
            if (event.type === CoreEvents.ROUTER_NAVIGATE_REQUESTED) urls.push(event.payload);
        });
        expect(root.querySelectorAll('.suggest-chip')).to.have.length(2);
        qs<HTMLButtonElement>(root, '.suggest-chip').click();
        expect(urls.pop()).to.deep.include({ search: publicSearchUrl({ query: 'А в редакторе?', mode: 'quick' }, [{ query: 'hjkl', mode: 'quick' }]) });
        qs<HTMLButtonElement>(root, '.related .suggest-chip').click();
        expect(urls.pop()).to.deep.include({ search: '?q=vim+commands&mode=quick' });
        expect(root.querySelectorAll('.answer-citation')).to.have.length(1);
        const citation = qs<HTMLAnchorElement>(root, '.answer-citation');
        expect(citation.href).to.equal(source(1).url);
        citation.focus();
        await nextFrame();
        expect(qs(root, '.is-cited').getAttribute('data-url')).to.equal(source(1).url);
    });

    it('на телефоне показывает уточнения перед выдачей и переводит фокус на источники', async () => {
        await setViewport({ width: 320, height: 844 });
        dispatch(search.events.SUCCEEDED, { result: {
            ...stream, completed: true, phase: 'completed',
            followups: [{ text: 'Какие команды доступны?', kind: 'follow_up', score: 1 }],
        } });
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const sources = qs(root, '.sources-panel');
        const actions = qs(root, '.answer-actions');
        expect(actions.scrollWidth).to.be.at.most(actions.clientWidth + 1);
        expect(qs(root, '.suggest-chip').getBoundingClientRect().bottom).to.be.at.most(sources.getBoundingClientRect().top);
        qs<HTMLButtonElement>(actions, 'button:nth-child(2)').click();
        expect(root.activeElement).to.equal(sources);
    });

    it('проверяет исходный запуск без повторной отправки вопроса и не теряет источники', async () => {
        const bus = getPlatformBus();
        const state = () => search.selectors.slice(bus.getState());
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const requestId = state().lastRequestId;
        if (!requestId) throw new Error('missing request id');
        bus.dispatch(search.events.FAILED, {
            message: 'search_check_result', body: { run_id: request.run_id, error_kind: 'search_check_result', detail: '' },
        }, { source: 'http', causation_id: requestId });
        const viewport = { width: window.innerWidth, height: window.innerHeight };
        try {
            for (const width of [320, 1280]) {
                await setViewport({ width, height: 844 });
                await nextFrame();
                const panel = qs<HTMLElement>(root, '.answer-panel[role="status"]');
                panel.scrollIntoView({ block: 'center', behavior: 'instant' });
                await document.fonts.ready;
                await nextFrame();
                expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
                const action = qs<HTMLButtonElement>(panel, '.answer-error-action');
                const rect = action.getBoundingClientRect();
                const label = document.createRange();
                label.selectNodeContents(action);
                expect(label.getClientRects().length).to.equal(1);
                expect(root.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)).to.equal(action);
                const box = panel.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/public-search-check-${width}.png`,
                    x: 0, y: Math.max(0, box.top - 10), width, height: box.height + 35,
                });
            }
        } finally {
            await setViewport(viewport);
        }
        const button = qs<HTMLButtonElement>(root, '.answer-error-action');
        expect(button.textContent?.trim()).to.equal('Проверить результат');
        button.click();
        button.click();
        await nextFrame();
        expect(state().lastRequest?.payload).to.deep.equal({ run_id: request.run_id, check: true });
        expect(state().stream.results).to.deep.equal(stream.results);
        expect(state().active_run_id).to.equal(request.run_id);
    });

    it('повторяет вопрос после ошибки и игнорирует кадры прекратившегося запуска', async () => {
        const bus = getPlatformBus();
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const state = () => search.selectors.slice(bus.getState());
        const requestId = state().lastRequestId;
        if (!requestId) throw new Error('missing request id');
        bus.dispatch(search.events.FAILED, {
            message: 'search_timeout',
            body: { run_id: request.run_id, error_kind: 'search_timeout', detail: 'deadline exceeded' },
        }, { source: 'http', causation_id: requestId });
        await nextFrame();
        qs<HTMLButtonElement>(root, '.answer-error-action').click();
        await nextFrame();
        expect(state().lastRequest?.payload).to.deep.include({ query: 'hjkl', mode: 'quick', history: [] });
        expect(state().active_run_id).not.to.equal(request.run_id);
        dispatch('frontend/public_search_run/stream_event', { stream });
        expect(state().stream.answer).to.equal('');
        expect(root.querySelector('.answer-error-action')).to.equal(null);
    });

    it('показывает пересказ у нужного источника и отбрасывает запоздалый ответ после сброса', async () => {
        const bus = getPlatformBus();
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        qs<HTMLButtonElement>(root, '.source-ai-button').click();
        const state = () => publicSearchSourceDescribeOp.selectors.slice(bus.getState());
        const requestId = state().lastRequestId;
        if (!requestId) throw new Error('missing summary request');
        const result = { ...state().descriptions[source(1).url], answer: 'Команды навигации' };
        bus.dispatch('frontend/public_search_source_describe/stream_event', { source_stream: result },
            { source: 'http', causation_id: requestId });
        await nextFrame();
        expect(qs(root, '[data-rank="1"] .source-ai-markdown').textContent).to.contain(result.answer);
        expect(root.querySelectorAll('.source-ai-panel')).to.have.length(1);
        dispatch('frontend/public_search_source_describe/reset', {});
        bus.dispatch(publicSearchSourceDescribeOp.events.SUCCEEDED, { result: { ...result, completed: true } },
            { source: 'http', causation_id: requestId });
        await nextFrame();
        expect(state().descriptions).to.deep.equal({});
        expect(root.querySelector('.source-ai-panel')).to.equal(null);
    });

    it('сохраняет ответ родителя и правильные переходы после семи уточнений', async () => {
        const bus = getPlatformBus();
        const state = () => search.selectors.slice(bus.getState());
        const visit = async (url: string) => {
            dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'search', search: url, pathname: '/search' });
            await nextFrame();
            await nextFrame();
        };
        const urls = ['?q=hjkl&mode=quick'];
        const starts: unknown[] = [];
        bus.subscribeAny((event) => {
            if (event.type === search.events.REQUESTED) starts.push(event.payload);
            if (event.type === CoreEvents.ROUTER_NAVIGATE_REQUESTED && isPlainRecord(event.payload)) {
                urls.push(String(event.payload.search));
            }
        });
        dispatch(search.events.SUCCEEDED, { result: { ...stream, completed: true, answer: 'Ответ 0' } });
        await visit(urls.join(''));
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const box = qs<HTMLInputElement>(root, '[data-role="public-search-input"]');
        for (let n = 1; n <= 7; n++) {
            box.value = 'Вопрос ' + n;
            box.dispatchEvent(new Event('input'));
            await nextFrame();
            qs<HTMLFormElement>(root, 'form').requestSubmit();
            const url = urls.at(-1);
            if (!url) throw new Error('missing turn url');
            await visit(url);
            const { trail } = parseSearchRoute(url);
            expect(trail.length).to.be.at.most(4);
            expect(trail[0]?.query).to.equal('hjkl');
            expect(state().lastRequest?.payload).to.deep.include({
                history: trail.map(({ query }, index) => ({
                    question: query, answer: index === trail.length - 1 ? 'Ответ ' + (n - 1) : '',
                })),
            });
            dispatch(search.events.SUCCEEDED, { result: {
                ...state().stream, completed: true, phase: 'completed', answer: 'Ответ ' + n,
            } });
            await nextFrame();
        }
        const history = qs<HTMLDetailsElement>(root, '.conversation');
        expect(history.open).to.equal(false);
        qs<HTMLElement>(history, 'summary').click();
        expect(history.querySelectorAll('li')).to.have.length(4);
        const previous = qs<HTMLButtonElement>(history, 'li:last-child button');
        previous.click();
        const back = urls.at(-1);
        if (!back) throw new Error('missing previous turn');
        expect(back).to.equal(urls[6]);
        await visit(back);
        expect(qs(root, '.answer-text').textContent).to.contain('Ответ 6');
        expect(starts).to.have.length(7);
        expect(state().recent).to.have.length(8);
    });

    it('фильтрует упомянутые источники по позиции, сохраняя номера и игнорируя код', async () => {
        dispatch(search.events.SUCCEEDED, { result: {
            ...stream, answer: 'Vim [3][1] [3]. \`[5]\` [99]', completed: true, phase: 'completed',
            has_more: false, results: stream.results.map((result) => ({ ...result, rank: 41 })),
        } });
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        const filter = qs<HTMLButtonElement>(root, '.citation-filter');
        filter.click();
        await nextFrame();
        expect([...root.querySelectorAll('.source-card')].map((el) => el.getAttribute('data-rank'))).to.deep.equal(['1', '3']);
        const citation = qs<HTMLAnchorElement>(root, '.answer-citation');
        citation.focus();
        await nextFrame();
        expect(qs(root, '.citation-ending').textContent).to.equal('3.');
        expect(citation.getAttribute('aria-label')).to.contain('Vim — 3');
        expect(getComputedStyle(citation).color).not.to.equal(getComputedStyle(citation).backgroundColor);
        expect(qs(root, '.citation-preview').textContent).to.contain('Vim — 3');
        expect(qs(root, '.is-cited').getAttribute('data-rank')).to.equal('3');
        filter.focus();
        filter.click();
        await nextFrame();
        expect(root.querySelector('.citation-preview')).to.equal(null);
        expect(root.querySelectorAll('.source-card')).to.have.length(12);
    });

    it('исследование связывает цитату с явным индексом источника', async () => {
        dispatch(search.events.SUCCEEDED, { result: {
            ...stream, mode: 'research', report: 'Наблюдение [7]', completed: true, phase: 'completed',
            results: [], has_more: false, research_sources: [2, 7].map((index) => ({ ...source(index), index })),
        } });
        const root = shadow(await fixture(html`<public-search-page></public-search-page>`));
        qs<HTMLButtonElement>(root, '.citation-filter').click();
        await nextFrame();
        expect(root.querySelectorAll('.source-card')).to.have.length(1);
        const citation = qs<HTMLAnchorElement>(root, '.answer-citation');
        citation.focus();
        await nextFrame();
        expect(qs(root, '.citation-preview').textContent).to.contain('Vim — 7');
        expect(qs(root, '.is-cited').getAttribute('data-rank')).to.equal('7');
    });

    it('при длинной правке удерживает URL в бюджете и сохраняет адрес ближайшего ответа', () => {
        const a: SearchTurn = { mode: 'quick', query: 'а'.repeat(500) };
        const b: SearchTurn = { mode: 'deep', query: 'б'.repeat(500) };
        const current: SearchTurn = { mode: 'quick', query: 'А ещё?' };
        const edit: SearchTurn = { mode: 'deep', query: 'в'.repeat(500) };
        const previous = publicSearchUrl(current, [a, b]);
        const parents = [publicSearchUrl(a), publicSearchUrl(b, [a])];
        const trail = fitSearchTrail([a, b], edit);
        expect(publicSearchUrl(edit, trail).length).to.be.at.most(7000);
        expect(trail).to.deep.equal([b]);
        expect(parentSearchRoutes(edit, trail, previous, parents)).to.deep.equal([publicSearchUrl(b, [a])]);
    });

    it('сохраняет точные адреса родителей при правке после сокращения цепочки', () => {
        const turns: SearchTurn[] = ['тема', '1', '2', '3', '4', '5'].map(query => ({ query, mode: 'quick' }));
        const current = turns.at(-1);
        if (!current) throw new Error('missing last question');
        const trail = turns.filter(({ query }) => query !== '1' && query !== '5');
        const parents = turns.slice(0, -1).map((turn, i) => publicSearchUrl(turn, turns.slice(0, i)));
        parents.splice(1, 1);
        const edit: SearchTurn = { query: 'другая формулировка', mode: 'deep' };
        expect(parentSearchRoutes(edit, trail, publicSearchUrl(current, trail), parents)).to.deep.equal(parents);
    });

    it('сохраняет тему и последние вопросы при ограничении длины цепочки', () => {
        let trail: SearchTurn[] = [];
        for (const query of ['a:b & c', '2', '3', '4', '5']) {
            trail = extendSearchTrail(trail, { query, mode: 'deep' }, { query: 'Кто?', mode: 'research' });
        }
        expect(trail.map((item) => item.query)).to.deep.equal(['a:b & c', '3', '4', '5']);
        const turn: SearchTurn = { query: 'Кто?', mode: 'research' };
        expect(parseSearchRoute(publicSearchUrl(turn, trail))).to.deep.equal({ turn, trail });
    });
});

describe('Search transport recovery', () => {
    const realFetch = window.fetch;
    afterEach(() => {
        window.fetch = realFetch;
        resetPlatformState();
    });

    for (const issue of ['first frame lost', 'early EOF', 'forbidden', 'different task', 'broken JSON', 'idle', 'offline', 'expired', 'gateway timeout', 'revoked', 'cancel']) {
        it(`sends a single question on ${issue}`, async () => {
            resetPlatformState();
            const bus = bootstrapTestBus({ factories: [search] });
            const state = () => search.selectors.slice(bus.getState());
            const requests: string[] = [];
            const tokens: string[] = [];
            let task = '';
            const sse = (result: unknown) => new Response('data: ' + JSON.stringify({ result }) + '\n\n', {
                headers: { 'content-type': 'text/event-stream' },
            });
            window.fetch = async (input, init) => {
                if (String(input).endsWith('/frontend/api/public/search/session')) {
                    requests.push('session');
                    return Response.json({
                        token: 'visitor-only', token_type: 'Bearer', branch_id: 'quick', flow_id: 'public_search',
                        expires_at: issue === 'expired' ? '2000-01-01T00:00:00Z' : '2099-01-01T00:00:00Z', embed_id: 'search', remaining_units: 19, research_units: 5,
                    });
                }
                if (!String(input).includes('/flows/')) return realFetch(input, init);
                const rpc = JSON.parse(String(init?.body)) as {
                    method: string; params: { id?: string; message?: { taskId: string } };
                };
                requests.push(rpc.method);
                tokens.push(new Headers(init?.headers).get('authorization') + '/' + init?.credentials);
                const contextId = request.run_id;
                if (rpc.method === 'SendStreamingMessage') {
                    task = rpc.params.message?.taskId ?? '';
                    if (issue === 'first frame lost') throw new TypeError('connection reset');
                    if (issue === 'gateway timeout') return new Response('lost response', { status: 504 });
                    if (issue === 'forbidden') return Response.json({ error: { message: 'denied' } }, { status: 403 });
                    if (issue === 'broken JSON') return new Response('data: !\n\n', { headers: { 'content-type': 'text/event-stream' } });
                    return sse({ task: { id: task, contextId, status: { state: 'TASK_STATE_SUBMITTED' } } });
                }
                if (issue === 'revoked') return new Response('revoked', { status: 403 });
                if (issue === 'offline' && requests.length <= 4) throw new TypeError('lost connection');
                if ((issue === 'idle' || issue === 'expired') && requests.length <= 4) return sse({ task: { id: task, contextId, status: { state: 'TASK_STATE_WORKING' } } });
                return sse({ task: {
                    id: issue === 'different task' ? 'other' : rpc.params.id, contextId,
                    status: { state: 'TASK_STATE_COMPLETED' },
                    artifacts: [{ artifactId: 'state', parts: [{ mediaType: 'application/json', data: {
                        serp_completed: { ...stream, markdown_sources: 'Example', file_context: '' },
                    } }] }],
                } });
            };
            dispatch(search.events.REQUESTED, request);
            if (issue === 'cancel') {
                await waitUntil(() => state().stream.task_primed);
                dispatch('frontend/public_search_run/reset', {});
                await new Promise(resolve => setTimeout(resolve, 500));
            }
            await waitUntil(() => !state().busy, 'search not settled', { timeout: 3500 });
            const interrupted = ['idle', 'offline', 'expired'].includes(issue);
            const reads = interrupted ? 2 : ['forbidden', 'broken JSON', 'cancel'].includes(issue) ? 0 : 1;
            expect(requests).to.deep.equal(['session', 'SendStreamingMessage', ...Array(reads).fill('SubscribeToTask')]);
            expect(tokens).to.deep.equal(Array(reads + 1).fill('Bearer visitor-only/omit'));
            expect(task).to.not.equal('');
            if (interrupted) {
                expect(state().error_kind).to.equal('search_check_result');
                expect(state().stream).to.deep.include({ query: request.query, remaining_units: 19 });
                expect(JSON.stringify(state())).not.to.include('visitor-only');
                dispatch(search.events.REQUESTED, { run_id: request.run_id, check: true });
                await waitUntil(() => !state().busy);
                if (issue === 'expired') {
                    expect(state().error_kind).to.equal('search_check_expired');
                    expect(requests).to.have.length(4);
                    return;
                }
                expect(requests).to.deep.equal(['session', 'SendStreamingMessage', ...Array(3).fill('SubscribeToTask')]);
                expect(tokens).to.deep.equal(Array(4).fill('Bearer visitor-only/omit'));
                expect(state().recent).to.have.length(1);
            }
            if (issue === 'revoked') expect(state().error_kind).to.equal('search_check_expired');
            if (interrupted || issue === 'early EOF' || issue === 'first frame lost' || issue === 'gateway timeout') {
                expect(state().stream).to.deep.include({ completed: true, task_id: task, answer: stream.answer, remaining_units: 19 });
            } else {
                expect(state().stream.completed).to.equal(false);
                expect(state().stream.answer).to.equal('');
                if (issue !== 'cancel') expect(state().error_kind).not.to.equal('');
            }
        });
    }
});
