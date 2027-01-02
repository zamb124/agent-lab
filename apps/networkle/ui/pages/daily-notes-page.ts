/** One cursor for the journal and ranked search. Note updates merge in the list resource.
 * Search and dictation seed the same note editor through networkle/note_compose.
 */
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles, inlineAlert } from '@platform/lib/styles/shared/records.styles.js';
import { countBadge } from '@platform/lib/styles/shared/badge.styles.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import { recordRoute } from '../_helpers/entity-type-ids.js';
import { calendarToday, formatPlatformDate, formatPlatformTime, normalizeIsoDateForField } from '@platform/lib/utils/format-platform-date.js';
import { isCalendarDay } from '@platform/lib/utils/instant.js';
import { contextProgressStyles } from '@platform/lib/components/llm/context-progress.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-price-chip.js';
import { PlatformFilterBar } from '@platform/lib/components/platform-filter-bar.js';
import '@platform/lib/components/platform-segmented-control.js';
import { draftId, noteAuthor, readNoteDraft } from '../_helpers/note-draft.js';
import { selectNetworkleSidebarOrDefaultNamespace } from '../_helpers/networkle-namespace-select.js';
import { ENTITY_RETRIEVAL_STAGES, SEARCH_MODES } from '../_helpers/entity-query.js';
import { html, css, nothing } from 'lit';
import { NetworkleNamespacePage } from './networkle-namespace-page.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { NETWORKLE_NOTE_UPDATED, NETWORKLE_TASK_UPDATED } from '../events/types.js';
import { markdownToHtml } from '@platform/lib/utils/markdown.js';
import { htmlToPlainText } from '@platform/lib/utils/markdown-html.js';
import { stripOuterMarkdownCodeFence } from '@platform/lib/utils/strip-outer-markdown-fence.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-date-picker.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-voice-dictation.js';
import '@platform/lib/components/layout/page-header.js';
import {
    assistantJournal,
    journalStyles,
    splitAssistantJournal,
    buildSummaryEntityLookupFromNoteBuckets,
    entityDisplayIconName,
    normalizeSummaryEntityLabelKey,
    resolveSummaryChipEntity,
    summaryChipUnresolvedIconName,
} from '../_helpers/related-entity-presenter.js';
import { analysisFailureCode, lastAnalysisError, renderAnalysisProgress, analysisNoticeStyles, renderAnalysisNotice } from '../_helpers/note-analysis.js';
import { openNetworkleLaraAssistant } from '../_helpers/open-networkle-lara-assistant.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
    PropertyValues,
} from 'lit';
import type { CursorListController, OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const ENTITY_TYPES_RESOURCE = 'networkle/entity_types';
const SUMMARY_ENTITY_TOKEN_RE = /\[(@?[^\]]+)\]\(entity:([^)]+)\)/gi;

const SUMMARY_CHIP_TONES = ['blue', 'cyan', 'orange', 'rose'];

const NOTE_SUBTYPE_ICONS = {
    call: 'phone-call',
    meeting: 'calendar',
    email: 'mail',
    task: 'tasks',
    note: 'doc-detail',
};

function noteSubtypeIcon(sub: string): string {
    switch (sub) {
        case 'call':
            return NOTE_SUBTYPE_ICONS.call;
        case 'meeting':
            return NOTE_SUBTYPE_ICONS.meeting;
        case 'email':
            return NOTE_SUBTYPE_ICONS.email;
        case 'task':
            return NOTE_SUBTYPE_ICONS.task;
        case 'note':
            return NOTE_SUBTYPE_ICONS.note;
        default:
            return 'doc-detail';
    }
}

function recordRows(value: unknown, kind = 'note'): Record<string, unknown>[] {
    if (!Array.isArray(value)) return [];
    const rows: Record<string, unknown>[] = [];
    for (const item of value) {
        if (!isPlainRecord(item)) throw new Error(`daily notes: ${kind} must be an object`);
        rows.push(item);
    }
    return rows;
}

function noteAttributes(note: Record<string, unknown>): Record<string, unknown> | null {
    return isPlainRecord(note.attributes) ? note.attributes : null;
}

const ACTIVE_ANALYZE_TASK_STATUSES = new Set(['pending', 'running']);

export class NetworkleDailyNotesPage extends NetworkleNamespacePage {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        _query: { state: true },
        _searchMode: { state: true },
        _isMobile: { state: true },
        _noteEntitiesByNoteId: { state: true },
        _analyzeTasksByNoteId: { state: true },
        _creatingNote: { state: true },
    };
    declare _query: string;
    declare _searchMode: string;
    declare _isMobile: boolean;
    declare _noteEntitiesByNoteId: Record<string, Record<string, unknown>[]>;
    declare _analyzeTasksByNoteId: Record<string, Record<string, unknown>>;
    declare _creatingNote: boolean;

    static override styles: CSSResultGroup = [
        NetworkleNamespacePage.styles,
        journalStyles,
        changeStyles,
        contextProgressStyles,
        analysisNoticeStyles,
        css`
        ${priceActionStyles}
            :host {
                display: flex;
                flex-direction: column;
                box-sizing: border-box;
                width: 100%;
                max-width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }

            .layout {
                display: grid;
                grid-template-columns: minmax(0, 1fr) clamp(284px, 28%, 376px);
                gap: var(--space-6);
                flex: 1;
                min-height: 0;
                min-width: 0;
            }
            .main-column {
                display: flex;
                flex-direction: column;
                min-width: 0;
                min-height: 0;
            }
            .toolbar-voice, .journal-actions {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .journal-actions { --dictation-size: var(--toolbar-action-height); }
            .journal-filters { margin-block-end: var(--space-3); }
            .date-input { margin-inline-start: auto; }
            .cards-scroll {
                container: notes / inline-size;
                overflow-y: auto;
                min-height: 0;
                scrollbar-gutter: stable;
                overscroll-behavior: contain;
            }
            .journal-day { margin-block-end: var(--space-6); }
            .day-heading {
                display: flex;
                align-items: baseline;
                gap: var(--space-3);
                margin: 0;
                font-size: var(--text-lg);
                letter-spacing: -0.02em;
                font-weight: var(--font-semibold);
                padding: var(--space-3) var(--space-2);
                color: var(--text-primary);
                border-bottom: 1px solid var(--glass-border-medium);
            }
            .day-count, .published-at, .match-score {
                color: var(--text-secondary);
                font: var(--font-medium) var(--text-sm)/1.5 var(--font-sans);
                font-variant-numeric: tabular-nums;
            }
            .day-count {
                ${countBadge}
                background: var(--glass-tint-subtle);
                color: var(--text-secondary);
            }
            .day-date { margin-inline-start: auto; color: var(--text-secondary); font-size: var(--text-sm); font-weight: var(--font-medium); }
            .tag-index { margin-top: var(--space-5); padding-inline: var(--space-4); }
            .tag-index h3 { color: var(--text-primary); margin: 0 0 var(--space-2); font-size: var(--text-base); }
            .tag-index .note-tag {
                width: 100%;
                justify-content: space-between;
                border-bottom: 1px solid var(--border-subtle);
            }
            .tag-index .note-tag span:first-child::first-letter { color: var(--accent); }
            .tag-index .note-tag span:last-child { font-variant-numeric: tabular-nums; }
            .note-card {
                border-radius: var(--radius-md);
                display: grid;
                position: relative;
                grid-template: "date action" auto "copy copy" auto / minmax(0, 1fr) auto;
                align-items: start;
                gap: var(--space-2);
                padding: var(--space-5) var(--space-2);
                transition: background var(--motion-duration-micro);
            }
            .note-card + .note-card { border-top: 1px solid var(--border-subtle); }
            .note-card:hover, .note-card:focus-within,
            .journal-filters:has(.search-box:focus-within kbd) + .cards-scroll .search-match:first-child {
                background: var(--glass-tint-subtle);
            }
            .published-at {
                grid-area: date;
                align-self: center;
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            .published-at platform-icon, .match-score { color: var(--accent); }
            .analysis-controls { grid-area: action; align-self: center; position: relative; }
            .note-copy { grid-area: copy; min-width: 0; overflow-wrap: anywhere; }
            .note-title { margin: 0; font-size: var(--text-lg); line-height: 1.4; letter-spacing: -0.02em; }
            .note-open {
                appearance: none;
                padding: 0;
                border: 0;
                background: transparent;
                font: inherit;
                color: var(--text-primary);
                text-align: start;
                cursor: pointer;
                overflow-wrap: anywhere;
                letter-spacing: inherit;
            }
            .note-lead {
                display: -webkit-box;
                -webkit-line-clamp: 3;
                -webkit-box-orient: vertical;
                overflow: hidden;
            }
            .note-open::after { border-radius: var(--radius-md); content: ''; position: absolute; inset: 0; }
            .note-open:focus-visible { outline: none; }
            .note-open:focus-visible::after {
                outline: 2px solid var(--accent);
                outline-offset: -2px;
            }
            .note-text {
                margin: var(--space-1) 0 0;
                color: var(--text-secondary);
                font-size: var(--text-base);
                line-height: 1.6;
                display: -webkit-box;
                -webkit-line-clamp: 3;
                -webkit-box-orient: vertical;
                overflow: hidden;
            }
            .note-links {
                display: flex;
                flex-wrap: wrap;
                gap: 0 var(--space-3);
                align-items: center;
                margin-top: var(--space-2);
            }
            .note-links > * { position: relative; }
            .note-author { display: inline-flex; align-items: center; max-width: 100%; }
            .note-author platform-user-chip { min-width: 0; }
            .file-count {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                pointer-events: none;
            }
            .note-tag {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                min-height: 48px;
                max-width: 100%;
                text-align: start;
                overflow-wrap: anywhere;
                border: none;
                padding: 0;
                font: var(--font-medium) var(--text-sm)/1.4 var(--font-sans);
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
            }
            .note-tag:hover, .note-tag[aria-pressed="true"], .entity-link { color: var(--accent); }
            .note-tag:hover { text-decoration: underline; }
            .search-match { row-gap: var(--space-1); padding-inline: var(--space-3); }
            .match-score {
                padding-inline-start: var(--space-2);
                border-inline-start: 1px solid var(--border-subtle);
            }
            @container notes (width > 580px) {
                .note-card:not(.search-match) {
                    grid-template: "date copy action" auto / 5.75rem minmax(0, 1fr) auto;
                    column-gap: var(--space-4);
                }
                .note-card:not(.search-match) .published-at { align-self: start; padding-top: var(--space-1); }
            }
            .note-preview-error {
                ${inlineAlert}
                display: grid;
                grid-template-columns: auto minmax(0, 1fr);
                row-gap: var(--space-1);
                align-items: center;
            }
            .note-preview-error-title { font-weight: var(--font-semibold); }
            .note-preview-error-detail {
                grid-column: 2;
                margin: 0;
                line-height: 1.45;
                color: var(--text-primary);
            }
            .analyze-btn {
                border: 1px solid transparent;
                background: transparent;
                color: var(--text-secondary);
                border-radius: var(--radius-full);
                width: var(--control-min-tap-target);
                height: var(--control-min-tap-target);
                display: inline-flex;
                align-items: center;
                justify-content: center;
                cursor: pointer;
            }
            .analyze-btn:hover { background: var(--accent-subtle); }
            .analyze-btn.has-draft {
                border-color: var(--accent-secondary);
                background: color-mix(in srgb, var(--accent-secondary) 18%, transparent);
                color: var(--accent-secondary);
            }
            .analyze-btn.has-applied {
                border-color: color-mix(in srgb, var(--success) 50%, transparent);
                background: color-mix(in srgb, var(--success) 12%, transparent);
                color: var(--success);
            }
            .analyze-btn.analysis-failed {
                border-color: var(--error-border);
                background: var(--error-bg);
                color: var(--error);
                animation: none;
            }
            .analyze-btn:disabled { opacity: var(--opacity-disabled); cursor: wait; }
            .context-rail {
                min-width: 0;
                min-height: 0;
                overflow-y: auto;
            }
            .summary-panel {
                background: var(--networkle-summary-bg);
                border-radius: var(--radius-lg);
                padding: var(--space-5);
                display: flex;
                flex-direction: column;
                min-height: 0;
                max-height: 100%;
                overflow: hidden;
            }
            .summary-header {
                align-items: center;
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto auto;
                gap: var(--space-2);
                margin-bottom: var(--space-2);
            }
            .summary-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin: 0;
                min-width: 0;
            }
            .summary-title-text {
                flex: 1 1 auto;
                min-width: 0;
                font-size: var(--text-xl);
                font-weight: var(--font-bold);
                line-height: var(--leading-tight);
                color: var(--text-primary);
            }
            .summary-title-icon {
                width: 20px;
                height: 20px;
                flex-shrink: 0;
                background: var(--accent);
                -webkit-mask: var(--networkle-summary-spark-mask) center / contain no-repeat;
                mask: var(--networkle-summary-spark-mask) center / contain no-repeat;
            }
            .summary-refresh-btn {
                width: var(--control-min-tap-target);
                height: var(--control-min-tap-target);
                border-radius: var(--radius-full);
                border: none;
                background: transparent;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                cursor: pointer;
                padding: 0;
                flex-shrink: 0;
            }
            .summary-refresh-btn:disabled { opacity: 0.45; cursor: not-allowed; }
            .summary-refresh-icon {
                width: 18px;
                height: 18px;
                display: block;
                background: var(--accent);
                -webkit-mask: var(--networkle-summary-refresh-mask) center / contain no-repeat;
                mask: var(--networkle-summary-refresh-mask) center / contain no-repeat;
            }
            .summary-refresh-icon.spinning {
                animation: summary-spin 0.9s linear infinite;
                transform-origin: center;
            }
            @keyframes summary-spin { from { transform: rotate(0); } to { transform: rotate(360deg); } }

            .summary-meta {
                color: var(--text-secondary);
                font-size: 12px;
                line-height: 15px;
                margin-bottom: var(--space-4);
            }
            .summary-text {
                color: var(--text-primary);
                font-size: 16px;
                line-height: 1.65;
                margin: 0;
                overflow-wrap: anywhere;
            }
            .summary-inline-entity {
                display: inline;
                border: 0;
                background: transparent;
                color: var(--selection-text);
                font: inherit;
                padding: 0;
                cursor: pointer;
                text-decoration: none;
            }
            .summary-inline-entity:hover {
                text-decoration: underline;
                text-underline-offset: 0.12em;
            }
            .summary-tags {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                margin-top: var(--space-3);
                max-height: 176px;
                overflow-y: auto;
                overflow-x: hidden;
                padding-right: var(--space-1);
                flex: 0 0 auto;
                overscroll-behavior: contain;
            }
            .summary-chip {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-xs);
                border-radius: var(--radius-full);
                padding: 7px 14px;
                background: var(--networkle-summary-chip-blue-bg);
                color: var(--text-primary);
                border: none;
                font-weight: var(--font-medium);
                max-width: 100%;
            }
            .summary-chip.cyan { background: var(--networkle-summary-chip-cyan-bg); }
            .summary-chip.orange { background: var(--networkle-summary-chip-orange-bg); }
            .summary-chip.rose { background: var(--networkle-summary-chip-rose-bg); }
            .summary-chip--clickable { cursor: pointer; font-family: inherit; min-height: 48px; }
            .summary-chip--clickable:hover { filter: brightness(1.12); }

            platform-empty-state { min-height: 200px; }

            .summary-tags[hidden] { display: none; }
            .active-tag { overflow-wrap: anywhere; }
            .active-tag platform-button { max-width: 100%; }
            .summary-meta:last-child { margin-bottom: 0; }
            .context-rail > summary {
                display: none;
                align-items: center;
                gap: var(--space-2);
                min-height: 48px;
                color: var(--accent);
            }
            .load-more { display: flex; justify-content: center; padding: var(--space-4); }
            @media (max-width: 767px) {
                .layout {
                    display: flex;
                    flex-direction: column;
                    gap: var(--space-1);
                    padding-inline: var(--platform-mobile-sticky-header-padding-left) var(--platform-mobile-sticky-header-padding-right);
                    padding-bottom: max(var(--space-2), var(--platform-safe-bottom));
                }
                .main-column { flex: 1; }
                .cards-scroll { scrollbar-gutter: auto; }
                .context-rail { order: -1; max-height: 40dvh; flex-shrink: 0; }
                .summary-title { display: none; }
                .summary-panel {
                    display: grid;
                    grid-template-columns: minmax(0, 1fr) auto;
                    align-items: center;
                    padding: var(--space-3);
                }
                .summary-meta { grid-area: 1 / 1; margin: 0; }
                .summary-header { grid-area: 1 / 2; display: flex; margin: 0; }
                .summary-text, .summary-tags { grid-column: 1 / -1; }
                .context-rail > summary { display: flex; }
                .date-input { width: 100%; }
                .journal-actions { gap: var(--toolbar-action-gap); }
                .journal-filters { margin-bottom: var(--space-1); }
                .day-heading { padding-inline: 0; }
                .note-card { padding: var(--space-3) 0; gap: var(--space-1); }
                .journal-day { margin-block-end: var(--space-3); }
            }
        `,
    ];

    private _dailyNotesUi: ControllerFor<'networkle/daily_notes_ui'>;
    private _noteCompose: ControllerFor<'networkle/note_compose'>;
    private readonly changes = new ChangedEntries(this);
    private _notes: CursorListController;
    private _latestRange: OpController;
    private _dailySummary: OpController;
    private _periodSummary: OpController;
    private _dailySummaryStart: OpController;
    private _periodSummaryStart: OpController;
    private _analyze: OpController;
    private _cardsBulk: OpController;
    private _tasks: ResourceController;
    private _entityTypes: ResourceController;
    private _routeKeySel: SelectController<string | null>;
    private _debounceTimer: ReturnType<typeof setTimeout> | null;
    private _openResultFor: string | null = null;
    private _latestRangeBootstrapped: boolean;
    private _feedGeneration = 0;
    private readonly _draftKey = this.select(state => draftId(noteAuthor(state), selectNetworkleSidebarOrDefaultNamespace(state)));
    private _checkedDraft = '';
    private _hasDraft = false;
    private readonly _previews = new WeakMap<Record<string, unknown>, string>();

    constructor() {
        super();
        this._dailyNotesUi = this.useSlice('networkle/daily_notes_ui');
        this._noteCompose = this.useSlice('networkle/note_compose');
        this._query = '';
        this._searchMode = 'hybrid';
        this._noteEntitiesByNoteId = {};
        this._analyzeTasksByNoteId = {};
        this._creatingNote = false;
        this._isMobile = typeof window !== 'undefined' && window.innerWidth <= 767;

        this._notes = this.useCursorList('networkle/notes_list');
        this._latestRange = this.useOp('networkle/note_latest_range');
        this._dailySummary = this.useOp('networkle/daily_summary');
        this._periodSummary = this.useOp('networkle/period_summary');
        this._dailySummaryStart = this.useOp('networkle/task_daily_summary_start');
        this._periodSummaryStart = this.useOp('networkle/task_period_summary_start');
        this._analyze = this.useOp('networkle/note_analyze_start');
        this._cardsBulk = this.useOp('networkle/entity_cards_bulk');
        this._tasks = this.useResource('networkle/tasks');
        this._entityTypes = this.useResource(ENTITY_TYPES_RESOURCE, { autoload: false });

        this._routeKeySel = this.select((state) => state.router.routeKey);

        this._debounceTimer = null;
        this._latestRangeBootstrapped = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
            const mql = window.matchMedia('(max-width: 767px)');
            this.useDomEvent(mql, 'change', (e: MediaQueryListEvent) => {
                this._isMobile = e.matches;
            });
            this._isMobile = mql.matches;
        }

        this._checkedDraft = '';
        this.useDomEvent<KeyboardEvent>(document, 'keydown', event => this._journalShortcut(event));
        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => {
            this._feedGeneration++;
            this._latestRangeBootstrapped = false;
            this._openResultFor = null;
            this._query = '';
            if (this._debounceTimer) clearTimeout(this._debounceTimer);
            this._noteEntitiesByNoteId = {};
            this._loadEntityTypesCatalog();
            this._bootstrapLatestNotesRange();
            this._loadAnalyzeTasks();
        });
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, () => {
            if (this._routeKeySel.value !== 'notes') {
                return;
            }
            this._reloadNotes();
        });
        this.useEvent(NETWORKLE_NOTE_UPDATED, (event: PlatformEvent) => this._onNoteWsUpdate(event.payload));

        this.useEvent(this._tasks.resource.events.LIST_LOADED, () => this._rebuildAnalyzeTaskMap());
        this.useEvent(NETWORKLE_TASK_UPDATED, () => this._rebuildAnalyzeTaskMap());

        const loadLinks = (event: PlatformEvent) => {
            if (event.meta?.causation_id !== this._notes.state.lastRequestId) return;
            if (this._openResultFor && event.meta.causation_id === this._openResultFor) {
                this._openResultFor = null;
                const first = this._loadedNotes()[0];
                if (first && this.renderRoot.querySelector('.search-box:focus-within')) {
                    this._openNote(first);
                    return;
                }
            }
            if (isPlainRecord(event.payload)) void this._loadCardsForVisibleNotes(recordRows(event.payload.items));
        };
        this.useEvent('networkle/notes_list/loaded', loadLinks);
        this.useEvent('networkle/notes_list/page_loaded', loadLinks);
        this.useEvent('networkle/note_latest_range/succeeded', (event: PlatformEvent) => this._onLatestRangeLoaded(event));

        this._loadEntityTypesCatalog();
        if (!this._restoreJournal()) this._bootstrapLatestNotesRange();
        this._loadAnalyzeTasks();
    }

    private _journalScope(): string {
        return JSON.stringify([this._draftKey.value, this._currentNamespace(), this._noteSubtypeFromLocationSearch()]);
    }

    private _restoreJournal(): boolean {
        const position = this._dailyNotesUi.value.position;
        if (!position) return false;
        this._dailyNotesUi.setPosition({ reset: true });
        if (!this._draftKey.value || position.scope !== this._journalScope() || this._notes.error) return false;
        const { q, search_mode } = this._notes.filters;
        this._query = typeof q === 'string' ? q : '';
        this._searchMode = typeof search_mode === 'string' ? search_mode : 'hybrid';
        this._latestRangeBootstrapped = true;
        this._reloadSummary();
        const generation = this._feedGeneration;
        void this._loadCardsForVisibleNotes(this._loadedNotes());
        void this.updateComplete.then(() => {
            if (!this.isConnected || generation !== this._feedGeneration) return;
            const list = this.renderRoot.querySelector<HTMLElement>('.cards-scroll');
            if (!list) return;
            list.scrollTop = position.scrollTop;
            const item = list.querySelector<HTMLButtonElement>(`.note-open[data-note-id="${CSS.escape(position.noteId)}"]`);
            if (item) {
                item.focus({ preventScroll: true });
                const row = item.getBoundingClientRect();
                const viewport = list.getBoundingClientRect();
                if (row.bottom > viewport.bottom || row.top < viewport.top) item.scrollIntoView({ block: 'nearest' });
            }
        });
        return true;
    }

    private _journalShortcut(event: KeyboardEvent): void {
        if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey || event.repeat) return;
        const path = event.composedPath();
        if (!path.includes(this) && path[0] !== document.body) return;
        if (path.some(node => node instanceof HTMLElement && (node.isContentEditable
            || node.matches('input, textarea, select, [role="textbox"], [role="dialog"], [role="menu"]')))) return;
        if (event.key === '/' && !event.ctrlKey && !event.metaKey) {
            event.preventDefault();
            this.renderRoot.querySelector<HTMLElement>('.search-box')?.focus();
        } else if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            this._onCreateNote();
        }
    }

    private _moveInJournal(event: KeyboardEvent): void {
        if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey || event.ctrlKey || event.metaKey) return;
        const field = this.renderRoot.querySelector<HTMLElement>('.search-box');
        if (event.key === 'Escape' && this._query && event.target === field) {
            event.preventDefault();
            event.stopPropagation();
            this._setSearchQuery('');
            return;
        }
        if (event.key === 'Enter' && event.target === field && this._query.trim()) {
            event.preventDefault();
            if (event.repeat) return;
            if (this._debounceTimer || this._notes.error) this._reloadNotes();
            if (this._notes.filters.q !== this._query.trim()) return;
            if (this._notes.loading) this._openResultFor = this._notes.state.lastRequestId;
            else {
                const first = this._loadedNotes()[0];
                if (first) this._openNote(first);
            }
            return;
        }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        if (this._debounceTimer) return;
        const items = [...this.renderRoot.querySelectorAll<HTMLElement>('.note-open')];
        const from = items.findIndex(item => item === event.target);
        if (from < 0 && event.target !== field) return;
        const to = from + (event.key === 'ArrowDown' ? 1 : -1);
        const next = to === -1 ? field : items[to];
        if (!next) return;
        event.preventDefault();
        next.focus();
    }

    override disconnectedCallback(): void {
        this._feedGeneration++;
        this._openResultFor = null;
        if (this._debounceTimer) {
            clearTimeout(this._debounceTimer);
            this._debounceTimer = null;
        }
        this._creatingNote = false;
        super.disconnectedCallback();
    }

    _currentNamespace() {
        return this._networkleNamespaceSel.value;
    }

    _noteSubtypeFromLocationSearch() {
        if (typeof window === 'undefined') {
            return '';
        }
        const sp = new URLSearchParams(window.location.search);
        const et = sp.get('entity_type');
        const es = sp.get('entity_subtype');
        if (es === null || es.length === 0) {
            return '';
        }
        if (et !== null && et.length > 0 && et !== 'note') {
            return '';
        }
        return es;
    }

    _range(): { from: string; to: string } {
        const v = this._dailyNotesUi.value;
        if (!v) {
            throw new Error('NetworkleDailyNotesPage: daily_notes_ui slice value missing');
        }
        return v.range;
    }

    _isPeriod() { return this._range().from !== this._range().to; }

    _bootstrapLatestNotesRange() {
        const payload: Record<string, unknown> = { entity_type: 'note', limit: 50 };
        const ns = this._currentNamespace();
        if (typeof ns === 'string' && ns.length > 0) payload.namespace = ns;
        const sub = this._noteSubtypeFromLocationSearch();
        if (sub.length > 0) {
            payload.entity_subtype = sub;
        }
        this._latestRange.run(payload);
    }

    _onLatestRangeLoaded(event: PlatformEvent): void {
        if (this._latestRangeBootstrapped) return;
        const causationId = event.meta && typeof event.meta.causation_id === 'string' ? event.meta.causation_id : null;
        if (causationId === null || causationId.length === 0) {
            throw new Error('networkle/note_latest_range/succeeded: causation_id required');
        }
        const expectedId = this._latestRange.lastRequestId;
        if (typeof expectedId !== 'string' || expectedId.length === 0) {
            throw new Error('networkle/note_latest_range/succeeded: slice lastRequestId missing');
        }
        if (causationId !== expectedId) return;
        const payloadRecord = isPlainRecord(event.payload) ? event.payload : null;
        const result = payloadRecord !== null && isPlainRecord(payloadRecord.result) ? payloadRecord.result : null;
        const items = recordRows(result === null ? undefined : result.items);
        const today = calendarToday();
        let from = today.toString();
        for (const item of items) {
            if (item.note_date == null) continue;
            if (!isCalendarDay(item.note_date)) throw new Error('daily notes: invalid note_date');
            if (item.note_date < from) from = item.note_date;
        }
        this._latestRangeBootstrapped = true;
        this._dailyNotesUi.setRange({ from, to: today.add({ days: 1 }).toString() });
        this._reloadNotes();
        this._reloadSummary();
    }

    _reloadNotes(tag = this._activeTag()) {
        this._openResultFor = null;
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        this._debounceTimer = null;
        const query = this._query.trim();
        const filters: Record<string, unknown> = query
            ? { q: query, search_mode: this._searchMode }
            : { date_from: this._range().from, date_to: this._range().to };
        if (tag) filters.tags = [tag];
        const ns = this._currentNamespace();
        if (typeof ns === 'string' && ns.length > 0) filters.namespace = ns;
        const sub = this._noteSubtypeFromLocationSearch();
        if (sub.length > 0) {
            filters.entity_subtype = sub;
        }
        this._feedGeneration++;
        this._noteEntitiesByNoteId = {};
        this._notes.load(filters);
    }

    _loadAnalyzeTasks() {
        const payload: Record<string, unknown> = {
            limit: 200,
            offset: 0,
            task_type: 'note_analyze',
        };
        const ns = this._currentNamespace();
        if (typeof ns === 'string' && ns.length > 0) {
            payload.namespace = ns;
        }
        this._tasks.load(payload);
    }

    _rebuildAnalyzeTaskMap(): void {
        const byNoteId: Record<string, Record<string, unknown>> = {};
        for (const task of this._tasks.items) {
            if (!isPlainRecord(task)) {
                throw new Error('daily notes: analyze task must be an object');
            }
            if (typeof task.status !== 'string' || !ACTIVE_ANALYZE_TASK_STATUSES.has(task.status)) {
                continue;
            }
            const data = isPlainRecord(task.payload) ? task.payload : null;
            const noteId = data !== null && typeof data.note_id === 'string' ? data.note_id : '';
            if (noteId.length === 0) {
                continue;
            }
            byNoteId[noteId] = task;
        }
        this._analyzeTasksByNoteId = byNoteId;
    }

    _reloadSummary(options?: { force_rebuild?: boolean }): void {
        const force_rebuild = options && options.force_rebuild === true;
        const ns = this._currentNamespace();
        const payload: Record<string, unknown> = this._isPeriod()
            ? { date_from: this._range().from, date_to: this._range().to, force_rebuild }
            : { date: this._range().from, force_rebuild };
        if (typeof ns === 'string' && ns.length > 0) {
            payload.namespace = ns;
        }
        if (this._isPeriod()) {
            this._periodSummary.run(payload);
        } else {
            this._dailySummary.run(payload);
        }
    }

    _onNoteWsUpdate(payload: unknown): void {
        if (!isPlainRecord(payload)) return;
        if (typeof payload.note_id !== 'string' || payload.note_id.trim().length === 0) return;
        const ns = this._currentNamespace();
        const payloadNs = payload.namespace === null || payload.namespace === undefined
            ? null
            : (typeof payload.namespace === 'string' && payload.namespace.length > 0 ? payload.namespace : null);
        if (ns !== payloadNs) return;
        if (typeof payload.note_date !== 'string') return;
        const mf = payload.markdown_format;
        if (isPlainRecord(mf) && (mf.phase === 'partial' || mf.phase === 'started')) {
            return;
        }
        if (!this._query.trim() && (payload.note_date < this._range().from || payload.note_date > this._range().to)) return;
        // Лента notes_list мержится в extraReducer; summary — networkle/daily_summary/updated;
        // analyze map — networkle/task/updated / LIST_LOADED. Здесь только invalidate card cache.
        const next = { ...this._noteEntitiesByNoteId };
        delete next[payload.note_id.trim()];
        this._noteEntitiesByNoteId = next;
        const changed = this._loadedNotes().find(note => note.entity_id === payload.note_id);
        if (changed) void this._loadCardsForVisibleNotes([changed]);
    }

    _onSearchInput(event: CustomEvent<{ value: string }>) {
        this._setSearchQuery(event.detail.value);
    }

    _setSearchQuery(value: string) {
        this._openResultFor = null;
        this._query = value;
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        if (!value.trim()) {
            this._reloadNotes();
            return;
        }
        this._debounceTimer = setTimeout(() => this._reloadNotes(), 300);
    }

    _onSearchModeChange(mode: string): void {
        if (mode === this._searchMode) return;
        this._searchMode = mode;
        if (this._query.trim()) this._reloadNotes();
    }

    private _resetJournalSearch(): void {
        this._query = '';
        this._searchMode = 'hybrid';
        this._reloadNotes('');
    }

    _setTag(tag: string) {
        this._reloadNotes(tag === this._activeTag() ? '' : tag);
    }

    _activeTag(): string {
        const { namespace, tags } = this._notes.filters;
        if (namespace && namespace !== this._currentNamespace()) return '';
        return Array.isArray(tags) && typeof tags[0] === 'string' ? tags[0] : '';
    }

    _onDateRangeChange(event: CustomEvent) {
        const detail = event.detail;
        if (!detail || detail.selection !== 'range') {
            throw new Error('platform-date-picker must use selection=range');
        }
        const v = detail.value;
        if (!isPlainRecord(v) || !isCalendarDay(v.start) || !isCalendarDay(v.end)) {
            throw new Error('platform-date-picker returned invalid range value');
        }
        this._latestRangeBootstrapped = true;
        this._dailyNotesUi.setRange({ from: v.start, to: v.end });
        const bar = this.renderRoot.querySelector('platform-filter-bar');
        if (bar instanceof PlatformFilterBar) bar.collapse();
        this._reloadNotes();
        this._reloadSummary();
    }

    _onCreateNote() {
        if (this._creatingNote) {
            return;
        }
        this._creatingNote = true;
        this.navigate('note', { itemId: 'new' });
    }

    /**
     * @param {CustomEvent<{ text: string, provider: string }>} event
     */
    _onVoiceTranscribed(event: CustomEvent) {
        const detail = event && event.detail;
        if (!detail || typeof detail.text !== 'string' || detail.text.trim().length === 0) {
            this.toast('toast.note.voice_empty', { type: 'warning' });
            return;
        }
        this._startNote('', detail.text.trim());
    }

    private _startNote(title: string, description: string): void {
        if (this._creatingNote) return;
        this._noteCompose.setSeed({ draftId: this._draftKey.value, title, description });
        this._onCreateNote();
    }

    _onAnalyzeNote(note: Record<string, unknown>): void {
        if (!note || typeof note.entity_id !== 'string') {
            throw new Error('Note entity_id required for analysis');
        }
        if (!analysisFailureCode(note) && !this._hasAnalysisDraft(note) && !this._hasAnalysisApplied(note) && !this._isAnalyzingNote(note)) {
            this._analyze.run({ note_id: note.entity_id });
        }
        this.openModal('networkle.ai_analysis', { noteId: note.entity_id });
    }

    _onRefreshSummary() {
        this._reloadSummary({ force_rebuild: true });
    }

    async _loadCardsForVisibleNotes(notes: readonly Record<string, unknown>[]): Promise<void> {
        const ids = notes.map(note => note.entity_id)
            .filter((id): id is string => typeof id === 'string' && id.length > 0 && !Object.hasOwn(this._noteEntitiesByNoteId, id));
        if (!ids.length) return;
        // Pages may resolve out of order. Only merge the links of the active query.
        const generation = this._feedGeneration;
        const cards = await this._cardsBulk.run({ entity_ids: ids });
        if (generation !== this._feedGeneration || cards === null) return;
        if (!isPlainRecord(cards)) throw new Error('daily notes: cards bulk result must be an object');
        const next = { ...this._noteEntitiesByNoteId };
        for (const id of ids) {
            const card = cards[id];
            if (isPlainRecord(card)) next[id] = recordRows(card.related_entities, 'related entity');
        }
        this._noteEntitiesByNoteId = next;
    }

    _hasAnalysisDraft(note: Record<string, unknown>) {
        const attrs = noteAttributes(note);
        if (attrs === null) return false;
        const draft = attrs.ai_analysis_draft;
        return isPlainRecord(draft) && typeof draft.draft_version === 'number';
    }

    _hasAnalysisApplied(note: Record<string, unknown>) {
        const attrs = noteAttributes(note);
        if (attrs === null) return false;
        return typeof attrs.ai_analysis_applied_at === 'string'
            && attrs.ai_analysis_applied_at.length > 0
            && !this._hasAnalysisDraft(note);
    }

    _isAnalyzingNote(note: Record<string, unknown>) {
        if (!note || typeof note.entity_id !== 'string') {
            return false;
        }
        const analyzed = this._analyze.state.lastRequest?.payload;
        if (this._analyze.busy
            && isPlainRecord(analyzed)
            && analyzed.note_id === note.entity_id) {
            return true;
        }
        return this._analyzeTaskForNote(note.entity_id) !== null;
    }

    _analyzeTaskForNote(noteId: unknown): Record<string, unknown> | null {
        if (typeof noteId !== 'string' || noteId.length === 0) {
            return null;
        }
        const task = this._analyzeTasksByNoteId[noteId];
        return task === undefined ? null : task;
    }

    _loadedNotes(): readonly Record<string, unknown>[] {
        return recordRows(this._notes.items);
    }

    _summaryResult(): Record<string, unknown> | null {
        const value = this._isPeriod() ? this._periodSummary.lastResult : this._dailySummary.lastResult;
        if (value === null || value === undefined) return null;
        if (!isPlainRecord(value)) throw new Error('daily notes: summary must be an object');
        return value;
    }

    _summaryBusy() {
        if (this._isPeriod()) {
            return this._periodSummary.busy || this._periodSummaryStart.busy;
        }
        return this._dailySummary.busy || this._dailySummaryStart.busy;
    }

    _summaryEntities() {
        const r = this._summaryResult();
        if (r === null) return [];
        const entities = r.entities;
        if (!Array.isArray(entities)) return [];
        return entities.filter((entity) => typeof entity === 'string' && entity.trim().length > 0);
    }

    _summaryEntityLinks() {
        const r = this._summaryResult();
        if (r === null) return [];
        const links = r.entity_links;
        if (!Array.isArray(links)) return [];
        return links.filter((item) => (
            item
            && typeof item === 'object'
            && typeof item.entity_id === 'string'
            && item.entity_id.length > 0
            && typeof item.name === 'string'
            && item.name.length > 0
        ));
    }

    _summaryText() {
        const r = this._summaryResult();
        return r && typeof r.summary === 'string' ? r.summary : '';
    }

    _summaryGeneratedAt() {
        const r = this._summaryResult();
        if (!r) return '';
        const raw = typeof r.generated_at === 'string' && r.generated_at.length > 0 ? r.generated_at : null;
        if (!raw) return '';
        return formatPlatformTime(raw, this.platformLocale);
    }

    _summaryRevalidating() {
        const r = this._summaryResult();
        return r && r.revalidating === true;
    }

    _summaryPanelTitle() {
        if (this._isPeriod()) {
            return this.t('daily_notes_page.summary_panel_title_period');
        }
        return this.t('daily_notes_page.summary_panel_title_daily');
    }

    _summaryMetaLine() {
        if (this._summaryBusy()) return this.t('daily_notes_page.summary_generating');
        if (this._summaryRevalidating()) {
            const at = this._summaryGeneratedAt();
            return at
                ? this.t('daily_notes_page.summary_revalidating_last', { time: at })
                : this.t('daily_notes_page.summary_revalidating');
        }
        const at = this._summaryGeneratedAt();
        return at
            ? this.t('daily_notes_page.summary_generated_at', { time: at })
            : this.t('daily_notes_page.summary_none');
    }

    _buildEntityLookupMap() {
        const map = new Map<string, Record<string, unknown>>();
        for (const entity of this._summaryEntityLinks()) {
            const key = normalizeSummaryEntityLabelKey(entity.name);
            if (!key || map.has(key)) continue;
            map.set(key, entity);
        }
        const noteMap = buildSummaryEntityLookupFromNoteBuckets(this._noteEntitiesByNoteId);
        for (const [key, entity] of noteMap.entries()) {
            if (!map.has(key)) map.set(key, entity);
        }
        return map;
    }

    _entityTypeItems(): Record<string, unknown>[] {
        const ctrl = this._entityTypes;
        if (!ctrl || ctrl.items === undefined || !Array.isArray(ctrl.items)) {
            return [];
        }
        return recordRows(ctrl.items, 'entity type');
    }

    _loadEntityTypesCatalog() {
        const ns = this._currentNamespace();
        const payload: Record<string, unknown> = { limit: 200, offset: 0 };
        if (typeof ns === 'string' && ns.length > 0) {
            payload.namespace = ns;
        }
        this._entityTypes.load(payload);
    }

    _getEntityTagIcon(entity: Record<string, unknown>): string {
        return entityDisplayIconName(entity, this._entityTypeItems());
    }

    _getNoteSubtypeIcon(note: Record<string, unknown>) {
        const sub = typeof note.entity_subtype === 'string' ? note.entity_subtype.trim() : '';
        if (sub.length === 0) return 'doc-detail';
        return noteSubtypeIcon(sub);
    }

    _notePreview(note: Record<string, unknown>): string {
        const previous = this._previews.get(note);
        if (previous !== undefined) return previous;
        const attrs = noteAttributes(note);
        const draft = isPlainRecord(attrs?.ai_analysis_draft) ? attrs.ai_analysis_draft : null;
        const draftNote = isPlainRecord(draft?.note) ? draft.note : null;
        for (const raw of [note.description, attrs?.ai_summary, attrs?.ai_summary_snippet, draftNote?.description]) {
            if (typeof raw !== 'string' || !raw.trim()) continue;
            const source = stripOuterMarkdownCodeFence(raw).replace(SUMMARY_ENTITY_TOKEN_RE, '$1').trim();
            // The journal only shows a few lines, even for imported documents.
            const markup = markdownToHtml(source.slice(0, 1200).replace(/<br\s*\/?>/gi, ' ')).replace(/<br\s*\/?>/gi, ' ');
            const text = htmlToPlainText(markup).replace(/\s+/g, ' ').trim();
            if (text && text !== note.name) {
                const preview = this._truncate(text, 260);
                this._previews.set(note, preview);
                return preview;
            }
        }
        return '';
    }

    _truncate(text: unknown, maxLength: number): string {
        const s = typeof text === 'string' ? text.trim() : '';
        if (s.length <= maxLength) return s;
        return `${s.slice(0, maxLength).trimEnd()}...`;
    }

    _renderNoteCardPreview(text: string, error: string) {
        const preview = text ? html`<p class="note-text">${text}</p>` : nothing;
        if (error) {
            const detail = this._truncate(error, 220);
            return html`
                ${preview}
                <div class="note-preview-error" role="status">
                    <platform-icon name="alert-triangle" size="18" aria-hidden="true"></platform-icon>
                    <span class="note-preview-error-title">${this.t('daily_notes_page.note_preview_analysis_failed_title')}</span>
                    <p class="note-preview-error-detail">${detail}</p>
                </div>
            `;
        }
        return preview;
    }

    _formatTime(dateString: unknown): string {
        if (typeof dateString !== 'string') return '';
        return formatPlatformTime(dateString, this.platformLocale);
    }

    _openNote(note: Record<string, unknown>) {
        if (!note || typeof note.entity_id !== 'string' || note.entity_id.length === 0) {
            throw new Error('NetworkleDailyNotesPage._openNote: note.entity_id required');
        }
        const list = this.renderRoot.querySelector<HTMLElement>('.cards-scroll');
        if (list) this._dailyNotesUi.setPosition({
            scope: this._journalScope(), noteId: note.entity_id, scrollTop: list.scrollTop,
        });
        this.navigate('note', { itemId: note.entity_id });
    }

    _openEntity(entity: Record<string, unknown> | null, event?: Event): void {
        if (event) event.stopPropagation();
        if (!entity || typeof entity.entity_id !== 'string' || entity.entity_id.length === 0) {
            throw new Error('NetworkleDailyNotesPage._openEntity: entity.entity_id required');
        }
        this.navigate(recordRoute(entity.entity_type), { itemId: entity.entity_id });
    }

    _openEntityId(entityId: unknown, event?: Event): void {
        if (event) event.stopPropagation();
        if (typeof entityId !== 'string' || entityId.length === 0) {
            throw new Error('NetworkleDailyNotesPage._openEntityId: entityId required');
        }
        this.navigate('entity', { itemId: entityId });
    }

    _renderSummaryText(summaryText: unknown): unknown {
        if (typeof summaryText !== 'string' || summaryText.length === 0) return '';
        const parts: unknown[] = [];
        let lastIndex = 0;
        const re = new RegExp(SUMMARY_ENTITY_TOKEN_RE.source, 'gi');
        let match: RegExpExecArray | null;
        while ((match = re.exec(summaryText)) !== null) {
            const rawLabel = match[1];
            const entityId = match[2];
            if (rawLabel === undefined || entityId === undefined) {
                throw new Error('NetworkleDailyNotesPage: entity token is incomplete');
            }
            if (match.index > lastIndex) {
                parts.push(summaryText.slice(lastIndex, match.index));
            }
            const label = rawLabel.startsWith('@') ? rawLabel : `@${rawLabel}`;
            parts.push(html`
                <button
                    class="summary-inline-entity"
                    type="button"
                    @click=${(e: Event) => this._openEntityId(entityId, e)}
                >${label}</button>
            `);
            lastIndex = match.index + match[0].length;
        }
        if (lastIndex < summaryText.length) {
            parts.push(summaryText.slice(lastIndex));
        }
        return parts;
    }

    _renderSummary() {
        const tags = this._summaryEntities();
        const lookup = this._buildEntityLookupMap();
        const summaryText = this._summaryText();
        const range = this._range();
        const day = (date: string) => formatPlatformDate(date, this.platformLocale, { day: 'numeric', month: 'short' });
        const period = this._isPeriod() ? `${day(range.from)} – ${day(range.to)}` : day(range.from);
        const busy = this._summaryBusy();
        return html`
            <div class="summary-header">
                <h3 class="summary-title">
                    <span class="summary-title-icon" aria-hidden="true"></span>
                    <span class="summary-title-text">${this._summaryPanelTitle()}</span>
                </h3>
                <platform-price-chip action="summary"></platform-price-chip>
                <button
                    class="summary-refresh-btn"
                    type="button"
                    title=${this.t('daily_notes_page.summary_rebuild_tooltip')}
                    ?disabled=${busy}
                    @click=${this._onRefreshSummary}
                >
                    <span
                        class="summary-refresh-icon ${busy ? 'spinning' : ''}"
                        aria-hidden="true"
                    ></span>
                </button>
            </div>
            <div class="summary-meta">
                ${this._query.trim() || this._activeTag() || this._isMobile ? html`${period} · ` : nothing}${this._summaryMetaLine()}
            </div>
            ${summaryText ? html`<p class="summary-text">${this._renderSummaryText(summaryText)}</p>` : nothing}
            <div class="summary-tags" ?hidden=${tags.length === 0}>
                ${tags.map((tag, i) => {
                    const tone = SUMMARY_CHIP_TONES[i % SUMMARY_CHIP_TONES.length];
                    const resolved = resolveSummaryChipEntity(tag, lookup);
                    const chipIcon = resolved
                        ? entityDisplayIconName(resolved, this._entityTypeItems())
                        : summaryChipUnresolvedIconName();
                    if (resolved) {
                        return html`
                            <button
                                class="summary-chip summary-chip--clickable ${tone}"
                                type="button"
                                title=${this.t('daily_notes_page.summary_entity_open')}
                                @click=${(e: Event) => this._openEntity(resolved, e)}
                            >
                                <platform-icon name=${chipIcon} size="14"></platform-icon>${tag}
                            </button>
                        `;
                    }
                    return html`
                        <span class="summary-chip ${tone}">
                            <platform-icon name=${chipIcon} size="14"></platform-icon>${tag}
                        </span>
                    `;
                })}
            </div>
        `;
    }

    _renderNoteCard(note: Record<string, unknown>) {
        const noteId = note.entity_id;
        if (typeof noteId !== 'string' || noteId.length === 0) {
            throw new Error('daily notes: note.entity_id required');
        }
        const stored = this._noteEntitiesByNoteId[noteId];
        const {primary: related} = splitAssistantJournal(Array.isArray(stored) ? stored : [], entity => entity);
        const isAnalyzing = this._isAnalyzingNote(note);
        const analyzeTask = this._analyzeTaskForNote(note.entity_id);
        const draft = this._hasAnalysisDraft(note);
        const applied = this._hasAnalysisApplied(note);
        const error = isAnalyzing ? '' : lastAnalysisError(note, key => this.t(key));
        const analysisFailed = error.length > 0;
        const analyzeBtnModifier = analysisFailed ? 'analysis-failed' : draft ? 'has-draft' : applied ? 'has-applied' : '';
        const analyzeTitle = analysisFailed
            ? this.t(analysisFailureCode(note) ? 'note_view.analysis_adjust' : 'daily_notes_page.analysis_tooltip_after_error')
            : draft
                ? this.t('daily_notes_page.analysis_open_draft')
                : applied
                    ? this.t('daily_notes_page.analysis_view_applied')
                    : this.t('daily_notes_page.analysis_run');
        const authorId = typeof note.user_id === 'string' && note.user_id.length > 0 ? note.user_id : '';
        const member = authorId ? related.find(entity => entity.entity_type === 'member'
            && isPlainRecord(entity.attributes) && entity.attributes.platform_user_id === authorId) : undefined;
        const time = this._formatTime(note.created_at);
        const tags = this._noteTags(note);
        const files = Array.isArray(note.attachment_ids) ? note.attachment_ids.length : 0;
        const preview = this._notePreview(note);
        const untitled = !note.name || note.name === this.t('note_page.untitled');
        const lead = untitled && typeof note.description === 'string' && note.description.trim()
            ? preview.match(/^.{1,95}?[.!?…](?=\s|$)/u)?.[0] ?? preview
            : '';
        const date = this._notes.filters.q ? this._dayLabel(this._noteDay(note)) : '';
        const showPrice = !draft && !applied && !isAnalyzing && !analysisFailed;
        return html`
            <article ?data-remote-change=${this.changes.has(noteId)} class=${date ? 'note-card search-match' : 'note-card'}>
                <div class="published-at">
                    <platform-icon name=${this._getNoteSubtypeIcon(note)} size="16"></platform-icon>
                    ${date || time}
                    ${date && typeof note.score === 'number' ? html`
                        <span class="match-score">${this.t(`entities.search_modes.${this._searchMode}`)} · ${Math.round(note.score * 100)}%</span>
                    ` : nothing}
                </div>
                <div class="note-copy">
                    <h3 class="note-title">
                        <button class="note-open" data-note-id=${noteId} type="button" @click=${() => this._openNote(note)}>
                            ${lead ? html`<span class="note-lead">${lead}</span>` : note.name || this.t('note_page.untitled')}
                        </button>
                    </h3>
                    ${this._renderNoteCardPreview(preview.slice(lead.length).trimStart(), error)}
                    ${isAnalyzing ? renderAnalysisProgress(analyzeTask, key => this.t(key)) : renderAnalysisNotice(note, key => this.t(key), true)}
                    ${authorId || files || tags.length || related.length ? html`
                        <div class="note-links">
                            ${files ? html`<span class="file-count" role="img"
                                aria-label=${`${this.t('entity_modal.section_attachments')} · ${files}`}>
                                <platform-icon name="paperclip" size="16" aria-hidden="true"></platform-icon>${files}
                            </span>` : nothing}
                            ${authorId ? html`
                                <span class="note-author">
                                    <platform-user-chip user-id=${authorId} size="sm"></platform-user-chip>
                                    ${member ? html`
                                        <platform-button variant="ghost" icon-only icon="user-shield"
                                            aria-label=${`${this.t('daily_notes_page.summary_entity_open')} · ${member.name}`}
                                            @click=${() => this._openEntity(member)}>
                                        </platform-button>
                                    ` : nothing}
                                </span>
                            ` : nothing}
                            ${tags.map(tag => html`
                                <button type="button" class="note-tag" aria-pressed=${String(this._activeTag() === tag)}
                                    @click=${() => this._setTag(tag)}>#${tag}</button>
                            `)}
                            ${related.map(entity => entity === member ? nothing : html`
                                <button class="note-tag entity-link" type="button" @click=${() => this._openEntity(entity)}>
                                    <platform-icon name=${this._getEntityTagIcon(entity)} size="14"></platform-icon>
                                    ${entity.name}
                                </button>
                            `)}
                        </div>
                    ` : nothing}
                </div>
                <div class="analysis-controls ${showPrice ? 'price-action' : ''}">
                    <button class="analyze-btn ${analyzeBtnModifier}" type="button"
                        ?disabled=${isAnalyzing} @click=${() => this._onAnalyzeNote(note)}
                        aria-label=${analyzeTitle} title=${analyzeTitle}>
                        ${isAnalyzing ? html`<platform-spinner size="18"></platform-spinner>`
                            : html`<platform-icon name="ai" size="18" ?colored=${!analysisFailed}></platform-icon>`}
                    </button>
                    ${showPrice
                        ? html`<platform-price-chip action="analysis" ?with-attachments=${files > 0} compact></platform-price-chip>` : nothing}
                </div>
            </article>
        `;
    }

    _noteTags(note: Record<string, unknown>): string[] {
        return Array.isArray(note.tags)
            ? [...new Set(note.tags.filter((tag): tag is string => typeof tag === 'string' && tag.length > 0))]
            : [];
    }

    _renderTagIndex(notes: readonly Record<string, unknown>[]) {
        if (this._isMobile || this._activeTag() || notes.length < 2) return nothing;
        const counts = new Map<string, number>();
        for (const note of notes) {
            for (const tag of this._noteTags(note)) {
                const count = counts.get(tag);
                counts.set(tag, count === undefined ? 1 : count + 1);
            }
        }
        if (!counts.size) return nothing;
        const entries = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], this.platformLocale));
        return html`
            <section class="tag-index">
                <h3>${this.t('daily_notes_page.visible_tags')}</h3>
                ${entries.map(([tag, count]) => html`
                    <button class="note-tag" type="button" @click=${() => this._setTag(tag)}>
                        <span>#${tag}</span><span>${count}</span>
                    </button>
                `)}
            </section>
        `;
    }

    _noteDay(note: Record<string, unknown>): string {
        if (isCalendarDay(note.note_date)) return note.note_date;
        if (typeof note.created_at === 'string') return normalizeIsoDateForField(note.created_at);
        return '';
    }

    _dayLabel(day: string): string {
        if (!day) return this.t('daily_notes_page.undated');
        const today = calendarToday();
        if (day === today.toString()) return this.t('daily_notes_page.today');
        if (day === today.subtract({ days: 1 }).toString()) return this.t('daily_notes_page.yesterday');
        return formatPlatformDate(day, this.platformLocale, {
            weekday: 'short', day: 'numeric', month: 'long', year: 'numeric',
        });
    }

    _renderJournal(notes: readonly Record<string, unknown>[]) {
        // Keep server relevance order across days for text and semantic searches.
        if (this._notes.filters.q) return notes.map(note => this._renderNoteCard(note));
        const days = new Map<string, Record<string, unknown>[]>();
        for (const note of notes) {
            const day = this._noteDay(note);
            const group = days.get(day);
            if (group) group.push(note);
            else days.set(day, [note]);
        }
        const today = calendarToday();
        const relative = new Set([today.toString(), today.subtract({ days: 1 }).toString()]);
        return [...days.entries()].sort(([a], [b]) => b.localeCompare(a)).map(([day, group]) => html`
            <section class="journal-day">
                <h2 class="day-heading">
                    ${this._dayLabel(day)}<span class="day-count">${group.length}</span>
                    ${relative.has(day) ? html`
                        <time class="day-date" datetime=${day}>
                            ${formatPlatformDate(day, this.platformLocale, { day: 'numeric', month: 'long' })}
                        </time>
                    ` : nothing}
                </h2>
                ${group.map(note => this._renderNoteCard(note))}
            </section>
        `);
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this._checkedDraft === this._draftKey.value) return;
        this._checkedDraft = this._draftKey.value;
        const draft = readNoteDraft(this._checkedDraft);
        this._hasDraft = draft !== null && draft !== 'unavailable';
    }

    _renderPageHeader() {
        const create = this._creatingNote ? this.t('daily_notes_page.add_note_creating')
            : this._hasDraft ? this.t('daily_notes_page.resume') : this.t('daily_notes_page.add_note');
        return html`
            <page-header full-bleed toolbar title=${this.t('daily_notes_page.section_title')}>
                <div slot="actions" class="journal-actions">
                    ${this._isMobile ? nothing : html`
                        <platform-button toolbar density="compact" variant="ghost" icon-only aria-label=${this.t('sidebar.nav.settings')}
                            @click=${() => this.navigate('settings')}>
                            <platform-icon name="settings" size="18"></platform-icon>
                        </platform-button>
                    `}
                    <platform-button toolbar density="compact" variant="ghost" ?icon-only=${this._isMobile}
                        aria-label=${this.t('lara.assistant')} @click=${openNetworkleLaraAssistant}>
                        <platform-icon name="sparkle" size="18"></platform-icon>
                        ${this._isMobile ? nothing : this.t('lara.assistant')}
                    </platform-button>
                    <div class="toolbar-voice" title=${this.t('daily_notes_page.voice_tooltip')}>
                        <platform-voice-dictation @transcribed=${this._onVoiceTranscribed}></platform-voice-dictation>
                    </div>
                    <platform-button toolbar density="compact" class="cta-btn" ?icon-only=${this._isMobile}
                        aria-label=${create} aria-keyshortcuts="Control+Enter Meta+Enter" title=${`${create} · Ctrl / ⌘ + Enter`} ?loading=${this._creatingNote} @click=${this._onCreateNote}>
                        <platform-icon name=${this._hasDraft ? 'edit' : 'plus'} size="18"></platform-icon>
                        ${this._isMobile ? nothing : create}
                    </platform-button>
                </div>
            </page-header>
        `;
    }

    _renderFilters() {
        const tag = this._activeTag();
        const searching = Boolean(this._query.trim());
        const firstMatch = searching && this._notes.filters.q === this._query.trim()
            && !this._notes.loading && !this._notes.error && this._notes.items.length > 0;
        return html`
            <platform-filter-bar class="journal-filters" .activeCount=${Number(searching && this._searchMode !== 'hybrid')}>
                <platform-modal-search-field slot="search" class="search-box" layout="fill" aria-keyshortcuts="/"
                    .placeholder=${this.t('daily_notes_page.search_all')} .value=${this._query}
                    @change=${this._onSearchInput}
                    @focusout=${() => { this._openResultFor = null; }}
                >
                    <platform-price-chip slot="suffix" action="retrieval" compact
                        ?text-only=${this._searchMode === 'text'} .retrieval=${ENTITY_RETRIEVAL_STAGES}></platform-price-chip>
                    ${this._isMobile || (searching && !firstMatch) ? nothing : html`<kbd slot="suffix" aria-hidden="true">${searching ? '↵' : '/'}</kbd>`}
                </platform-modal-search-field>
                ${searching ? html`
                    <platform-segmented-control density="dense" ?full-width=${this._isMobile}
                        aria-label=${this.t('entity_filters.search_label')} .value=${this._searchMode}
                        .items=${SEARCH_MODES.map(value => ({ value, label: this.t(`entities.search_modes.${value}`) }))}
                        @change=${(event: CustomEvent<{ value: string }>) => this._onSearchModeChange(event.detail.value)}
                    ></platform-segmented-control>
                ` : html`
                    <platform-date-picker class="date-input" selection="range" value-format="iso" compact
                        aria-label=${this.t('daily_notes_page.mobile_header_date_range')}
                        .value=${{ start: this._range().from, end: this._range().to }}
                        @change=${this._onDateRangeChange}
                    ></platform-date-picker>
                `}
            </platform-filter-bar>
            ${tag ? html`
                <div class="active-tag">
                    <platform-button variant="secondary" @click=${() => this._setTag(tag)}
                        aria-label=${this.t('daily_notes_page.clear_tag', { tag })}>
                        #${tag}<platform-icon name="close" size="16"></platform-icon>
                    </platform-button>
                </div>
            ` : nothing}
        `;
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`[data-note-id="${CSS.escape(id)}"]`)
            ?.closest<HTMLElement>('.note-card'));
    }

    override render(): TemplateResult {
        const notes = this._latestRangeBootstrapped && !this._notes.loading ? this._loadedNotes() : [];
        const loading = this._latestRangeBootstrapped
            ? this._notes.loading || !this._notes.state.lastRequestId
            : !this._latestRange.error;
        const query = this._query.trim();
        const {primary, journal} = splitAssistantJournal(notes, note => note);
        const filtered = Boolean(query || this._activeTag());
        const offerTitle = query && !this._hasDraft && !this._debounceTimer && this._notes.filters.q === query;
        const error = this._latestRangeBootstrapped ? this._notes.error : this._latestRange.error;
        // A newly requested page is a new baseline. Only changes inside the loaded window are live.
        const request = this._notes.state.lastRequestId;
        if (!loading && !error && !this._notes.loadingMore && request) {
            this.changes.observe(JSON.stringify([this._journalScope(), request]), primary,
                note => String(note.entity_id),
                note => JSON.stringify([note.name, note.description, note.note_date, note.tags,
                    this._hasAnalysisDraft(note), this._hasAnalysisApplied(note)]));
        }
        return html`
            ${this._renderPageHeader()}
            <div class="layout">
                <section class="main-column" @keydown=${this._moveInJournal}>
                    ${this._renderFilters()}
                    ${this.changes.removalNotice(this.t('list_removed', null, 'platform'))}
                    <div class="cards-scroll" aria-busy=${String(loading)}>
                        ${error ? html`
                            <platform-empty-state icon="warning" title=${this.t('toast.notes_list.failed')} hint=${error}>
                                <platform-button @click=${() => this._latestRangeBootstrapped
                                    ? this._reloadNotes() : this._bootstrapLatestNotesRange()}>
                                    ${this.t('daily_notes_page.retry')}
                                </platform-button>
                            </platform-empty-state>
                        ` : loading ? html`
                            <platform-empty-state loading></platform-empty-state>
                        ` : !notes.length ? html`
                            <platform-empty-state icon="book-open"
                                title=${filtered
                                    ? this.t('daily_notes_page.empty_search') : this.t('daily_notes_page.empty_period')}
                                hint=${filtered
                                    ? this.t('daily_notes_page.empty_search_hints') : this.t('daily_notes_page.empty_period_hints')}>
                                ${filtered ? html`
                                    ${offerTitle ? html`
                                        <platform-button class="create-from-search" variant="primary"
                                            ?loading=${this._creatingNote} @click=${() => this._startNote(query, '')}>
                                            <platform-icon name="plus" size="16"></platform-icon>
                                            ${this.t('daily_notes_page.create_from_search')}
                                        </platform-button>
                                    ` : nothing}
                                    <platform-button class="reset-search" variant="secondary" @click=${this._resetJournalSearch}>
                                        ${this.t('entity_filters.reset')}
                                    </platform-button>
                                ` : nothing}
                            </platform-empty-state>
                        ` : query ? this._renderJournal(notes) : html`
                            ${this._renderJournal(primary)}
                            ${assistantJournal(this, journal.length, () => this._renderJournal(journal))}
                        `}
                        ${this._notes.hasMore && !error ? html`
                            <div class="load-more">
                                <platform-button variant="secondary" ?loading=${this._notes.loadingMore}
                                    ?disabled=${loading} @click=${() => this._notes.loadMore()}>
                                    ${this.t('daily_notes_page.more')}
                                </platform-button>
                            </div>
                        ` : nothing}
                    </div>
                </section>
                <details class="context-rail" ?open=${!this._isMobile}>
                    <summary><platform-icon name="sparkle" size="18"></platform-icon>${this._summaryPanelTitle()}</summary>
                    ${this._latestRangeBootstrapped ? html`<aside class="summary-panel">${this._renderSummary()}</aside>` : nothing}
                    ${error || loading ? nothing : this._renderTagIndex(notes)}
                </details>
            </div>
        `;
    }
}

customElements.define('networkle-daily-notes-page', NetworkleDailyNotesPage);
