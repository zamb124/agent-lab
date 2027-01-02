/**
 * Страница базы знаний — «лист бумаги» с редактором и боковой панелью.
 *
 * Правки уходят на сервер с задержкой: редактор шлёт событие на каждое
 * нажатие, а сохранять на каждый символ значит и грузить сеть, и плодить
 * версии. Индикатор состояния показывает, что происходит.
 *
 * Шапка с путём и действиями идёт по всей ширине рабочей области и липнет к
 * верху при прокрутке; колонка текста при этом остаётся по центру.
 *
 * Боковая панель (оглавление, ссылки, комментарии, история) по умолчанию
 * закрыта: ширина колонки текста важнее постоянно висящих списков. Открытое
 * состояние и выбранная вкладка запоминаются, как ширина дерева.
 */

import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles, inlineAlert } from '@platform/lib/styles/shared/records.styles.js';
import { MOBILE_SHELL_MQ } from '@platform/lib/utils/viewport-breakpoints.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { pageTitleTypography } from '@platform/lib/styles/shared/page-title.styles.js';
import '@platform/lib/components/platform-price-chip.js';
import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { before } from '@platform/lib/utils/instant.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { buildServiceEntryUrl } from '@platform/lib/utils/build-service-entry-url.js';
import { PLATFORM_SERVICES } from '@platform/lib/utils/platform-services-catalog.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { PlatformFilePickerModal } from '@platform/lib/components/platform-file-picker-modal.js';
import { buildWikiPageFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { buildPlatformFileDownloadUrl } from '@platform/lib/utils/platform-files-url.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-emoji-picker.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-menu.js';
import '@platform/lib/components/platform-popover.js';
import '@platform/lib/components/platform-rich-editor.js';
import '@platform/lib/components/platform-switch.js';
import '@platform/lib/components/platform-user-chip.js';
import { WIKI_PANEL_TABS } from '../components/wiki-page-panel.js';
import type { PropertyValues } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpControllerOf, ResourceControllerOf } from '@platform/lib/base/use-resource.js';
import type { PlatformFactoryRegistry } from '@platform/lib/events/factory-registry.js';
import type { ProseMirrorNode, WikiPage } from '@platform/lib/events/wire/wiki.gen.js';
import type { PlatformRichEditor } from '@platform/lib/components/platform-rich-editor.js';
import type { PopoverAnchor } from '@platform/lib/components/platform-popover.js';

function textOrEmpty(value: unknown): string {
    if (value === undefined || value === null) return '';
    return String(value);
}

function requireText(value: unknown, label: string): string {
    if (value === undefined || value === null || value === '') {
        throw new Error(`wiki-page-view: ${label} required`);
    }
    return String(value);
}

type WikiPageDoc = WikiPage;

interface WikiSearchHit {
    wiki_page_id?: string;
    title?: string;
    [key: string]: unknown;
}

function anyRecord(value: unknown): Record<string, unknown> | null {
    if (!isPlainRecord(value)) return null;
    const row: Record<string, unknown> = {};
    for (const [key, field] of Object.entries(value)) row[key] = field;
    return row;
}

function clickElement(event: Event): HTMLElement {
    const target = event.currentTarget;
    if (!(target instanceof HTMLElement)) {
        throw new Error('wiki-page-view: click target required');
    }
    return target;
}

function searchHits(value: unknown): WikiSearchHit[] {
    const result = anyRecord(value);
    if (result === null || !Array.isArray(result.items)) {
        throw new Error('wiki mention search: result.items required');
    }
    const hits: WikiSearchHit[] = [];
    for (const item of result.items) {
        if (!isPlainRecord(item)) {
            throw new Error('wiki mention search: hit must be an object');
        }
        const hit: WikiSearchHit = {};
        for (const [key, field] of Object.entries(item)) hit[key] = field;
        hits.push(hit);
    }
    return hits;
}

interface WikiFileItem {
    file_id?: unknown;
    original_name?: unknown;
    content_type?: unknown;
    [key: string]: unknown;
}

interface WikiMentionItem {
    id: string;
    kind: string;
    label: string;
}

interface WikiOutlineEntry {
    level: number;
    text: string;
    pos: number;
}
import '../components/wiki-page-panel.js';

const SAVE_DEBOUNCE_MS = 900;

const PANEL_STORAGE_KEY = platformStorageKey('wiki', 'page.panel');
const PANEL_DEFAULT_TAB = 'outline';

/** Состояние строки сохранения. */
const SAVE_IDLE = 'idle';
const SAVE_PENDING = 'pending';
const SAVE_DONE = 'done';
const SAVE_REMOTE = 'remote';
const SAVE_FAILED = 'failed';

export class WikiPageView extends PlatformPage {
    static i18nNamespace = 'wiki';

    declare pageId: string;
    declare _page: WikiPageDoc | null;
    declare _saveState: string;
    declare _outline: WikiOutlineEntry[];
    declare _iconAnchor: PopoverAnchor;
    declare _menuAnchor: PopoverAnchor;
    declare _panelOpen: boolean;
    declare _panelTab: string;
    private _canEdit = false;
    private _saveTimer: number | null;
    private _pendingContent: ProseMirrorNode | null;
    private _pendingTitle: string | null;
    private _read: OpControllerOf<PlatformFactoryRegistry['wiki/page_read']>;
    private _save: OpControllerOf<PlatformFactoryRegistry['wiki/page_save']>;
    private _properties: OpControllerOf<PlatformFactoryRegistry['wiki/page_properties']>;
    private _deletePage: OpControllerOf<PlatformFactoryRegistry['wiki/page_delete']>;
    private _search: OpControllerOf<PlatformFactoryRegistry['wiki/search']>;
    private _markdownImport: OpControllerOf<PlatformFactoryRegistry['wiki/page_markdown_import']>;
    private _markdownParse: OpControllerOf<PlatformFactoryRegistry['wiki/markdown_parse']>;
    private _pages: ResourceControllerOf<PlatformFactoryRegistry['wiki/pages']>;
    private _observedRevision = '';
    private _accessEpoch = 0;
    private _accessRevisions?: Readonly<Record<string, string>>;
    private _locale: SelectController<unknown>;
    private _routerSearchSel: SelectController<unknown>;
    private _accessModalOpened: boolean;

    static override properties = {
        pageId: { type: String, attribute: 'page-id' },
        _page: { state: true },
        _saveState: { state: true },
        _outline: { state: true },
        _iconAnchor: { state: true },
        _menuAnchor: { state: true },
        _panelOpen: { state: true },
        _panelTab: { state: true },
    };

    static override styles = [
        changeStyles,
        PlatformPage.styles,
        css`
            :host {
                display: block;
                height: 100%;
                overflow: hidden;
            }

            .layout {
                display: flex;
                height: 100%;
                min-height: 0;
            }

            .scroll {
                flex: 1;
                min-width: 0;
                overflow-y: auto;
            }

            .cover {
                position: relative;
                height: var(--wiki-cover-height);
                margin: var(--space-2) var(--space-4) 0;
                border-radius: var(--wiki-cover-radius);
                background-size: cover;
                background-position: center;
            }

            .cover-actions {
                position: absolute;
                right: var(--space-4);
                bottom: var(--space-3);
                display: flex;
                gap: var(--space-2);
                opacity: 0;
                transition: var(--motion-transition-interactive);
            }

            .cover:hover .cover-actions,
            .cover:focus-within .cover-actions {
                opacity: 1;
            }

            /* Боковое поле равно --wiki-block-gutter: в левом живут кнопки блока
               редактора, правое зеркалит его, чтобы текст стоял по центру. */
            .paper {
                max-width: var(--wiki-page-max-width);
                margin: 0 auto;
                padding: var(--space-4) var(--wiki-block-gutter) var(--space-10);
            }

            /* Полная ширина — свойство страницы: колонка занимает всю рабочую
               область, боковые поля остаются равными полосе кнопок блока. */
            .paper[data-full-width] {
                max-width: none;
            }

            /* Шапка занимает всю ширину рабочей области, а не колонку текста:
               путь читается от левого края, действия прижаты к правому. При
               прокрутке остаётся на месте — иначе с длинной страницы не выйти. */
            .topbar {
                position: sticky;
                top: 0;
                z-index: 3;
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-4);
                background: var(--glass-tint-subtle);
                backdrop-filter: blur(var(--glass-blur-medium));
                -webkit-backdrop-filter: blur(var(--glass-blur-medium));
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }

            .prop-saving {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }

            .properties-error {
                ${inlineAlert}
                flex-basis: 100%;
            }

            platform-breadcrumbs {
                min-width: 0;
                max-width: 100%;
            }

            .page-actions {
                display: flex;
                flex-shrink: 0;
                gap: var(--space-1);
            }

            .spacer {
                flex: 1;
            }

            .edited {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                min-height: var(--toolbar-action-height);
                padding: 0 var(--space-2);
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                font-family: inherit;
                font-size: var(--text-xs);
                white-space: nowrap;
                cursor: pointer;
            }

            .edited:hover {
                background: var(--wiki-surface-muted);
                color: var(--text-primary);
            }

            @media (max-width: 767px) {
                .edited, .full-width-switch {
                    display: none;
                }
            }

            .title-row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                margin-bottom: var(--space-2);
                min-width: 0;
            }

            .icon-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
                width: var(--control-min-tap-target);
                height: var(--control-min-tap-target);
                margin: 0;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-secondary);
                font-size: var(--text-3xl);
                line-height: 1;
                cursor: pointer;
            }

            .icon-btn:hover {
                background: var(--wiki-surface-muted);
            }

            /* Специфичность выше :host textarea { font: inherit } из baseStyles —
               иначе shorthand сбрасывает размер и вес до body. */
            :host textarea.title-input {
                flex: 1;
                min-width: 0;
                width: auto;
                border: none;
                background: transparent;
                color: var(--text-primary);
                font-family: inherit;
                ${pageTitleTypography}
                padding: 0;
                resize: none;
                field-sizing: content;
                overflow-wrap: anywhere;
                min-height: 1lh;
                outline: none;
            }

            @supports not (field-sizing: content) {
                :host textarea.title-input {
                    min-height: 2lh;
                }
            }

            :host textarea.title-input:focus-visible {
                box-shadow: 0 2px var(--accent);
            }

            :host textarea.title-input::placeholder {
                color: var(--text-disabled);
            }

            .save-state {
                min-height: 18px;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }

            .save-state[data-state='remote'], .edited[data-updated] { color: var(--wiki-accent); }
            .full-width-switch[data-remote-change],
            .pm-editor > [data-remote-change] {
                --change-accent: var(--wiki-accent);
            }
            .save-state[data-state='failed'] {
                display: inline-flex;
                align-items: flex-start;
                gap: var(--space-2);
                margin-top: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-size: var(--text-sm);
                line-height: 1.35;
            }

            .delete-state[data-state='pending'] {
                margin-top: var(--space-2);
                color: var(--wiki-accent);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }

            .delete-state[data-state='failed'] {
                display: inline-flex;
                align-items: flex-start;
                gap: var(--space-2);
                margin-top: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-size: var(--text-sm);
                line-height: 1.35;
            }

            wiki-page-panel {
                flex: 0 0 var(--wiki-outline-width);
                border-left: 1px solid var(--glass-border-subtle);
            }

            .state {
                display: flex;
                align-items: center;
                justify-content: center;
                height: 100%;
                color: var(--text-tertiary);
            }

            /* Узкий экран: панель не отнимает ширину у текста, вкладки уходят
               в bottom-sheet по кнопке в шапке. */
            @media (max-width: 1100px) {
                wiki-page-panel {
                    display: none;
                }
            }

            @media (max-width: 767px) {
                .topbar {
                    padding: var(--space-1) var(--space-2);
                    gap: var(--space-1);
                    background: var(--glass-solid-subtle);
                    backdrop-filter: none;
                    -webkit-backdrop-filter: none;
                }
                .topbar platform-breadcrumbs {
                    flex-basis: 100%;
                }
                .topbar .spacer {
                    display: none;
                }
                .page-actions {
                    margin-inline-start: auto;
                }
                .paper {
                    padding: var(--space-3) var(--space-4) var(--space-10);
                }
            }
        `,
    ];

    constructor() {
        super();
        this.pageId = '';
        this._page = null;
        this._saveState = SAVE_IDLE;
        this._outline = [];
        this._iconAnchor = null;
        this._menuAnchor = null;
        this._panelOpen = false;
        this._panelTab = PANEL_DEFAULT_TAB;
        this._restorePanelState();
        this._saveTimer = null;
        this._pendingContent = null;
        this._pendingTitle = null;

        this._read = this.useOp('wiki/page_read');
        this._save = this.useOp('wiki/page_save');
        this._properties = this.useOp('wiki/page_properties');
        this._deletePage = this.useOp('wiki/page_delete');
        this._search = this.useOp('wiki/search');
        this._markdownImport = this.useOp('wiki/page_markdown_import');
        this._markdownParse = this.useOp('wiki/markdown_parse');
        this._pages = this.useResource('wiki/pages');
        this._locale = this.select((state) => state.i18n.locale);
        this._mentionProvider = this._mentionProvider.bind(this);
        this._openPanelSheet = this._openPanelSheet.bind(this);
        this._parseMarkdown = this._parseMarkdown.bind(this);
        this._onMarkdownFileDrop = this._onMarkdownFileDrop.bind(this);
        this._onMarkdownFileSelected = this._onMarkdownFileSelected.bind(this);
        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => {
            if (this.pageId !== '') {
                void this._loadPage();
            }
        });
        // A standalone editor may have no sidebar collection to observe.
        for (const type of ['wiki/page/updated', 'wiki/page/published']) {
            this.useEvent(type, event => {
                if (!this._pages.byId[this.pageId] && isPlainRecord(event.payload)) {
                    this._observeRevision(event.payload.page);
                }
            });
        }
        this._routerSearchSel = this.select((s) => s.router.search);
        this._accessModalOpened = false;
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const previous = this._accessRevisions;
        const revisions = this._pages.state.accessRevisions;
        this._accessRevisions = revisions;
        if (!this.pageId) return;
        if (changed.has('pageId')) {
            const previousPageId = changed.get('pageId');
            if (typeof previousPageId === 'string' && previousPageId !== '') {
                // Досохранение прежней страницы: this.pageId уже новый,
                // а pending-правки принадлежат старому id.
                this._flushPendingSave(previousPageId);
            }
            this._accessModalOpened = false;
            void this._loadPage();
        } else if (previous && previous !== revisions
            && (!this._page || previous[this._page.namespace] !== revisions[this._page.namespace])) {
            void this._loadPage(true);
        }
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        this._maybeOpenAccessModal();
        this._observeRevision(this._pages.byId[this.pageId]);
    }

    private _observeRevision(summary: unknown): void {
        const page = this._page;
        if (page && page.wiki_page_id === this.pageId && isPlainRecord(summary)
            && summary.wiki_page_id === this.pageId && summary.namespace === page.namespace && typeof summary.updated_at === 'string'
            && before(page.updated_at, summary.updated_at)) {
            const revision = JSON.stringify([page.namespace, this.pageId, summary.updated_at]);
            if (this._observedRevision !== revision) {
                this._observedRevision = revision;
                void this._refreshChangedPage(page);
            }
        }
    }

    private _maybeOpenAccessModal() {
        if (this._accessModalOpened) {
            return;
        }
        if (this.pageId === '') {
            return;
        }
        const search = this._routerSearchSel.value;
        const raw = typeof search === 'string' ? search : '';
        const query = raw.startsWith('?') ? raw.slice(1) : raw;
        if (new URLSearchParams(query).get('access') !== '1') {
            return;
        }
        this._accessModalOpened = true;
        this.openModal('wiki.page_access', { pageId: this.pageId });
    }

    override disconnectedCallback() {
        super.disconnectedCallback();
        this._flushPendingSave();
    }

    private _clearPage(): void {
        if (this._saveTimer !== null) clearTimeout(this._saveTimer);
        this._saveTimer = null;
        this._canEdit = false;
        this._page = null;
        this._outline = [];
        this._pendingContent = null;
        this._pendingTitle = null;
        this._saveState = SAVE_IDLE;
        this._observedRevision = '';
    }

    private async _loadPage(recheckAccess = false): Promise<void> {
        const pageId = this.pageId;
        if (!pageId) return;
        const epoch = ++this._accessEpoch;
        if (!recheckAccess) this._clearPage();
        const response = await this._read.run({ wiki_page_id: pageId });
        if (!this.isConnected || this.pageId !== pageId || epoch !== this._accessEpoch) return;
        if (!response) {
            if (this._read.failureStatus === 403 || this._read.failureStatus === 404
                || this._read.failureCode === 'forbidden' || this._read.failureCode === 'not_found') {
                this._clearPage();
            }
            return;
        }
        if (response.page.wiki_page_id !== pageId) return;
        this._canEdit = response.can_edit === true;
        // A permission change must not replace the editor buffer with a server snapshot.
        if (recheckAccess && this._page) {
            this.requestUpdate();
            return;
        }
        this._page = response.page;
    }

    private async _refreshChangedPage(current: WikiPageDoc) {
        const epoch = this._accessEpoch;
        const clean = () => this.isConnected && epoch === this._accessEpoch
            && this.pageId === current.wiki_page_id && this._page === current
            && this._pendingContent === null && this._pendingTitle === null && this._saveTimer === null
            && !this._save.busy && !this._properties.busy && !this._deletePage.busy;
        if (!clean()) return;
        // The broadcast carries only metadata. Fetch the body with the viewer's own permissions.
        const response = await this._read.run({ wiki_page_id: current.wiki_page_id });
        if (!response || !clean() || response.page.wiki_page_id !== current.wiki_page_id
            || response.page.namespace !== current.namespace || !before(current.updated_at, response.page.updated_at)) return;
        this._canEdit = response.can_edit === true;
        this._page = response.page;
        this._saveState = SAVE_REMOTE;
        await this.updateComplete;
        const editor = this.renderRoot.querySelector<PlatformRichEditor>('platform-rich-editor');
        await editor?.updateComplete;
        if (editor?.isConnected && this._page === response.page && this._saveState === SAVE_REMOTE) {
            editor.highlightChangesFrom(current.content);
            this._refreshOutline();
        }
    }

    // --- боковая панель ---

    /** Раскладка панели переживает переход между страницами и перезагрузку. */
    private _restorePanelState() {
        const stored = storageGet(PANEL_STORAGE_KEY);
        if (stored === null) {
            return;
        }
        const parsed = JSON.parse(stored);
        if (typeof parsed.open !== 'boolean' || !WIKI_PANEL_TABS.includes(parsed.tab)) {
            throw new Error(`wiki-page-view: битое состояние панели ${stored}`);
        }
        this._panelOpen = parsed.open;
        this._panelTab = parsed.tab;
    }

    private _persistPanelState() {
        storageSetJson(PANEL_STORAGE_KEY, { open: this._panelOpen, tab: this._panelTab });
    }

    /** Кнопка в шапке: та же вкладка закрывает панель, другая переключает. */
    private _togglePanel(tab: string) {
        if (window.matchMedia('(max-width: 1100px)').matches) {
            this._panelTab = tab;
            this._persistPanelState();
            this._openPanelSheet();
            return;
        }
        this._panelOpen = !(this._panelOpen && this._panelTab === tab);
        this._panelTab = tab;
        this._persistPanelState();
        this._refreshOutline();
    }

    private _closePanel() {
        this._panelOpen = false;
        this._persistPanelState();
    }

    private _onPanelTabChange(event: CustomEvent<{ tab?: string }>) {
        this._panelTab = String(event.detail.tab ?? PANEL_DEFAULT_TAB);
        this._persistPanelState();
    }

    private _openPanelSheet() {
        this._refreshOutline();
        // Прокрутку делает страница: только у неё есть ссылка на редактор.
        this.openBottomSheet('wiki.outline', {
            pageId: this.pageId,
            tab: this._panelTab,
            outline: this._outline,
            onPick: (item: WikiOutlineEntry) => this._scrollToHeading(item),
            onTabChange: (tab: string) => {
                this._panelTab = tab;
                this._persistPanelState();
            },
        });
    }

    // --- сохранение ---

    private _scheduleSave() {
        this._saveState = SAVE_PENDING;
        if (this._saveTimer !== null) {
            clearTimeout(this._saveTimer);
        }
        this._saveTimer = window.setTimeout(() => {
            this._saveTimer = null;
            void this._commitSave();
        }, SAVE_DEBOUNCE_MS);
    }

    /** Досохранить при уходе со страницы, иначе последние правки потеряются. */
    private _flushPendingSave(pageId = this.pageId) {
        if (this._saveTimer === null) {
            return;
        }
        clearTimeout(this._saveTimer);
        this._saveTimer = null;
        void this._commitSave(pageId);
    }

    private async _commitSave(pageId = this.pageId): Promise<void> {
        if (this._page === null) {
            this._saveState = SAVE_FAILED;
            return;
        }
        const content = this._pendingContent === null ? this._page.content : this._pendingContent;
        const title = this._pendingTitle === null ? this._page.title : this._pendingTitle;
        const saved = await this._save.run({
            wiki_page_id: pageId,
            content,
            title,
            create_revision: true,
        });
        if (saved === null) {
            const message = this._save.error;
            if (message === null || message.length === 0) {
                throw new Error('wiki-page-view: save failure message required');
            }
            if (pageId !== this.pageId) {
                this.toast('page.save_failed', { type: 'error', vars: { detail: message } });
                return;
            }
            this._saveState = SAVE_FAILED;
            return;
        }
        if (!this._page || pageId !== this.pageId || !this._canEdit) {
            // Досохранение прежней страницы при уходе: экран уже на другой,
            // ответ трогать нельзя — только дерево обновляется.
            void this._pages.load();
            return;
        }
        // Pending сбрасывается только если в нём та самая правка: напечатанное
        // за время полёта команды уже ждёт следующего таймера.
        if (this._pendingContent === content) {
            this._pendingContent = null;
        }
        if (this._pendingTitle === title) {
            this._pendingTitle = null;
        }
        // Ответ команды — WikiPageResponse { page, can_edit, can_admin };
        // свежие pending-правки поверх сохранённого снимка не затираются.
        const savedDoc = saved.page;
        if (savedDoc === undefined) {
            throw new Error('wiki-page-view: saved page required');
        }
        this._page = {
            ...savedDoc,
            content: this._pendingContent === null ? savedDoc.content : this._pendingContent,
            title: this._pendingTitle === null ? savedDoc.title : this._pendingTitle,
        };
        if (this._pendingContent === null && this._pendingTitle === null) {
            this._saveState = SAVE_DONE;
        }
        this._refreshOutline();
        void this._pages.load();
    }

    private _onEditorChange(event: CustomEvent<{ content?: unknown }>) {
        // Редактор в light DOM: native `change` с select языка / file input
        // тоже всплывает сюда без detail — их игнорируем.
        const detail = event.detail;
        if (detail === null || typeof detail !== 'object' || !('content' in detail)) {
            return;
        }
        const content = detail.content;
        if (content === null || typeof content !== 'object') {
            throw new Error('wiki-page-view: editor change without document content');
        }
        const doc = content as ProseMirrorNode;
        this._pendingContent = doc;
        // Страница перерисовывается от индикатора сохранения и оглавления и при
        // этом заново связывает `.value` редактора. Без синхронизации туда
        // уезжал бы документ до правки, и набранный символ терялся.
        this._page = { ...this._requirePage(), content: doc };
        this._scheduleSave();
        this._refreshOutline();
    }

    private _onTitleInput(event: Event) {
        const input = event.target;
        if (!(input instanceof HTMLTextAreaElement)) {
            throw new Error('wiki-page-view: title input required');
        }
        // Заголовок однострочный в данных даже при вставке нескольких абзацев.
        if (input.value.includes('\n')) {
            const caret = input.selectionStart;
            input.value = input.value.replace(/\n/g, ' ');
            input.setSelectionRange(caret, caret);
        }
        this._pendingTitle = input.value;
        this._scheduleSave();
    }

    private _refreshOutline() {
        const editor = this.renderRoot.querySelector<PlatformRichEditor>('platform-rich-editor');
        this._outline = editor ? editor.getOutline() : [];
    }

    private _deleteFailure(): string | null {
        if (this._deletePage.busy) return null;
        const message = this._deletePage.error;
        if (message === null) return null;
        const request = this._deletePage.state.lastRequest;
        if (request === null || !isPlainRecord(request.payload) || request.payload.wiki_page_id !== this.pageId) {
            return null;
        }
        if (message.length === 0) {
            throw new Error('wiki-page-view: delete failure message required');
        }
        return message;
    }

    private _propertiesPayload(): Record<string, unknown> | null {
        const request = this._properties.state.lastRequest;
        if (request === null || !isPlainRecord(request.payload) || request.payload.wiki_page_id !== this.pageId) {
            return null;
        }
        return request.payload;
    }

    private _propertiesFailure(): string | null {
        if (this._properties.busy) return null;
        const message = this._properties.error;
        if (message === null || this._propertiesPayload() === null) return null;
        if (message.length === 0) {
            throw new Error('wiki-page-view: properties failure message required');
        }
        return message;
    }

    private _propertyBusy(field: string): boolean {
        if (this._properties.busy !== true) return false;
        const payload = this._propertiesPayload();
        return payload !== null && Object.prototype.hasOwnProperty.call(payload, field);
    }

    private _fullWidthChecked(): boolean {
        const payload = this._properties.busy ? this._propertiesPayload() : null;
        if (payload !== null && typeof payload.is_full_width === 'boolean') {
            return payload.is_full_width;
        }
        return this._requirePage().is_full_width === true;
    }

    private _displayIcon(): string {
        const payload = this._properties.busy ? this._propertiesPayload() : null;
        if (payload !== null && typeof payload.icon === 'string') {
            return payload.icon;
        }
        const icon = this._requirePage().icon;
        return typeof icon === 'string' ? icon : '';
    }

    private _displayCover(): string {
        const payload = this._properties.busy ? this._propertiesPayload() : null;
        if (payload !== null && typeof payload.cover_url === 'string') {
            return payload.cover_url;
        }
        const cover = this._requirePage().cover_url;
        return typeof cover === 'string' ? cover : '';
    }

    private async _commitProperties(patch: { icon?: string; cover_url?: string; is_full_width?: boolean }): Promise<void> {
        const saved = await this._properties.run({ wiki_page_id: this.pageId, ...patch });
        if (saved === null) {
            if (this._propertiesFailure() === null) {
                throw new Error('wiki-page-view: properties failure message required');
            }
            return;
        }
        const savedDoc = saved.page;
        if (savedDoc === undefined) {
            throw new Error('wiki-page-view: properties page required');
        }
        if (!this._page || !this._canEdit || savedDoc.wiki_page_id !== this.pageId) return;
        const current = this._requirePage();
        this._page = {
            ...savedDoc,
            content: this._pendingContent === null ? savedDoc.content : current.content,
            title: this._pendingTitle === null ? savedDoc.title : current.title,
        };
        void this._pages.load();
    }

    // --- иконка, обложка, меню ---

    private _onIconSelect(event: CustomEvent<{ emoji?: string }>) {
        const emoji = textOrEmpty(event.detail.emoji);
        if (emoji === '') {
            throw new Error('wiki-page-view: icon required');
        }
        this._iconAnchor = null;
        void this._commitProperties({ icon: emoji });
    }

    private _onIconClear() {
        this._iconAnchor = null;
        void this._commitProperties({ icon: '' });
    }

    private _pageMenuItems() {
        const hasCover = this._page !== null && this._displayCover() !== '';
        const history = { id: 'history', label: this.t('page.history_link'), icon: 'history' };
        const download = { id: 'export_markdown', label: this.t('page.export_markdown'), icon: 'download' };
        if (!this._canEdit) return [history, download];
        return [
            history,
            { id: 'access', label: this.t('tree_menu.access'), icon: 'lock' },
            ...(window.matchMedia(MOBILE_SHELL_MQ).matches ? [{
                id: 'toggle_width',
                label: this.t(this._fullWidthChecked() ? 'page.standard_width' : 'page.full_width'),
                icon: 'swap-horiz',
                disabled: this._propertyBusy('is_full_width'),
            }] : []),
            { id: 'move', label: this.t('tree_menu.move'), icon: 'swap-horiz' },
            { id: 'sep_md', kind: 'separator' },
            { id: 'import_markdown', label: this.t('page.import_markdown'), icon: 'import' },
            download,
            { id: 'sep', kind: 'separator' },
            {
                id: hasCover ? 'remove_cover' : 'add_cover',
                label: hasCover ? this.t('page.remove_cover') : this.t('page.add_cover'),
                icon: 'image',
            },
            { id: 'sep2', kind: 'separator' },
            { id: 'delete', label: this.t('tree_menu.delete'), icon: 'trash', danger: true },
        ];
    }

    private async _onPageMenuSelect(event: CustomEvent<{ id?: string }>): Promise<void> {
        const action = event.detail.id;
        this._menuAnchor = null;
        if (action === 'history') {
            this.navigate('wiki_page_history', { pageId: this.pageId });
            return;
        }
        if (action === 'access') {
            this.openModal('wiki.page_access', { pageId: this.pageId });
            return;
        }
        if (action === 'toggle_width' && this._canEdit && !this._propertyBusy('is_full_width')) {
            await this._commitProperties({ is_full_width: !this._fullWidthChecked() });
            return;
        }
        if (action === 'move') {
            this.openModal('wiki.move_page', { pageId: this.pageId });
            return;
        }
        if (action === 'import_markdown') {
            this._openMarkdownPicker();
            return;
        }
        if (action === 'export_markdown') {
            this._downloadMarkdown();
            return;
        }
        if (action === 'add_cover') {
            this._openCoverPicker();
            return;
        }
        if (action === 'remove_cover') {
            await this._removeCover();
            return;
        }
        if (action === 'delete') {
            const confirmed = await platformConfirm(this.t('page.delete_confirm_body'), {
                title: this.t('page.delete_confirm_title'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('tree_menu.delete'),
            });
            if (!confirmed) {
                return;
            }
            const removed = await this._deletePage.run({ wiki_page_id: this.pageId });
            if (removed === null) {
                if (this._deleteFailure() === null) {
                    throw new Error('wiki-page-view: delete failure message required');
                }
                return;
            }
            await this._pages.load();
            this.navigate('wiki_home', {});
            return;
        }
        throw new Error(`wiki-page-view: неизвестное действие страницы ${action}`);
    }

    private _wikiFileCreateSpec(metadata: Record<string, unknown>) {
        if (!this._page || typeof this._page.namespace !== 'string' || this._page.namespace.length === 0) {
            throw new Error('wiki-page-view: page.namespace required for file create');
        }
        if (typeof this.pageId !== 'string' || this.pageId.length === 0) {
            throw new Error('wiki-page-view: pageId required for file create');
        }
        return buildWikiPageFileCreateSpecJson({
            wikiPageId: this.pageId,
            namespaceId: this._page.namespace,
            metadata,
        });
    }

    private _openFilePicker({ acceptMimePrefix, metadata, onSelect }: {
        acceptMimePrefix: string;
        metadata: Record<string, unknown>;
        onSelect: (file: WikiFileItem) => void;
    }) {
        this.openModal(PlatformFilePickerModal, {
            acceptMimePrefix,
            uploadSpec: this._wikiFileCreateSpec(metadata),
            onSelect,
        });
    }

    private _openCoverPicker() {
        this._openFilePicker({
            acceptMimePrefix: 'image/',
            metadata: { purpose: 'wiki_cover' },
            onSelect: (file: WikiFileItem) => {
                void this._applyCover(file);
            },
        });
    }

    private async _applyCover(file: WikiFileItem): Promise<void> {
        if (!file || typeof file.file_id !== 'string' || file.file_id.length === 0) {
            throw new Error('wiki-page-view: cover file_id required');
        }
        const coverUrl = buildPlatformFileDownloadUrl(String(file.file_id));
        await this._commitProperties({ cover_url: coverUrl });
    }

    private async _removeCover(): Promise<void> {
        await this._commitProperties({ cover_url: '' });
    }

    private _onEditorFilePickRequested(event: CustomEvent<{ kind?: string }>) {
        const kind = event.detail && event.detail.kind;
        if (kind !== 'image' && kind !== 'file') {
            throw new Error(`wiki-page-view: unknown file pick kind ${String(kind)}`);
        }
        this._openFilePicker({
            acceptMimePrefix: kind === 'image' ? 'image/' : '',
            metadata: { purpose: kind === 'image' ? 'wiki_image' : 'wiki_file' },
            onSelect: (file: WikiFileItem) => {
                this._insertPickedEditorFile(kind, file);
            },
        });
    }

    private _insertPickedEditorFile(kind: string, file: WikiFileItem) {
        const editor = this.renderRoot.querySelector<PlatformRichEditor>('platform-rich-editor');
        if (!editor) {
            throw new Error('wiki-page-view: rich editor missing');
        }
        if (kind === 'image') {
            const fileId = requireText(file.file_id, 'file_id');
            editor.insertImage({
                fileId,
                src: buildPlatformFileDownloadUrl(fileId),
                alt: textOrEmpty(file.original_name),
            });
            return;
        }
        const fileId = requireText(file.file_id, 'file_id');
        editor.insertPlatformFile({
            fileId,
            originalName: textOrEmpty(file.original_name),
            contentType: textOrEmpty(file.content_type),
        });
    }

    /** В contenteditable браузер ставит каретку даже при клике по ссылке. */
    private _openEditorLink(event: MouseEvent) {
        const anchor = event.composedPath().find((node) => node instanceof HTMLAnchorElement);
        if (!anchor || event.defaultPrevented || event.altKey) return;
        const href = anchor.getAttribute('href');
        if (!href) return;
        if (/^wiki:[a-zA-Z0-9_-]+$/.test(href)) {
            event.preventDefault();
            this.navigate('wiki_page', { pageId: href.slice('wiki:'.length) });
            return;
        }
        const service = PLATFORM_SERVICES.find((entry) => href === `/${entry.id}`);
        if (service) {
            event.preventDefault();
            window.open(buildServiceEntryUrl(service.id), '_blank', 'noopener');
        }
    }

    // --- упоминания ---

    /** Источники упоминаний: страницы базы знаний и участники компании. */
    private async _mentionProvider(query: string): Promise<WikiMentionItem[]> {
        const trimmed = query.trim();
        const pages: WikiMentionItem[] = this._pages.items
            .filter((page: Record<string, unknown>) => trimmed === '' || textOrEmpty(page.title).toLowerCase().includes(trimmed.toLowerCase()))
            .slice(0, 6)
            .map((page: Record<string, unknown>) => ({
                id: textOrEmpty(page.wiki_page_id),
                kind: 'wiki_page',
                label: page.title === '' ? this.t('page.untitled') : textOrEmpty(page.title),
            }));
        if (trimmed === '') {
            return pages;
        }
        const found = await this._search.run({ query: trimmed, mode: 'lexical', limit: 6 });
        if (found === null) {
            return pages;
        }
        const hits = searchHits(found);
        const extra: WikiMentionItem[] = hits
            .filter((hit) => !pages.some((page) => page.id === hit.wiki_page_id))
            .map((hit) => ({ id: textOrEmpty(hit.wiki_page_id), kind: 'wiki_page', label: textOrEmpty(hit.title) }));
        return [...pages, ...extra];
    }

    // --- markdown ---

    private _openMarkdownPicker() {
        const input = this.renderRoot.querySelector('[data-role="wiki-markdown-input"]');
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('wiki-page-view: markdown file input missing');
        }
        input.value = '';
        input.click();
    }

    private async _onMarkdownFileSelected(event: Event): Promise<void> {
        const input = event.target;
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('wiki-page-view: markdown file input required');
        }
        const files = input.files;
        const file = files === null ? null : files.item(0);
        if (file === null) {
            return;
        }
        await this._importMarkdownFile(file);
    }

    /**
     * Импорт заменяет содержимое страницы целиком, поэтому у непустой страницы
     * спрашивается подтверждение: отменить импорт можно только через историю
     * версий, а это неочевидно.
     */
    private async _importMarkdownFile(file: File): Promise<void> {
        const markdown = await file.text();
        if (markdown.trim() === '') {
            this.toast('toast.markdown.empty_file', { type: 'warning' });
            return;
        }
        if (this._hasContent()) {
            const confirmed = await platformConfirm(
                this.t('page.import_confirm_body', { name: file.name }),
                { title: this.t('page.import_confirm_title') },
            );
            if (!confirmed) {
                return;
            }
        }

        const result = await this._markdownImport.run({
            wiki_page_id: this.pageId,
            markdown,
            apply_front_matter: true,
        });
        if (result === null) {
            return;
        }
        if (!this._page || !this._canEdit || result.page.wiki_page_id !== this.pageId) return;
        this._page = result.page;
        this._pendingContent = null;
        this._pendingTitle = null;
        this._saveState = SAVE_IDLE;
        void this._pages.load();
        this._refreshOutline();
        const notices = result.notices;
        if (Array.isArray(notices) && notices.length > 0) {
            this.openModal('wiki.import_report', { notices });
        }
    }

    /** Есть ли на странице что-то, кроме единственного пустого абзаца. */
    private _hasContent(): boolean {
        const content = this._page?.content;
        if (!content || !Array.isArray(content.content)) {
            return false;
        }
        if (content.content.length !== 1) {
            return content.content.length > 1;
        }
        const only = content.content[0];
        if (only === undefined) {
            throw new Error('wiki-page-view: content block missing');
        }
        return only.type !== 'paragraph' || Array.isArray(only.content) && only.content.length > 0;
    }

    /**
     * Выгрузка идёт обычной ссылкой на роут файла: это не изменение состояния,
     * а браузеру нужны его же заголовки вложения.
     */
    private _downloadMarkdown() {
        const anchor = document.createElement('a');
        anchor.href = `/wiki/api/v1/pages/${encodeURIComponent(this.pageId)}/markdown/file`;
        anchor.download = '';
        anchor.click();
    }

    /** Разбор markdown живёт на сервере; редактор получает только эту функцию. */
    private async _parseMarkdown(markdown: string): Promise<unknown> {
        const result = await this._markdownParse.run({ markdown });
        return result === null ? null : result.document;
    }

    private _onMarkdownFileDrop(event: CustomEvent<{ file?: File }>) {
        const file = event.detail.file;
        if (!(file instanceof File)) {
            throw new Error('wiki-page-view: markdown-file-drop without File');
        }
        void this._importMarkdownFile(file);
    }

    override render() {
        if (this._page === null) {
            return html`<div class="state" role="status">
                ${this._read.busy
                    ? html`<platform-spinner size="sm"></platform-spinner>`
                    : this.t('public.not_found')}
            </div>`;
        }

        return html`
            <div class="layout">
                <div class="scroll" data-wiki-page-scroll>
                    ${this._renderTopbar()}
                    ${this._displayCover() !== ''
                        ? html`<div class="cover" style=${`background-image:url(${this._displayCover()})`}>
                            ${this._canEdit ? html`<div class="cover-actions">
                                <platform-button
                                    variant="secondary"
                                    density="compact"
                                    icon-only
                                    title=${this.t('page.change_cover')}
                                    aria-label=${this.t('page.change_cover')}
                                    @click=${() => this._openCoverPicker()}
                                >
                                    <platform-icon name="image" size="16"></platform-icon>
                                </platform-button>
                                <platform-button
                                    variant="secondary"
                                    density="compact"
                                    icon-only
                                    title=${this.t('page.remove_cover')}
                                    aria-label=${this.t('page.remove_cover')}
                                    @click=${() => void this._removeCover()}
                                >
                                    <platform-icon name="trash" size="16"></platform-icon>
                                </platform-button>
                            </div>` : nothing}
                        </div>`
                        : nothing}
                    <div class="paper" ?data-full-width=${this._page.is_full_width}>
                        <div class="title-row">
                            ${this._renderIcon()}
                            <textarea
                                class="title-input"
                                rows="1"
                                data-canon="inline-edit"
                                ?readonly=${!this._canEdit}
                                data-wiki-title
                                aria-label=${this.t('page.title_placeholder')}
                                placeholder=${this.t('page.title_placeholder')}
                                .value=${this._pendingTitle === null ? this._page.title : this._pendingTitle}
                                @keydown=${(event: KeyboardEvent) => {
                                    if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
                                }}
                                @input=${this._onTitleInput}
                            ></textarea>
                        </div>
                        <div class="save-state" data-state=${this._saveState} role=${this._saveState === SAVE_FAILED ? 'alert' : 'status'}>
                            ${this._saveState === SAVE_FAILED
                                ? html`<platform-icon name="alert-circle" size="16"></platform-icon>`
                                : nothing}
                            <span>${this._saveLabel()}</span>
                            ${this._canEdit ? html`<platform-price-chip action="embedding" compact></platform-price-chip>` : nothing}
                        </div>
                        ${this._deletePage.busy
                            ? html`<div class="delete-state" data-state="pending" role="status">${this.t('page.deleting')}</div>`
                            : this._deleteFailure() !== null
                                ? html`<div class="delete-state" data-state="failed" role="alert"><platform-icon name="alert-circle" size="16"></platform-icon><span>${this._deleteFailure()}</span></div>`
                                : nothing}
                        <platform-rich-editor
                            .readonly=${!this._canEdit}
                            .value=${this._page.content}
                            @editor-ready=${this._refreshOutline}
                            @click=${this._openEditorLink}
                            .mentionProvider=${this._mentionProvider}
                            .markdownParser=${this._parseMarkdown}
                            placeholder=${this.t('editor.placeholder', null, 'platform')}
                            @change=${(event: CustomEvent<{ content?: unknown }>) => this._onEditorChange(event)}
                            @markdown-file-drop=${(event: CustomEvent<{ file?: File }>) => this._onMarkdownFileDrop(event)}
                            @file-pick-requested=${(event: CustomEvent<{ kind?: string }>) => this._onEditorFilePickRequested(event)}
                        ></platform-rich-editor>
                        ${renderFileInput({
                            accept: '.md,.markdown,text/markdown',
                            dataRole: 'wiki-markdown-input',
                            onChange: this._onMarkdownFileSelected,
                        })}
                    </div>
                </div>
                ${this._panelOpen
                    ? html`<wiki-page-panel
                          page-id=${this.pageId}
                          tab=${this._panelTab}
                          .outline=${this._outline}
                          @panel-close=${() => this._closePanel()}
                          @panel-tab-change=${(event: CustomEvent<{ tab?: string }>) => this._onPanelTabChange(event)}
                          @outline-pick=${(event: CustomEvent<WikiOutlineEntry>) => this._scrollToHeading(event.detail)}
                          @revision-restored=${() => this._loadPage()}
                      ></wiki-page-panel>`
                    : nothing}
            </div>
            ${this._renderIconPopover()}
            ${this._renderPageMenu()}
        `;
    }

    private _saveLabel() {
        if (!this._canEdit) return this.t('page.read_only');
        if (this._saveState === SAVE_PENDING) return this.t('page.saving');
        if (this._saveState === SAVE_REMOTE) return this.t('page.updated_elsewhere');
        if (this._saveState === SAVE_DONE) return this.t('page.saved');
        if (this._saveState === SAVE_FAILED) {
            const message = this._save.error;
            if (message === null || message.length === 0) {
                throw new Error('wiki-page-view: save failure message required');
            }
            return message;
        }
        return '';
    }

    private _requirePage(): WikiPageDoc {
        const page = this._page;
        if (page === null) {
            throw new Error('wiki-page-view: page required');
        }
        return page;
    }

    private _renderTopbar() {
        return html`
            <div class="topbar">
                <platform-breadcrumbs
                    current-label=${this._requirePage().title === '' ? this.t('page.untitled') : this._requirePage().title}
                    .trail=${this._breadcrumbTrail()}
                ></platform-breadcrumbs>
                <span class="spacer"></span>
                ${this._renderEditedBy()}
                <span>${this._requirePage().is_published ? this.t('page.published') : this.t('page.draft')}</span>
                <platform-switch
                    class="full-width-switch"
                    size="sm"
                    data-wiki-full-width
                    ?data-remote-change=${changeHighlight(this.pageId, String(this._requirePage().is_full_width === true))}
                    ?checked=${this._fullWidthChecked()}
                    ?disabled=${!this._canEdit || this._propertyBusy('is_full_width')}
                    label=${this.t('page.full_width')}
                    @change=${(event: CustomEvent<{ value?: unknown }>) => this._onFullWidthChange(event)}
                ></platform-switch>
                ${this._propertyBusy('is_full_width')
                    ? html`<span class="prop-saving">${this.t('page.saving')}</span>`
                    : nothing}
                <div class="page-actions">
                    <platform-button
                        data-wiki-panel-comments
                        variant="ghost" icon-only icon="chat"
                        aria-label=${this.t('page.comments')}
                        title=${this.t('page.comments')}
                        @click=${() => this._togglePanel('comments')}
                    ></platform-button>
                    <platform-button
                        data-wiki-panel-toggle
                        variant="ghost" icon-only icon="list"
                        aria-label=${this.t('panel.open')}
                        title=${this.t('panel.open')}
                        @click=${() => this._togglePanel('outline')}
                    ></platform-button>
                    <platform-button
                        data-wiki-page-menu
                        variant="ghost" icon-only icon="more-vert"
                        aria-label=${this.t('tree_menu.open')}
                        title=${this.t('tree_menu.open')}
                        @click=${(event: Event) => { this._menuAnchor = clickElement(event); }}
                    ></platform-button>
                </div>
                ${this._propertiesFailure() !== null
                    ? html`<div class="properties-error" role="alert"><platform-icon name="alert-circle" size="16"></platform-icon><span>${this._propertiesFailure()}</span></div>`
                    : nothing}
            </div>
        `;
    }

    private async _onFullWidthChange(event: CustomEvent<{ value?: unknown }>): Promise<void> {
        const detail = event.detail;
        if (detail === null || typeof detail !== 'object' || typeof detail.value !== 'boolean') {
            throw new Error('wiki-page-view: full width switch change without boolean value');
        }
        const fullWidth = detail.value;
        await this._commitProperties({ is_full_width: fullWidth });
    }

    /** Автор последней правки — вход в историю версий: иначе её не видно. */
    private _renderEditedBy() {
        const page = this._requirePage();
        const updatedAt = page.updated_at === undefined || page.updated_at === null ? '' : page.updated_at;
        return html`
            <button
                class="edited"
                type="button"
                data-wiki-edited-by
                ?data-updated=${this._saveState === SAVE_REMOTE}
                title=${this.t('history.title')}
                @click=${() => this._togglePanel('history')}
            >
                <span>${this.t('page.edited_label')}</span>
                <platform-user-chip .interactive=${false} user-id=${page.last_edited_by_user_id} size="sm"></platform-user-chip>
                <span>${formatPlatformDateTime(updatedAt, textOrEmpty(this._locale.value))}</span>
            </button>
        `;
    }

    /**
     * Путь от корня пространства до текущей страницы: маршруты роутера
     * вложенность страниц не выражают, её знает только дерево.
     */
    private _breadcrumbTrail() {
        const byId = new Map<string, Record<string, unknown>>(this._pages.items.map((page: Record<string, unknown>) => [textOrEmpty(page.wiki_page_id), page]));
        const chain: Record<string, unknown>[] = [];
        let parentId = this._page?.parent_page_id;
        while (typeof parentId === 'string' && parentId !== '' && !chain.some((page) => page.wiki_page_id === parentId)) {
            const parent = byId.get(parentId);
            if (parent === undefined) {
                break;
            }
            chain.unshift(parent);
            parentId = typeof parent.parent_page_id === 'string' ? parent.parent_page_id : undefined;
        }
        return chain.map((page) => ({
            label: page.title === '' ? this.t('page.untitled') : textOrEmpty(page.title),
            routeKey: 'wiki_page',
            params: { pageId: textOrEmpty(page.wiki_page_id) },
        }));
    }

    private _renderIcon() {
        if (!this._canEdit) return this._displayIcon();
        return html`
            <button
                class="icon-btn"
                type="button"
                data-wiki-icon
                title=${this._displayIcon() === '' ? this.t('page.add_icon') : this.t('page.change_icon')}
                aria-label=${this._displayIcon() === '' ? this.t('page.add_icon') : this.t('page.change_icon')}
                @click=${(event: Event) => { this._iconAnchor = clickElement(event); }}
            >
                ${this._displayIcon() === ''
                    ? html`<platform-icon name="smile" size="28"></platform-icon>`
                    : this._displayIcon()}
            </button>
        `;
    }

    private _renderIconPopover() {
        return html`
            <platform-popover
                trigger="manual"
                role="dialog"
                placement="bottom-start"
                offset="6"
                .anchor=${this._iconAnchor}
                ?open=${this._iconAnchor !== null}
                @popover-dismiss=${() => { this._iconAnchor = null; }}
            >
                ${this._iconAnchor !== null
                    ? html`<platform-emoji-picker
                          value=${this._requirePage().icon}
                          @emoji-select=${(event: CustomEvent<{ emoji?: string }>) => this._onIconSelect(event)}
                          @emoji-clear=${() => this._onIconClear()}
                      ></platform-emoji-picker>`
                    : nothing}
            </platform-popover>
        `;
    }

    private _renderPageMenu() {
        return html`
            <platform-popover
                trigger="manual"
                role="menu"
                placement="bottom-end"
                offset="4"
                .anchor=${this._menuAnchor}
                ?open=${this._menuAnchor !== null}
                @popover-dismiss=${() => { this._menuAnchor = null; }}
            >
                ${this._menuAnchor !== null
                    ? html`<platform-menu
                          compact
                          .items=${this._pageMenuItems()}
                          @menu-select=${(event: CustomEvent<{ id?: string }>) => this._onPageMenuSelect(event)}
                      ></platform-menu>`
                    : nothing}
            </platform-popover>
        `;
    }

    private _scrollToHeading(target: WikiOutlineEntry) {
        if (!target || typeof target !== 'object') {
            throw new Error('wiki-page-view: outline target required');
        }
        const editor = this.renderRoot.querySelector<PlatformRichEditor>('platform-rich-editor');
        if (!editor) {
            throw new Error('wiki-page-view: rich editor missing');
        }
        // После save/import позиции в панели могут отстать от живого документа —
        // сверяем с актуальным оглавлением редактора.
        const live = editor.getOutline();
        this._outline = live;
        const pos = target.pos;
        const text = typeof target.text === 'string' ? target.text : '';
        const level = target.level;
        const match = live.find((item) => item.pos === pos)
            || live.find((item) => item.text === text && item.level === level)
            || live.find((item) => item.text === text);
        if (!match) {
            throw new Error(
                `wiki-page-view: heading not found in live outline (pos=${String(pos)}, text=${text})`,
            );
        }
        editor.scrollToPosition(match.pos);
    }
}

customElements.define('wiki-page-view', WikiPageView);
