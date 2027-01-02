import { observeStreamRender } from '@platform/lib/a2a/render-timing.js';
import { publicSearchStyles, renderPublicSearchForm } from '../components/public-search-form.js';
import { html, nothing } from 'lit';
import { publicSearchPageStyles } from '../styles/public-search.styles.js';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { guard } from 'lit/directives/guard.js';
import '@platform/lib/components/platform-hover-card.js';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { markdownToHtml } from '@platform/lib/utils/markdown.js';
import { applyInlineCitations } from '../_helpers/public-search-citations.js';
import {
    setPendingPublicSearchRunFiles,
    takePendingPublicSearchFiles,
} from '../_helpers/public-search-files.js';
import { takePublicSearchLandingTransition } from '../_helpers/public-search-transition.js';
import { redirectToLogin } from '@platform/lib/utils/build-service-entry-url.js';
import { marketingPageHostStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { bindInputVisibleInVisualViewport } from '@platform/lib/utils/ensure-input-visible-in-visual-viewport.js';
import '@platform/lib/components/platform-icon.js';
import '../components/landing/landing-header.js';
import '../components/landing/landing-footer.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { RouterState } from '@platform/lib/events/reducers/router.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

import {
    SEARCH_MODES, extendSearchTrail, fitSearchTrail, parentSearchRoutes, parseSearchRoute, publicSearchUrl, type PublicSearchMode, type SearchTurn,
} from '../_helpers/public-search-route.js';

type PublicSearchStream = ControllerFor<'frontend/public_search_run'>['state']['stream'];
type PublicSearchResult = PublicSearchStream['results'][number];
type ResearchStep = PublicSearchStream['research_steps'][number];

export class PublicSearchPage extends PlatformPage {
    static i18nNamespace = 'landing';

    static override properties: PropertyDeclarations = {
        _query: { state: true },
        _mode: { state: true },
        _selectedFiles: { state: true },
        _editing: { state: true },
        _serpLoadBlocked: { state: true },
        _entryAnimation: { state: true },
        _answerExpanded: { state: true },
        _answerOverflow: { state: true },
        _citation: { state: true },
        _citedOnly: { state: true },
    };
    declare _query: string;
    declare _mode: PublicSearchMode;
    declare _selectedFiles: File[];
    declare _editing: boolean;
    declare _serpLoadBlocked: boolean;
    declare _entryAnimation: string;
    declare _answerExpanded: boolean;
    declare _answerOverflow: boolean;
    declare _citation: HTMLAnchorElement | null;
    declare _citedOnly: boolean;
    private _leaveTimer?: ReturnType<typeof setTimeout>;

    private get _activeCitation() {
        return this._citation ? Number(this._citation.dataset.citation) : 0;
    }

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        marketingPageHostStyles,
        publicSearchStyles,
        publicSearchPageStyles,
    ];

    constructor() {
        super();
        this._search = this.useOp('frontend/public_search_run');
        observeStreamRender(this, 'search', () => this._search.busy);
        this._serpMore = this.useOp('frontend/public_search_serp_more');
        this._serpClick = this.useOp('frontend/public_search_serp_click');
        this._sourceDescribe = this.useOp('frontend/public_search_source_describe');
        this._route = this.select((state) => state.router);
        this._query = '';
        this._mode = 'quick';
        this._selectedFiles = [];
        this._editing = false;
        this._entryAnimation = 'direct';
        this._answerExpanded = false;
        this._answerOverflow = false;
        this._citation = null;
        this._citedOnly = false;
        this._lastRouteSig = '';
        this._runSeq = 0;
        this._serpObserver = null;
        this._serpObservedSentinel = null;
        this._serpLoadBlocked = false;
        this._lastSerpCacheKey = '';
        this._releaseSearchInputViewport = null;
    }
    private _search: ControllerFor<'frontend/public_search_run'>;
    private _serpMore: ControllerFor<'frontend/public_search_serp_more'>;
    private _serpClick: ControllerFor<'frontend/public_search_serp_click'>;
    private _sourceDescribe: ControllerFor<'frontend/public_search_source_describe'>;
    private _route: SelectController<RouterState>;
    private _lastRouteSig: string;
    private _trail: SearchTurn[] = [];
    private _draft = '';
    private readonly _locale = this.select((state) => state.i18n.locale);
    private _runSeq: number;
    private _serpObserver: IntersectionObserver | null;
    private _serpObservedSentinel: HTMLElement | null;
    private _lastSerpCacheKey: string;
    private _answerObserver: ResizeObserver | null = null;
    private _observedAnswer: HTMLElement | null = null;
    private _releaseSearchInputViewport: (() => void) | null;


    override firstUpdated(changedProperties: PropertyValues<this>): void {
        super.firstUpdated(changedProperties);
        this._bindSearchInputViewport();
    }

    _bindSearchInputViewport() {
        const root = this.renderRoot;
        if (!root) {
            return;
        }
        const input = root.querySelector('[data-role="public-search-input"]');
        if (!(input instanceof HTMLInputElement)) {
            return;
        }
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
        }
        this._releaseSearchInputViewport = bindInputVisibleInVisualViewport(input);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const pendingFiles = takePendingPublicSearchFiles();
        if (pendingFiles.length > 0) {
            this._selectedFiles = pendingFiles;
        }
    }

    override willUpdate(changedProperties: PropertyValues<this>): void {
        super.willUpdate(changedProperties);
        this._syncFromRoute();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        clearTimeout(this._leaveTimer);
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
            this._releaseSearchInputViewport = null;
        }
        this._answerObserver?.disconnect();
        this._observedAnswer = null;
        if (this._serpObserver !== null) {
            this._serpObserver.disconnect();
            this._serpObserver = null;
            this._serpObservedSentinel = null;
        }
    }

    override updated(changedProperties: PropertyValues<this>): void {
        super.updated(changedProperties);
        if (this._citation && !this._citation.isConnected) this._citation = null;
        const stream = this._search.state.stream;
        if (stream.serp_cache_key !== this._lastSerpCacheKey) {
            this._lastSerpCacheKey = stream.serp_cache_key;
            this._serpLoadBlocked = false;
        }
        this._ensureSerpSentinelObserver(stream);
        const answer = this.renderRoot.querySelector('.answer-collapse .answer-text');
        if (answer !== this._observedAnswer) {
            this._answerObserver?.disconnect();
            this._observedAnswer = null;
            if (answer instanceof HTMLElement) {
                this._observedAnswer = answer;
                if (!this._answerObserver) {
                    this._answerObserver = new ResizeObserver(() => this._measureAnswerOverflow());
                }
                this._answerObserver.observe(answer);
                if (answer.parentElement) this._answerObserver.observe(answer.parentElement);
            }
        }
    }

    _measureAnswerOverflow() {
        const box = this._observedAnswer?.parentElement;
        if (box && this._observedAnswer) {
            // Keep a short ending visible. Only fold when at least three lines would be hidden.
            const lines = Number(getComputedStyle(box).getPropertyValue('--overview-lines'));
            const lineHeight = Number.parseFloat(getComputedStyle(this._observedAnswer).lineHeight);
            this._answerOverflow = this._observedAnswer.scrollHeight > (lines + 3) * lineHeight;
        }
    }

    _syncFromRoute() {
        const route = this._route.value;
        if (!route || route.routeKey !== 'search') {
            return;
        }
        if (route.search === this._lastRouteSig && this._lastRouteSig) return;
        const { turn, trail } = parseSearchRoute(route.search);
        const sig = publicSearchUrl(turn, trail);
        if (sig === this._lastRouteSig) return;
        this._lastRouteSig = sig;
        this._draft = '';
        this._trail = trail;
        this._mode = turn.mode;
        this._query = '';
        this._editing = false;
        if (!turn.query) {
            this._entryAnimation = 'direct';
            this._selectedFiles = [];
            this._search.reset(null);
            this._sourceDescribe.reset(null);
            return;
        }
        this._entryAnimation = takePublicSearchLandingTransition(turn.query, turn.mode) ? 'landing' : 'direct';
        this._openTurn(turn, this._entryAnimation === 'direct');
    }

    _isStreamActive(stream: PublicSearchStream) {
        return stream.phase !== 'idle' || this._search.busy || stream.results.length > 0;
    }

    _submit(event: Event) {
        event.preventDefault();
        const query = this._query.trim();
        if (!query) {
            if (this._selectedFiles.length) this.toast('search_page.file_query_required', { type: 'warning' });
            return;
        }
        const current = this._search.state.stream;
        const turn = { query, mode: this._mode };
        const trail = this._isStreamActive(current) && !this._editing
            ? extendSearchTrail(this._trail, current, turn) : fitSearchTrail(this._trail, turn);
        this._go(turn, trail);
    }

    _go(turn: SearchTurn, trail: SearchTurn[]) {
        const search = publicSearchUrl(turn, trail);
        if (search === this._lastRouteSig) {
            this._editing = false;
            this._query = '';
            this._openTurn(turn, false);
            return;
        }
        this.navigate('search', {}, { search });
    }

    _openTurn(turn: SearchTurn, reuse: boolean) {
        this._answerExpanded = false;
        this._answerOverflow = false;
        this._citation = null;
        this._citedOnly = false;
        this._serpLoadBlocked = false;
        this.renderRoot.querySelector('details.conversation')?.removeAttribute('open');
        this._sourceDescribe.reset(null);
        const language = this._locale.value;
        const cacheKey = this._selectedFiles.length ? '' : language + publicSearchUrl(turn, this._trail);
        const { recent, cacheKey: currentKey, parents: currentParents } = this._search.state;
        if (reuse && cacheKey && recent.some((item) => item.key === cacheKey)) {
            this._search.restore({ key: cacheKey });
            return;
        }
        const previous = currentKey.startsWith(language + '?') ? currentKey.slice(language.length) : '';
        const parents = parentSearchRoutes(turn, this._trail, previous, currentParents);
        const history = this._trail.map((item, index) => {
            const priorKey = language + parents[index];
            const prior = index === this._trail.length - 1 ? recent.find((entry) => entry.key === priorKey) : undefined;
            const answer = prior ? (prior.stream.mode === 'research' ? prior.stream.report : prior.stream.answer) : '';
            return { question: item.query, answer: answer.slice(0, 1600) };
        });
        this._runSeq += 1;
        const runId = `public_search_${Date.now().toString(36)}_${this._runSeq.toString(36)}`;
        try {
            setPendingPublicSearchRunFiles(runId, this._selectedFiles);
        } catch (error) {
            this.toast('search_page.file_upload_error', {
                type: 'error',
                vars: { message: this._fileErrorMessage(error) },
            });
            return;
        }
        void this._search.run({ run_id: runId, query: turn.query, mode: turn.mode, history, parents, language, cacheKey });
    }

    _focusComposer() {
        if (this._editing) {
            this._editing = false;
            this._query = this._draft;
        }
        this._focusInput();
    }

    _focusInput() {
        const input = this.renderRoot.querySelector('[data-role="public-search-input"]');
        if (input instanceof HTMLInputElement) input.focus();
    }

    _editTurn(stream: PublicSearchStream) {
        if (!this._editing) this._draft = this._query;
        this._editing = !this._editing;
        this._query = this._editing ? stream.query : this._draft;
        this._mode = stream.mode;
        this._focusInput();
    }

    _startOver() {
        this.navigate('search', {}, { search: '' });
        this._focusInput();
    }

    _fileErrorMessage(error: unknown) {
        if (error instanceof Error && typeof error.message === 'string' && error.message !== '') {
            return error.message;
        }
        return String(error);
    }

    _markdownTemplate(text: string) {
        return unsafeHTML(markdownToHtml(text));
    }

    _citationSource(stream: PublicSearchStream, rank: number) {
        return stream.mode === 'research'
            ? stream.research_sources.find((source) => source.index === rank)
            : stream.results[rank - 1];
    }

    _answerContent(stream: PublicSearchStream, cited: Set<number>) {
        const text = stream.mode === 'research' ? stream.report : stream.answer;
        const markup = applyInlineCitations(markdownToHtml(text), (rank) => {
            const source = this._citationSource(stream, rank);
            if (!source || !/^https?:\/\//.test(source.url)) return null;
            cited.add(rank);
            return { url: source.url, label: source.title };
        });
        return html`
            <div class="answer-text" data-role="answer-text"
                @click=${this._onAnswerClick} @focusin=${this._previewCitation}
                @focusout=${this._dismissCitation} @pointerover=${this._previewCitation}
                @pointerout=${this._leaveCitation}>${unsafeHTML(markup)}</div>
        `;
    }

    _onAnswerClick(event: Event) {
        const link = event.target;
        if (!(link instanceof HTMLAnchorElement && link.dataset.citation)) return;
        const stream = this._search.state.stream;
        const index = Number(link.dataset.citation) - 1;
        const result = stream.results[index];
        if (result) this._reportSourceClick(stream, result, index);
    }

    _previewCitation(event: PointerEvent | FocusEvent) {
        if (event instanceof PointerEvent && event.pointerType === 'touch') return;
        const link = event.target;
        if (!(link instanceof HTMLAnchorElement && link.dataset.citation)) return;
        clearTimeout(this._leaveTimer);
        this._citation = link;
        if (event.type === 'focusin') {
            const box = link.closest('.answer-collapse');
            if (box && link.getBoundingClientRect().bottom > box.getBoundingClientRect().bottom) {
                this._answerExpanded = true;
            }
        }
    }

    _leaveCitation() {
        if (!this._citation || this._citation === this.shadowRoot?.activeElement) return;
        clearTimeout(this._leaveTimer);
        this._leaveTimer = setTimeout(() => this._dismissCitation(), 160);
    }

    _dismissCitation() {
        clearTimeout(this._leaveTimer);
        this._citation = null;
    }

    _renderCitationPreview(stream: PublicSearchStream) {
        const rank = this._activeCitation;
        if (!rank) return nothing;
        const source = this._citationSource(stream, rank);
        if (!source) return nothing;
        return html`
            <platform-hover-card open .anchor=${this._citation} placement="top-start"
                @hover-card-enter=${() => clearTimeout(this._leaveTimer)}
                @hover-card-leave=${this._leaveCitation} @hover-card-dismiss=${this._dismissCitation}>
                <div class="citation-preview">
                    <span><platform-icon name="globe" size="15"></platform-icon>
                        ${source.site_name !== '' ? source.site_name : source.url} · [${rank}]</span>
                    <strong>${source.title}</strong>
                    ${source.snippet ? html`<p class="source-snippet">${this._renderSnippet(source.snippet)}</p>` : nothing}
                </div>
            </platform-hover-card>
        `;
    }

    _toggleAnswerExpand() {
        this._answerExpanded = !this._answerExpanded;
    }

    _insightForUrl(stream: PublicSearchStream, url: string) {
        for (const insight of stream.result_insights) {
            if (insight.url === url) {
                return insight;
            }
        }
        return null;
    }

    _describeSource(stream: PublicSearchStream, result: PublicSearchResult) {
        if (this._sourceDescribe.busy) {
            return;
        }
        this._runSeq += 1;
        const runId = `public_search_source_${Date.now().toString(36)}_${this._runSeq.toString(36)}`;
        void this._sourceDescribe.run({
            run_id: runId,
            query: stream.query,
            source: result,
        });
    }

    _renderComposer(active: boolean) {
        const followup = active && !this._editing;
        return renderPublicSearchForm({
            query: this._query,
            mode: this._mode,
            placeholder: followup ? this.t('search_page.followup') : this.t('search_page.placeholder'),
            followup,
            onEscape: () => {
                if (!this._editing) return false;
                this._focusComposer();
                return true;
            },
            files: this._selectedFiles,
            t: (key) => this.t(key),
            onInput: (value) => { this._query = value; },
            onMode: (mode) => { this._mode = mode; },
            onFiles: (files) => { this._selectedFiles = files; },
            onFileError: (message) => this.toast('search_page.file_upload_error', { type: 'error', vars: { message } }),
            onSubmit: this._submit,
        });
    }

    _searchErrorCopy(kind: string) {
        switch (kind) {
            case 'search_timeout':
                return [this.t('search_page.error_timeout_title'), this.t('search_page.error_timeout_text')];
            case 'search_service_unavailable':
                return [this.t('search_page.error_service_title'), this.t('search_page.error_service_text')];
            case 'search_runtime_unavailable':
                return [this.t('search_page.error_runtime_title'), this.t('search_page.error_runtime_text')];
            case 'search_check_result':
                return [this.t('search_page.check_title'), this.t('search_page.check_text')];
            case 'search_check_expired':
                return [this.t('search_page.check_expired_title'), this.t('search_page.check_expired_text')];
            case 'search_stream_incomplete':
                return [this.t('search_page.error_stream_title'), this.t('search_page.error_stream_text')];
            case 'search_quota_exhausted':
                return [this.t('search_page.quota_exhausted_title'), this.t('search_page.quota_exhausted_text')];
            case 'search_failed':
                return [this.t('search_page.error_generic_title'), this.t('search_page.error_generic_text')];
            default:
                throw new Error('Missing search error kind');
        }
    }

    _retrySearch() {
        const { busy, error_kind, stream } = this._search.state;
        if (busy || !error_kind || error_kind === 'search_check_expired') return;
        if (error_kind === 'search_check_result') {
            void this._search.run({ run_id: stream.run_id, check: true });
            return;
        }
        this._openTurn(stream, false);
    }

    _loginFromQuota() {
        redirectToLogin();
    }

    _renderSearchError() {
        const { error_kind: kind, error_detail: detail } = this._search.state;
        const [title, text] = this._searchErrorCopy(kind);
        const isQuotaExhausted = kind === 'search_quota_exhausted';
        const pending = kind === 'search_check_result';
        const action = isQuotaExhausted ? this.t('search_page.quota_exhausted_login')
            : pending ? this.t('search_page.check_result') : this.t('search_page.error_retry');
        return html`
            <section class="answer-panel" role=${pending ? 'status' : 'alert'} data-state=${pending ? 'pending' : 'error'}>
                <div class="answer-error">
                    <div class="answer-error-main">
                        <span class="answer-error-icon">
                            <platform-icon name=${pending ? 'clock' : 'notification-warning'} size="18" aria-hidden="true"></platform-icon>
                        </span>
                        <div class="answer-error-copy">
                            <h2 class="answer-error-title">${title}</h2>
                            <p class="answer-error-text">${text}</p>
                            ${kind === 'search_check_expired' ? nothing : html`
                                <button class="answer-error-action" type="button"
                                        @click=${isQuotaExhausted ? this._loginFromQuota : this._retrySearch}>
                                    ${action}
                                </button>
                            `}
                        </div>
                    </div>
                    ${!isQuotaExhausted && detail !== ''
                        ? html`
                            <details class="answer-error-details">
                                <summary>${this.t('search_page.error_details')}</summary>
                                <pre class="answer-error-code">${detail}</pre>
                            </details>
                        `
                        : nothing}
                </div>
            </section>
        `;
    }

    _pendingAnswer(stream: PublicSearchStream) {
        if (stream.phase === 'results' && stream.rank_stage === 'preview' && stream.serp_cache_key !== '') {
            return this.t('search_page.refining_order');
        }
        if (['results', 'suggestions', 'insights'].includes(stream.phase)) {
            return stream.results.length ? this.t('search_page.synthesizing') : this.t('search_page.no_results');
        }
        return this._trail.length ? this.t('search_page.resolving') : this.t('search_page.answer_pending');
    }

    _renderAnswer(stream: PublicSearchStream, content: TemplateResult) {
        const error = this._search.error;
        if (typeof error === 'string' && error !== '') {
            return this._renderSearchError();
        }
        const hasAnswer = stream.answer.trim() !== '';
        const streaming = !stream.completed;
        const collapsed = this._answerOverflow && !this._answerExpanded;
        return html`
            <section class="answer-panel">
                <h2 class="panel-label">
                    <span class="answer-mark"><platform-icon name="sparkle" size="20"></platform-icon></span>
                    <span>${this.t('search_page.ai_overview_label')}</span>
                    ${streaming ? html`<span class="stream-dot"></span>` : nothing}
                </h2>
                <div id="search-overview" class="answer-collapse ${collapsed ? 'is-collapsed' : ''}">
                    ${hasAnswer ? content : html`<div class="answer-placeholder" role="status">${this._pendingAnswer(stream)}</div>`}
                </div>
                ${this._answerOverflow ? html`
                    <button class="answer-toggle" type="button" aria-controls="search-overview" aria-expanded=${String(this._answerExpanded)} @click=${this._toggleAnswerExpand}>
                        ${this._answerExpanded ? this.t('search_page.answer_show_less') : this.t('search_page.answer_show_full')}
                        <platform-icon name=${this._answerExpanded ? 'chevron-up' : 'chevron-down'} size="14"></platform-icon>
                    </button>
                ` : nothing}
                ${this._renderAnswerActions(stream)}
            </section>
        `;
    }

    _renderSourceAiDescription(result: PublicSearchResult) {
        const descriptions = this._sourceDescribe.state.descriptions;
        const activeUrl = this._sourceDescribe.state.active_url;
        const description = descriptions[result.url];
        const isActive = activeUrl === result.url;
        if (isActive && typeof this._sourceDescribe.error === 'string' && this._sourceDescribe.error !== '') {
            return html`
                <div class="source-ai-panel">
                    <p class="source-ai-label">
                        <platform-icon name="notification-error" size="13"></platform-icon>
                        <span>AI</span>
                    </p>
                    <div class="source-ai-markdown">${this._sourceDescribe.error}</div>
                </div>
            `;
        }
        if (!description) return nothing;
        const { answer, activity, completed } = description;
        const hasAnswer = answer.trim() !== '';
        if (!hasAnswer && !completed && this._sourceDescribe.busy) {
            return html`
                <div class="source-ai-panel">
                    <p class="source-ai-label"><span class="stream-dot"></span><span>AI</span></p>
                    <div class="source-ai-markdown">${activity}</div>
                </div>
            `;
        }
        if (!hasAnswer) {
            return nothing;
        }
        return html`
            <div class="source-ai-panel">
                <p class="source-ai-label">
                    ${completed ? html`<platform-icon name="check" size="13"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>AI</span>
                </p>
                <div class="source-ai-markdown">
                    ${this._markdownTemplate(answer)}
                </div>
            </div>
        `;
    }

    _onImageError(event: Event) {
        if (event.currentTarget instanceof HTMLImageElement) {
            event.currentTarget.hidden = true;
        }
    }

    _canLoadMore(stream: PublicSearchStream) {
        return stream.has_more && stream.serp_cache_key !== ''
            && (stream.rank_stage === 'refined' || stream.completed);
    }

    _ensureSerpSentinelObserver(stream: PublicSearchStream) {
        const sentinel = this.renderRoot.querySelector('.source-scroll-sentinel');
        const shouldObserve = this._canLoadMore(stream)
            && !this._serpLoadBlocked
            && !this._serpMore.busy;

        if (!(sentinel instanceof HTMLElement) || !shouldObserve) {
            if (this._serpObserver !== null && this._serpObservedSentinel !== null) {
                this._serpObserver.unobserve(this._serpObservedSentinel);
                this._serpObservedSentinel = null;
            }
            return;
        }

        if (this._serpObserver === null) {
            this._serpObserver = new IntersectionObserver((entries) => {
                if (entries.some((entry) => entry.isIntersecting && entry.target === this._serpObservedSentinel)) {
                    void this._loadMoreSerp();
                }
            }, { root: null, rootMargin: '240px 0px', threshold: 0 });
        }

        if (this._serpObservedSentinel === sentinel) {
            return;
        }

        if (this._serpObservedSentinel !== null) {
            this._serpObserver.unobserve(this._serpObservedSentinel);
        }
        this._serpObservedSentinel = sentinel;
        this._serpObserver.observe(sentinel);
    }

    async _loadMoreSerp() {
        const stream = this._search.state.stream;
        if (!this._canLoadMore(stream) || this._serpMore.busy) {
            return;
        }
        this._serpLoadBlocked = false;
        if (stream.page_limit <= 0) {
            throw new Error('search-page: page_limit must be positive');
        }
        const result = await this._serpMore.run({
            run_id: stream.run_id,
            serp_cache_key: stream.serp_cache_key,
            offset: stream.results.length,
            limit: stream.page_limit,
            mode: stream.mode,
        });
        const current = this._search.state.stream;
        if (result === null && current.run_id === stream.run_id && current.serp_cache_key === stream.serp_cache_key) {
            this._serpLoadBlocked = true;
        }
    }

    _reportSourceClick(stream: PublicSearchStream, result: PublicSearchResult, index: number) {
        if (stream.query === '') {
            return;
        }
        const position = index + 1;
        void this._serpClick.run({
            query: stream.query,
            mode: stream.mode,
            url: result.url,
            position,
            provider: result.provider,
            search_index_id: '',
            serp_cache_key: stream.serp_cache_key,
        });
    }

    // ts_headline выделяет совпадения парными **. Остальной текст сниппета
    // выводим как текст, без блочного Markdown и удалённых изображений.
    _renderSnippet(snippet: string) {
        return snippet.split(/\*\*([^*]+)\*\*/g).map((part, index) =>
            index % 2 === 1 ? html`<mark>${part}</mark>` : part,
        );
    }

    _renderSource(stream: PublicSearchStream, result: PublicSearchResult, index: number) {
        const insight = this._insightForUrl(stream, result.url);
        const activeUrl = this._sourceDescribe.state.active_url;
        const describing = this._sourceDescribe.busy && activeUrl === result.url;
        const site = result.site_name !== '' ? result.site_name : result.display_url;
        const rank = index + 1;
        const preview = result.preview_image_url;
        const showPreview = preview !== '' && preview !== result.favicon_url && !/(?:favicon|[\/_-]logo[.\/_-]|\.ico(?:[?#]|$))/i.test(preview);
        const describe = this.t('search_page.describe_source', { title: result.title });
        return html`
            <article class=${this._activeCitation === rank ? 'source-card is-cited' : 'source-card'} data-rank=${rank} data-url=${result.url}>
                <div class="source-site-row">
                    <span class="site-icon">
                        <platform-icon name="globe" size="15"></platform-icon>
                        ${result.favicon_url ? html`
                            <img class="source-favicon" src=${result.favicon_url} alt="" loading="lazy"
                                referrerpolicy="no-referrer" @error=${this._onImageError}>
                        ` : nothing}
                    </span>
                    <span class="source-site-name" title=${site}>${site}</span>
                    ${result.display_url && result.display_url !== site ? html`
                        <span class="source-display-url" title=${result.display_url}>${result.display_url}</span>
                    ` : nothing}
                    <span class="source-rank" title=${insight === null ? nothing : insight.relevance_hint}>[${rank}]</span>
                    <button type="button" class="source-ai-button" title=${describe} aria-label=${describe}
                        ?disabled=${this._sourceDescribe.busy} @click=${() => this._describeSource(stream, result)}>
                        ${describing ? html`<span class="stream-dot"></span>` : html`<platform-icon name="sparkle" size="15"></platform-icon>`}
                        ${this.t('search_page.summary')}
                    </button>
                </div>
                <div class="source-body">
                    <div>
                        <a class="source-title" href=${result.url} target="_blank" rel="noopener noreferrer"
                            @click=${() => this._reportSourceClick(stream, result, index)}>${result.title}</a>
                        ${result.snippet.trim() ? html`<p class="source-snippet">${this._renderSnippet(result.snippet)}</p>` : nothing}
                    </div>
                    ${showPreview ? html`
                        <img class="source-thumb" src=${preview} alt="" loading="lazy"
                            referrerpolicy="no-referrer" @error=${this._onImageError}>
                    ` : nothing}
                </div>
                ${this._renderSourceAiDescription(result)}
            </article>
        `;
    }

    _renderSkeletons() {
        return Array.from({ length: 3 }, () => html`
            <div class="skeleton motion-skeleton-group" aria-hidden="true">
                <span class="motion-skeleton" data-shape="line"></span>
                <span class="motion-skeleton" data-shape="line"></span>
                <span class="motion-skeleton" data-shape="line"></span>
                <span class="motion-skeleton" data-shape="line"></span>
            </div>
        `);
    }

    _renderPagination(stream: PublicSearchStream) {
        if (!this._canLoadMore(stream)) return nothing;
        return html`
            <div class="source-scroll-sentinel" aria-live="polite">
                ${this._serpLoadBlocked ? html`<span>${this.t('search_page.load_more_error')}</span>` : nothing}
                <button type="button" class="load-more" ?disabled=${this._serpMore.busy} @click=${this._loadMoreSerp}>
                    ${this._serpMore.busy ? this.t('search_page.loading_more') : this.t('search_page.load_more')}
                </button>
            </div>
        `;
    }

    _renderSourceFilter(stream: PublicSearchStream, count: number, cited: Set<number>) {
        if (!stream.completed || !cited.size || (cited.size === count && !stream.has_more)) return nothing;
        return html`
            <button type="button" class="citation-filter" aria-pressed=${String(this._citedOnly)}
                @click=${() => { this._citedOnly = !this._citedOnly; }}>
                <platform-icon name=${this._citedOnly ? 'check' : 'link'} size="14"></platform-icon>
                ${this.t('search_page.cited', { count: String(cited.size) })}
            </button>
        `;
    }

    _renderSources(stream: PublicSearchStream, cited: Set<number>) {
        const count = stream.results.length;
        if (!count && !this._search.busy && !stream.completed) return nothing;
        return html`
            <section class="sources-panel" tabindex="-1" aria-label=${this.t('search_page.sources_label')}>
                <div class="panel-label">
                    <platform-icon name="globe" size="18"></platform-icon>
                    <h2>${this.t('search_page.sources_label')}</h2>
                    ${this._renderSourceFilter(stream, count, cited)}
                    ${!this._citedOnly && stream.total_count > 0 ? html`
                        <span class="panel-count">${this.t('search_page.results_shown_of_total', {
                            shown: String(count), total: String(stream.total_count),
                        })}</span>
                    ` : nothing}
                </div>
                <div class="source-list">
                    ${count === 0 ? (this._search.busy ? this._renderSkeletons() : html`<p>${this.t('search_page.no_results')}</p>`) : nothing}
                    ${repeat(stream.results, (result) => result.url, (result, index) =>
                        this._citedOnly && !cited.has(index + 1) ? nothing : this._renderSource(stream, result, index))}
                </div>
                ${this._citedOnly ? nothing : this._renderPagination(stream)}
            </section>
        `;
    }

    _renderProviders(stream: PublicSearchStream) {
        const providers: { name: string; ok: boolean; resultsCount: number }[] = [];
        for (const [name, status] of Object.entries(stream.providers)) {
            providers.push({
                name,
                ok: status.ok,
                resultsCount: status.results_count,
            });
        }
        if (providers.length === 0) {
            return html``;
        }
        return html`
            <details class="provider-panel">
                <summary>${this.t('search_page.providers_label')}</summary>
                <div class="provider-list">
                    ${providers.map((provider) => html`
                        <span class="provider-chip" data-ok=${provider.ok ? 'true' : 'false'}>
                            <span class="provider-state"></span>
                            <span>${provider.name}</span>
                            <span class="provider-count">${provider.resultsCount}</span>
                        </span>
                    `)}
                </div>
            </details>
        `;
    }

    _renderSuggestions(stream: PublicSearchStream) {
        const seen = new Set([...this._trail, stream].map((item) => item.query.trim().toLowerCase()));
        const unique = (text: string) => {
            const key = text.trim().toLowerCase();
            if (!key || seen.has(key)) return false;
            seen.add(key);
            return true;
        };
        const followups = stream.followups.filter(({ text }) => unique(text));
        const related = stream.suggestions.filter(({ text }) => unique(text));
        if (!followups.length && !related.length) return nothing;
        const chip = (text: string, followup: boolean) => html`
            <button class="suggest-chip" type="button" @click=${() => {
                const target = { query: text, mode: this._mode };
                this._go(target, followup ? extendSearchTrail(this._trail, stream, target) : []);
            }}>
                <span>${text}</span><platform-icon name="chevron-right" size="16"></platform-icon>
            </button>
        `;
        return html`
            <section class="suggest-panel">
                ${followups.length ? html`
                    <h2 class="panel-label"><platform-icon name="chat" size="18"></platform-icon>${this.t('search_page.continue')}</h2>
                    ${followups.map(({ text }) => chip(text, true))}
                ` : nothing}
                ${related.length ? html`
                    <details class="related">
                        <summary>${this.t('search_page.related_label')}</summary>
                        ${related.map(({ text }) => chip(text, false))}
                    </details>
                ` : nothing}
            </section>
        `;
    }

    _visitParent(index: number) {
        const search = this._search.state.parents[index];
        if (search) this.navigate('search', {}, { search });
    }

    _turnModeLabel(mode: PublicSearchMode) {
        const option = SEARCH_MODES.find(({ key }) => key === mode);
        if (!option) throw new Error('Unknown search mode');
        return this.t(option.label);
    }

    _renderQuestion(stream: PublicSearchStream) {
        const edit = this._editing ? this.t('search_page.cancel_edit') : this.t('search_page.edit');
        return html`
            <header class="question" data-root=${String(!this._trail.length)}>
                <nav aria-label=${this.t('search_page.history')}>
                    ${this._trail.length ? html`
                        <details class="conversation">
                            <summary>
                                <platform-icon name="chat" size="16"></platform-icon>
                                ${this.t('search_page.context')}
                                <span class="turn-count">${this._trail.length}</span>
                            </summary>
                            <ol>
                                ${this._trail.map((item, index) => html`
                                    <li>
                                        <button type="button" @click=${() => this._visitParent(index)}>
                                            <span class="turn-question">${item.query}</span>
                                            <span class="turn-mode">${this._turnModeLabel(item.mode)}</span>
                                            <platform-icon name="chevron-right" size="15"></platform-icon>
                                        </button>
                                    </li>
                                `)}
                            </ol>
                        </details>
                    ` : nothing}
                    <button type="button" class="start-over" @click=${this._startOver}>
                        <platform-icon name="plus" size="16"></platform-icon>${this.t('search_page.start_over')}
                    </button>
                </nav>
                <div class="question-title">
                    <h1>${stream.query}</h1>
                    <button class="icon-tool" type="button" title=${edit} aria-label=${edit}
                        @click=${() => this._editTurn(stream)}>
                        <platform-icon name=${this._editing ? 'close' : 'edit'} size="17"></platform-icon>
                    </button>
                </div>
                ${stream.remaining_units !== null ? html`
                    <p class="resolved-query" role="status">${stream.remaining_units === 0
                        ? this.t('search_page.quota_spent')
                        : this.t('search_page.quota_remaining', {
                            remaining: String(stream.remaining_units),
                            research: String(stream.research_units),
                        })}</p>
                ` : nothing}
                ${this._trail.length && stream.effective_query && stream.effective_query !== stream.query ? html`
                    <p class="resolved-query">${this.t('search_page.searched_for', { query: stream.effective_query })}</p>
                ` : nothing}
            </header>
        `;
    }

    _showSources() {
        const section = this.renderRoot.querySelector<HTMLElement>('.sources-panel');
        if (!section) return;
        section.focus({ preventScroll: true });
        section.scrollIntoView({ block: 'start' });
    }

    _copySources(stream: PublicSearchStream) {
        return stream.mode === 'research'
            ? stream.research_sources.map((source) => `[${source.index}] ${source.title} — ${source.url}`).join('\n')
            : stream.markdown_sources;
    }

    _renderAnswerActions(stream: PublicSearchStream) {
        const research = stream.mode === 'research';
        const text = research ? stream.report : stream.answer;
        if (!stream.completed || !text.trim()) return nothing;
        const count = research ? stream.research_sources.length : stream.results.length;

        return html`
            <div class="answer-actions">
                <button type="button" @click=${this._focusComposer}>
                    <platform-icon name="reply" size="16"></platform-icon>${this.t('search_page.ask')}
                </button>
                ${count ? html`
                    <button type="button" @click=${this._showSources}>
                        <platform-icon name="globe" size="16"></platform-icon>${this.t('search_page.sources_label')}
                    </button>
                ` : nothing}
                <button type="button" class="copy-answer" title=${this.t('search_page.copy')} aria-label=${this.t('search_page.copy')}
                    @click=${() => this.copyToClipboard([text, this._copySources(stream)].filter(Boolean).join('\n\n'), {
                    success_i18n_key: 'landing:search_page.copied', error_i18n_key: 'landing:search_page.copy_error',
                })}>
                    <platform-icon name="copy" size="16"></platform-icon><span>${this.t('search_page.copy')}</span>
                </button>
            </div>
        `;
    }

    _researchPhaseLabelKey(phase: string, report = false) {
        if (phase === 'plan') {
            return 'search_page.research_phase_plan';
        }
        if (phase === 'searching' || phase === 'search') {
            return 'search_page.research_phase_search';
        }
        if (phase === 'reading' || phase === 'read') {
            return 'search_page.research_phase_read';
        }
        if (phase === 'reflecting' || phase === 'reflect') {
            return 'search_page.research_phase_reflect';
        }
        if (phase === 'synthesizing') {
            return report ? 'search_page.research_report_synthesizing' : 'search_page.research_phase_synthesize';
        }
        return report ? 'search_page.research_report_pending' : 'search_page.research_phase_start';
    }

    _renderResearchStep(step: ResearchStep) {
        if (step.phase === 'plan') {
            return this.t('search_page.research_step_plan', { count: String(step.count) });
        }
        if (step.phase === 'search') {
            return this.t('search_page.research_step_search', { count: String(step.count) });
        }
        if (step.phase === 'read') {
            return this.t('search_page.research_step_read', { title: step.title });
        }
        if (step.phase === 'reflect') {
            return this.t('search_page.research_step_reflect', { count: String(step.count) });
        }
        return step.phase;
    }

    _renderResearchTimeline(stream: PublicSearchStream) {
        const steps = stream.research_steps;
        return html`
            <section class="answer-panel">
                <p class="panel-label">
                    ${stream.completed ? html`<platform-icon name="check" size="14"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>${this.t('search_page.research_timeline_label')}</span>
                </p>
                <div class="research-timeline">
                    ${steps.length === 0
                        ? html`<div class="research-step" data-active="true">
                            <platform-icon class="step-icon" name="sparkle" size="14"></platform-icon>
                            <span>${this.t(this._researchPhaseLabelKey(stream.phase))}</span>
                        </div>`
                        : repeat(
                            steps,
                            (step, index) => `${step.phase}-${index}-${step.count}`,
                            (step) => html`
                                <div class="research-step">
                                    <platform-icon class="step-icon" name="check" size="14"></platform-icon>
                                    <span>${this._renderResearchStep(step)}</span>
                                </div>
                            `,
                        )}
                    ${!stream.completed && steps.length > 0 ? html`
                        <div class="research-step" data-active="true">
                            <span class="stream-dot"></span>
                            <span>${this.t(this._researchPhaseLabelKey(stream.phase))}</span>
                        </div>
                    ` : nothing}
                </div>
            </section>
        `;
    }

    _renderResearchPlan(stream: PublicSearchStream) {
        const subQuestions = stream.research_sub_questions;
        const outline = stream.research_outline;
        if (subQuestions.length === 0 && outline.length === 0) {
            return nothing;
        }
        return html`
            ${subQuestions.length > 0 ? html`
                <section class="suggest-panel">
                    <p class="panel-label">
                        <platform-icon name="layers" size="14"></platform-icon>
                        <span>${this.t('search_page.research_subquestions_label')}</span>
                    </p>
                    <ul class="research-subquestions">
                        ${subQuestions.map((question: string) => html`<li>${question}</li>`)}
                    </ul>
                </section>
            ` : nothing}
            ${outline.length > 0 ? html`
                <section class="suggest-panel">
                    <p class="panel-label">
                        <platform-icon name="list" size="14"></platform-icon>
                        <span>${this.t('search_page.research_outline_label')}</span>
                    </p>
                    <ul class="research-subquestions">
                        ${outline.map((section: string) => html`<li>${section}</li>`)}
                    </ul>
                </section>
            ` : nothing}
        `;
    }

    _renderResearchReport(stream: PublicSearchStream, content: TemplateResult) {
        const error = this._search.error;
        if (typeof error === 'string' && error !== '') {
            return this._renderSearchError();
        }
        const showReport = stream.completed || stream.phase === 'synthesizing';
        const hasReport = showReport && stream.report.trim() !== '';
        return html`
            <section class="answer-panel research-report">
                <p class="panel-label">
                    ${stream.completed ? html`<platform-icon name="sparkle" size="14"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>${this.t('search_page.research_report_label')}</span>
                </p>
                ${stream.research_brief !== '' ? html`<p class="research-brief">${stream.research_brief}</p>` : nothing}
                ${hasReport
                    ? content
                    : html`<div class="answer-placeholder" role="status">${this.t(this._researchPhaseLabelKey(stream.phase, true))}</div>`}
                ${this._renderAnswerActions(stream)}
            </section>
        `;
    }

    _renderResearchSources(stream: PublicSearchStream, cited: Set<number>) {
        const sources = stream.research_sources;
        if (sources.length === 0 && !this._search.busy) {
            return nothing;
        }
        return html`
            <section class="sources-panel" tabindex="-1" aria-label=${this.t('search_page.sources_label')}>
                <div class="panel-label">
                    <platform-icon name="link" size="18"></platform-icon>
                    <h2>${this.t('search_page.sources_label')}</h2>
                    ${this._renderSourceFilter(stream, sources.length, cited)}
                    <span class="panel-count">${this._citedOnly ? cited.size : sources.length}</span>
                </div>
                <div class="source-list">
                    ${sources.length === 0 && this._search.busy ? html`
                        ${this._renderSkeletons()}
                    ` : nothing}
                    ${repeat(
                        this._citedOnly ? sources.filter((source) => cited.has(source.index)) : sources,
                        (source) => source.url,
                        (source) => html`
                            <article data-rank=${source.index} class=${this._activeCitation === source.index ? 'source-card is-cited' : 'source-card'}>
                                <div class="source-body">
                                    <div class="source-head">
                                        <span class="source-rank">${source.index}</span>
                                        <a class="source-title" href=${source.url} target="_blank" rel="noopener">${source.title}</a>
                                    </div>
                                    <p class="source-snippet">${source.snippet !== '' ? this._renderSnippet(source.snippet) : source.url}</p>
                                </div>
                            </article>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderBody(stream: PublicSearchStream) {
        if (!this._isStreamActive(stream)) {
            const hint = this._mode === 'quick' ? this.t('search_page.quick_hint')
                : this._mode === 'deep' ? this.t('search_page.deep_hint') : this.t('search_page.research_hint');
            return html`
                <p class="search-hint" aria-live="polite">${hint}</p>
                <div class="examples">
                    ${[
                        { icon: 'globe', query: this.t('search_page.example_plan') },
                        { icon: 'layers', query: this.t('search_page.example_compare') },
                        { icon: 'sparkle', query: this.t('search_page.example_explain') },
                    ].map(({ icon, query }) => html`
                        <button type="button" @click=${() => { this._query = query; this._focusComposer(); }}>
                            <platform-icon name=${icon} size="18"></platform-icon>
                            <span>${query}</span>
                            <platform-icon name="chevron-right" size="15"></platform-icon>
                        </button>
                    `)}
                </div>
            `;
        }
        const research = stream.mode === 'research';
        const cited = new Set<number>();
        const content = this._answerContent(stream, cited);
        return html`
            <main class="results-wrap">
                ${this._renderQuestion(stream)}
                ${research ? this._renderResearchReport(stream, content) : this._renderAnswer(stream, content)}
                <aside class="side-column">
                    ${research ? html`${this._renderResearchTimeline(stream)}${this._renderResearchPlan(stream)}`
                        : html`${this._renderSuggestions(stream)}${this._renderProviders(stream)}`}
                </aside>
                ${research ? this._renderResearchSources(stream, cited) : this._renderSources(stream, cited)}
            </main>
            ${this._renderCitationPreview(stream)}
        `;
    }

    override render(): TemplateResult {
        const stream = this._search.state.stream;
        const active = this._isStreamActive(stream);
        return html`
            <landing-header></landing-header>
            <div class="marketing-page-container">
                <div class="page" data-entry=${this._entryAnimation}>
                    <section class=${active ? 'search-head is-active' : 'search-head'}>
                        ${active ? nothing : html`
                            <div class="search-brand">
                                <span class="answer-mark"><platform-icon name="sparkle" size="19"></platform-icon></span>
                                ${this.t('search_page.title')}
                            </div>
                            <h1 class="search-title">${this.t('search_page.welcome')}</h1>
                        `}
                        ${this._renderComposer(active)}
                    </section>
                    ${guard([
                        this._search.state, this._sourceDescribe.state, this._serpMore.busy, this._serpLoadBlocked,
                        this._answerExpanded, this._answerOverflow, this._citation, this._citedOnly,
                        this._mode, this._editing, this._trail, this._locale.value, this._i18nSelectController?.value,
                    ], () => this._renderBody(stream))}
                </div>
                <landing-footer></landing-footer>
            </div>
        `;
    }
}

customElements.define('public-search-page', PublicSearchPage);
