import { instantMilliseconds } from '../utils/instant.js';
import { waitForPlatformMotion } from '../utils/motion.js';
import { mobileShell } from '../utils/mobile-shell.js';
import { MobileDrafts } from '../utils/mobile-drafts.js';
/** Личная навигация полноэкранного Flow UI. Embed, оператор и редактор её не монтируют. */
import { html, nothing, type PropertyValues } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { styleMap } from 'lit/directives/style-map.js';
import { repeat } from 'lit/directives/repeat.js';
import { renderSkeletonRows } from './loading-skeleton.js';
import './platform-button.js';
import './fields/platform-field.js';
import { deepFindFocusable } from './fields/platform-field-shell.js';
import type { ConversationDrafts } from '../flow-ui/components/flow-ui-conversation.js';
import type { ChatProject, ChatSession, ProjectChange } from '../flow-ui/runtime/session-page.js';
import { flowUIGlyph } from '../flow-ui/utils/glyph.js';
import { flowUIText, resolveFlowUILocale } from '../flow-ui/utils/text.js';
import { PlatformFlowUI } from '../flow-ui/components/platform-flow-ui.js';
import type { WorkspaceRepository, ReviewRepository } from './flow-ui-workspace-repository.js';
import { WorkspaceDocument } from './flow-ui-workspace-document.js';
import { workspaceStyles } from './flow-ui-workspace.styles.js';

export interface LocalWorkspace {
    folder: string | null;
    branch: string | null;
    pick: () => Promise<void>;
    repository?: ReviewRepository;
    access?: {
        revoke?: () => Promise<void>;
        title: string;
        options: ReadonlyArray<{
            label: string;
            hint: string;
            active: boolean;
            select: () => Promise<void>;
        }>;
    };
}

/** В диалоге, начатом действием, нет первого текстового сообщения. */
function sessionSubject({ first_message }: ChatSession): string {
    if (!first_message) return '';
    const [header, row] = first_message.trim().split(/\r\n?|\n/, 2);
    if (!header) return '';
    const subject = header.replace(/https?:\/\/\S+/gi, url => URL.canParse(url) ? new URL(url).host : url);
    // Вставленные таблицы часто начинаются с одинаковых заголовков. Показываем только дату первой записи.
    const datedRow = row?.match(/^(\d{4}-\d{2}-\d{2})([;,\t])/);
    return datedRow?.[2] && header.includes(datedRow[2]) ? `${datedRow[1]} · ${subject}` : subject;
}

function sessionLabel(item: ChatSession, locale: string): string {
    return sessionSubject(item) || item.flow_name.trim() || flowUIText(locale, 'sessions_untitled');
}

export class FlowUiWorkspace extends PlatformElement {
    static override styles = [PlatformElement.styles, workspaceStyles];
    static override properties = {
        createSessionLabel: { attribute: false }, createSessionHint: { attribute: false },
        userId: { attribute: 'user-id' },
        locale: { type: String },
        workspace: { attribute: false },
        compactTools: { type: Boolean, attribute: 'compact-tools' }, _toolsOpen: { state: true },
        _pinned: { state: true }, _drawer: { state: true }, _closing: { state: true }, _width: { state: true },
        _browse: { state: true }, _actions: { state: true }, _move: { state: true },
        _projects: { state: true }, _projectId: { state: true }, _draft: { state: true },
        _saving: { state: true }, _projectError: { state: true }, _waiting: { state: true },
        _items: { state: true }, _query: { state: true },
        _request: { state: true }, _failedAt: { state: true },
        _active: { state: true }, _folderAction: { state: true },
    };

    declare createSessionLabel?: string;
    declare createSessionHint?: string;
    declare userId: string;
    declare locale: string;
    declare workspace: LocalWorkspace | null;
    declare compactTools: boolean;
    declare private _toolsOpen: boolean;
    declare private _pinned: boolean;
    declare private _drawer: boolean;
    declare private _closing: boolean;
    declare private _width: number;
    declare private _items: ChatSession[];
    declare private _query: string;
    declare private _request: AbortController | null;
    declare private _failedAt: number | null;
    declare private _active: string;
    declare private _folderAction: 'pick' | 'revoke' | null;
    declare private _projects: ChatProject[];
    declare private _projectId: string | null | undefined;
    declare private _draft: string | null;
    declare private _saving: AbortController | null;
    declare private _projectError: boolean;
    declare private _waiting: boolean;
    declare private _browse: string | null | undefined;
    declare private _actions: ChatProject | null;
    declare private _move: ChatSession | null;
    private _rename: ChatProject | null = null;

    private get _listedProject() {
        return this._browse === undefined ? this._projectId : this._browse;
    }

    private _timer?: number;
    private _total = 0;
    private _destination: { item: ChatSession; query: string; owner: string } | null = null;
    private _next: number | null = null;
    private _scope = '';
    private readonly _drafts = new Map<string, ConversationDrafts>();
    private _draftOwner = '';
    private _resizeFrame = 0;
    private readonly _observer = new ResizeObserver(() => {
        // Opening the history pane changes the width of embedded frames. Let
        // their observers finish the current delivery before changing layout.
        if (this._resizeFrame) return;
        this._resizeFrame = requestAnimationFrame(() => {
            this._resizeFrame = 0;
            this._resize();
        });
    });

    private _repository?: WorkspaceRepository;
    private readonly _document = new WorkspaceDocument(this);

    constructor() {
        super();
        this.userId = '';
        this.locale = 'auto';
        this.workspace = null;
        this.compactTools = false;
        this._toolsOpen = false;
        this._pinned = true;
        this._drawer = false;
        this._closing = false;
        this._width = 0;
        this._projects = [];
        this._actions = null;
        this._move = null;
        this._draft = null;
        this._saving = null;
        this._projectError = false;
        this._waiting = false;
        this._items = [];
        this._query = '';
        this._request = null;
        this._failedAt = null;
        this._active = '';
        this._folderAction = null;
    }

    override connectedCallback() {
        super.connectedCallback();
        this._resize();
        this._observer.observe(this);
        this.addEventListener('keydown', this._keys);
    }

    override disconnectedCallback() {
        this._repository?.reset();
        this._document.reset();
        this._observer.disconnect();
        cancelAnimationFrame(this._resizeFrame);
        this._resizeFrame = 0;
        window.clearTimeout(this._timer);
        this._saving?.abort();
        this._request?.abort();
        this._request = null;
        this._scope = '';
        this._drafts.clear();
        this._destination = null;
        this.removeEventListener('keydown', this._keys);
        super.disconnectedCallback();
    }

    private get _chat() {
        const chat = this.querySelector('platform-flow-ui');
        if (!(chat instanceof PlatformFlowUI)) throw new Error('flow-ui-workspace: chat required');
        return chat;
    }

    private get _compact() { return this._width < 900; }

    private get _floating() {
        return this._compact || (this._document.visible && this._width < 1320);
    }

    private get _visible() { return this._floating ? this._drawer : this._pinned; }

    private _resize() {
        const floating = this._floating;
        this._width = this.clientWidth;
        if (floating !== this._floating || this._document.coversChat(this._compact)) {
            this._drawer = false;
            this._closing = false;
        }
    }

    protected override willUpdate(changed: PropertyValues) {
        if (changed.has('userId') && this._scope !== '') this._ready();
        if (!this._floating) this._drawer = this._closing = false;
        if (changed.has('compactTools') || this._document.coversChat(this._compact) || this._drawer) this._toolsOpen = false;
    }

    private _activate(projectId?: string | null) {
        if (this._projectId === projectId) return;
        this._projectId = projectId;
        this.dispatchEvent(new CustomEvent('flow-ui-project-change', { detail: { projectId } }));
    }

    private _sessionTitle = '';

    get sessionTitle() { return this._sessionTitle; }

    private _setSessionTitle(title: string) {
        if (this._sessionTitle === title) return;
        this._sessionTitle = title;
        this.dispatchEvent(new Event('flow-ui-session-title'));
    }

    private _openScope() {
        this._toolsOpen = false;
        this._setSessionTitle('');
        this._repository?.reset();
        window.clearTimeout(this._timer);
        this._waiting = false;
        this._active = '';
        this._request?.abort();
        this._request = null;
        this._saving?.abort();
        this._saving = null;
        this._draft = null;
        this._projectError = false;
        this._items = [];
        this._query = '';
        this._browse = undefined;
        this._actions = null;
        this._move = null;
        this._rename = null;
        this._next = null;
        this._failedAt = null;
        this._activate();
    }

    private _ready() {
        const chat = this._chat;
        const client = chat.client;
        if (!client) return;
        const scope = JSON.stringify([this.userId, chat.companyId, client.target.baseUrl, client.target.flowId, client.target.branchId]);
        const owner = JSON.stringify([this.userId, chat.companyId, client.target.baseUrl]);
        if (owner !== this._draftOwner) {
            this._drafts.clear();
            this._draftOwner = owner;
        }
        if (this.userId && chat.sessionNavigation) {
            const drafts: ConversationDrafts = this._drafts.get(scope) ?? (mobileShell && chat.companyId ? new MobileDrafts(scope) : new Map());
            this._drafts.set(scope, drafts);
            chat.conversationDrafts = drafts;
        } else chat.conversationDrafts = undefined;
        if (this._scope !== scope) this._projects = [];
        this._scope = scope;
        this._openScope();
        this._active = chat.contextId;
        this._revealResult();
        if (this.userId && this._active) void this._load(0);
    }

    private _search(value: string) {
        this._destination = null;
        this._query = value;
        this._actions = null;
        this._move = null;
        this._rename = null;
        this._draft = null;
        this._request?.abort();
        this._request = null;
        this._items = [];
        this._next = null;
        this._failedAt = null;
        window.clearTimeout(this._timer);
        this._waiting = !!value.trim();
        if (!this._waiting) void this._load(0);
        else this._timer = window.setTimeout(() => {
            this._waiting = false;
            void this._load(0);
        }, 230);
    }

    /** Run navigation only while the original chat still owns the document. */
    async leaveAfterSave(leave: () => void | Promise<void>) {
        const client = this._chat.client;
        if (this._document.visible && !await this._document.close(false)) {
            if (this._drawer) await this._toggle(false);
            return;
        }
        if (this.isConnected && this._chat.client === client) await leave();
    }

    private _reportError(error: unknown) {
        this.dispatchEvent(new CustomEvent('flow-ui-error', { detail: { error }, bubbles: true, composed: true }));
    }

    private _start(projectId: string | null, name?: string) {
        return this.leaveAfterSave(() => this._createContext(projectId, name));
    }

    private async _createContext(projectId: string | null, name?: string) {
        const client = this._chat.client;
        if (!client || this._saving || !this._active) return;
        const request = new AbortController();
        this._saving = request;
        this._projectError = false;
        try {
            if (name) {
                const project = await client.sessions.createProject(name, request.signal);
                if (request.signal.aborted) return;
                this._projects = [project, ...this._projects];
                this._draft = null;
                projectId = project.project_id;
            }
            const id = projectId === null ? undefined : await client.sessions.projectContext(projectId, request.signal);
            if (!request.signal.aborted && this._drawer) await this._toggle(false);
            if (request.signal.aborted || this._chat.client !== client) return;
            const chat = this._chat;
            await chat.startNewContext(id);
            if (chat.isConnected && chat.client === client) chat.focusComposer();
        } catch (error) {
            if (!request.signal.aborted) {
                this._projectError = true;
                this._reportError(error);
            }
        } finally {
            if (this._saving === request) this._saving = null;
        }
    }

    private async _load(offset: number) {
        const client = this._chat.client;
        if (!client || !this._active || !this.userId) return;
        this._request?.abort();
        const request = new AbortController();
        this._request = request;
        this._failedAt = null;
        try {
            const page = await client.sessions.listSessions(this.userId, this._query.trim(), offset, request.signal, this._browse);
            if (request.signal.aborted) return;
            const rows = new Map((offset === 0 ? [] : this._items).map(row => [row.session_id, row]));
            for (const row of page.items) rows.set(row.session_id, row);
            this._items = [...rows.values()];
            // Keep the active subject while browsing a different project or searching history.
            const current = page.items.find(item => this._isCurrent(item));
            if (current) this._setSessionTitle(sessionSubject(current));
            this._next = page.next;
            this._total = page.total;
            this._projects = page.projects;
            this._activate(page.active);
            if (!offset) this.renderRoot.querySelector('.list')?.scrollTo(0, 0);
        } catch (error) {
            if (request.signal.aborted) return;
            this._failedAt = offset;
            this._reportError(error);
        } finally {
            if (request === this._request) this._request = null;
        }
    }

    private _focusField(selector = '.search') {
        const field = this.renderRoot.querySelector(selector);
        if (field?.shadowRoot) deepFindFocusable(field.shadowRoot)?.focus();
    }

    private async _toggle(visible: boolean, search = false) {
        if (!visible && this._drawer) {
            if (this._closing) return;
            this._closing = true;
            await this.updateComplete;
            await waitForPlatformMotion([this.renderRoot.querySelector('.overlay'), this.renderRoot.querySelector('.shade')]);
            if (!this._closing || !this.isConnected) return;
        }
        this._closing = false;
        const opening = visible && !this._visible;
        if (this._floating) this._drawer = visible;
        else this._pinned = visible;
        if (opening && this._active && !this._request && !this._waiting) void this._load(0);
        await this.updateComplete;
        if (visible && (search || !this._compact)) requestAnimationFrame(() => this._focusField());
        else this.renderRoot.querySelector<HTMLElement>('.toggle')?.focus({ preventScroll: true });
    }

    private readonly _keys = (event: KeyboardEvent) => {
        if (event.isComposing || this.renderRoot.querySelector('dialog[open]')) return;
        const panel = this.renderRoot.querySelector('aside');
        const inHistory = panel && event.composedPath().includes(panel);
        if (event.defaultPrevented || event.composedPath().some(el => el instanceof HTMLDialogElement && el.open)) return;
        if (this._toolsOpen && event.key === 'Escape') {
            event.preventDefault();
            this._toolsOpen = false;
            this.renderRoot.querySelector<HTMLElement>('platform-button.tools')?.focus({ preventScroll: true });
            return;
        }
        if (this._document.visible && !inHistory && event.key === 'Escape') {
            event.preventDefault();
            void this._document.close();
            return;
        }
        if (this._document.coversChat(this._compact)) return;
        if ((event.metaKey || event.ctrlKey) && event.code === 'KeyK' && !event.altKey && !event.shiftKey) {
            event.stopPropagation();
            event.preventDefault();
            void this._toggle(true, true);
            return;
        }
        if (!inHistory) return;
        if (event.key === 'Escape') {
            event.preventDefault();
            if (this._draft !== null) {
                this._draft = null;
                this._rename = null;
            } else if (this._move || this._actions) {
                this._move = null;
                this._actions = null;
            } else if (this._query !== '') this._search('');
            else void this._toggle(false);
        }
        if (this._draft !== null) {
            if (event.key === 'Enter' && event.composedPath().some(el => el instanceof HTMLInputElement)) {
                event.preventDefault();
                this._save();
            }
            return;
        }
        const rows = Array.from(panel.querySelectorAll<HTMLButtonElement>('.session'));
        const current = rows.findIndex(row => event.composedPath().includes(row));
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const index = event.key === 'ArrowDown' ? current + 1 : current - 1;
            if (index < 0) this._focusField();
            else rows[index]?.focus();
        }
        if (event.key === 'Enter' && event.composedPath().some(el => el instanceof HTMLInputElement)) {
            event.preventDefault();
            rows[0]?.click();
        }
    };

    private _revealResult() {
        const target = this._destination;
        this._destination = null;
        if (!target || target.owner !== this._draftOwner) return;
        const { item, query } = target;
        if (item.user_id !== this.userId || item.flow_id !== this._chat.flowId
            || item.branch_id !== this._chat.client?.target.branchId || item.context_id !== this._active) return;
        this._query = query;
        if (!item.match_task_id) return;
        this._chat.store.revealTaskId = item.match_task_id;
        this._chat.store.emitChange();
    }

    private _isCurrent(item: ChatSession) {
        return item.context_id === this._active && item.flow_id === this._chat.flowId
            && item.branch_id === this._chat.client?.target.branchId;
    }

    private _select(item: ChatSession) {
        const current = this._isCurrent(item);
        const open = () => {
            this._destination = { item, query: this._query, owner: this._draftOwner };
            if (this._drawer) void this._toggle(false);
            if (current) this._revealResult();
            else this.dispatchEvent(new CustomEvent('flow-ui-session-select', { detail: item }));
        };
        if (current) open();
        else void this.leaveAfterSave(open);
    }

    private _browseProject(id: string | null) {
        this._browse = id === this._projectId ? undefined : id;
        this._projectError = false;
        this._items = [];
        this._search('');
    }

    private async _change(change: ProjectChange) {
        const client = this._chat.client;
        if (!client || this._saving) return;
        const request = new AbortController();
        this._saving = request;
        this._projectError = false;
        try {
            await client.sessions.changeProject(change, request.signal);
            if (request.signal.aborted || client !== this._chat.client) return;
            this._draft = null;
            this._browse = undefined;
            this._search('');
        } catch (error) {
            if (!request.signal.aborted) {
                this._projectError = true;
                this._reportError(error);
                this._actions = null;
                this._move = null;
                this._draft = null;
                this._rename = null;
                await this._load(0);
            }
        } finally {
            if (request === this._saving) this._saving = null;
        }
    }

    private _save() {
        const name = this._draft?.trim();
        if (!name || name.length > 100) return;
        const target = this._rename;
        if (target?.revision) void this._change({ action: 'rename', project_id: target.project_id, revision: target.revision, name });
        else void this._start(null, name);
    }

    private _projectList(locale: string) {
        const labelFor = (key: string) => flowUIText(locale, key);
        const disabled = !!this._saving || !this._active || (this._projectId === undefined && !!this._request);
        const row = (project: ChatProject | null) => {
            const id = project?.project_id ?? null;
            const name = project?.name ?? labelFor('project_none');
            const open = !!project && this._actions?.project_id === id;
            const revision = project?.revision;
            return html`<div class="entry"><button class="project"
                title=${name} aria-current=${this._projectId === id ? 'true' : nothing} aria-pressed=${this._listedProject === id} ?disabled=${disabled}
                @click=${() => this._browseProject(id)}>
                ${flowUIGlyph('folder', 17)}<span dir="auto">${name}</span>
                ${this._projectId === id ? html`<i class="dot"></i>` : nothing}
            </button>
            ${project && revision ? html`<button class="options" aria-expanded=${open} ?disabled=${disabled}
                aria-label=${labelFor('project_actions') + ' · ' + name}
                @click=${() => { this._actions = open ? null : project; this._move = null; this._draft = this._rename = null; }}>…</button>` : nothing}
            </div>
            ${project && open && revision ? html`<div class="actions">
                ${!project.archived ? html`<button class="rename" @click=${async () => {
                    this._rename = project;
                    this._actions = null;
                    this._draft = name;
                    await this.updateComplete;
                    this._focusField('.name');
                }}>${labelFor('project_rename')}</button>` : nothing}
                <button class="archive" ?disabled=${disabled} @click=${() => this._change({
                    action: project.archived ? 'restore' : 'archive', project_id: project.project_id, revision,
                })}>${labelFor(project.archived ? 'project_restore' : 'project_archive')}</button>
            </div>` : nothing}`;
        };
        const archive = this._projects.filter(project => project.archived);
        const saveLabel = labelFor(this._rename ? 'project_save' : 'project_create');
        return html`<div class="projects">
            <div class="group"><h3>${labelFor('projects')}</h3>
                <button class="add" aria-label=${labelFor('project_new')} title=${labelFor('project_new')} ?disabled=${disabled}
                    @click=${async () => {
                        this._rename = null;
                        this._actions = null;
                        this._move = null;
                        this._draft = '';
                        await this.updateComplete;
                        requestAnimationFrame(() => this._focusField('.name'));
                    }}>${flowUIGlyph('plus', 17)}</button>
            </div>
            ${this._draft === null ? nothing : html`<div class="draft">
                <platform-field class="name" mode="edit" input-type="text" pill-density="compact"
                    .value=${this._draft} .placeholder=${labelFor('project_name')}
                    @change=${(event: CustomEvent<{value: string}>) => { this._draft = event.detail.value; }}></platform-field>
                <button class="save" aria-label=${saveLabel} ?disabled=${disabled || !this._draft.trim() || this._draft.trim().length > 100}
                    @click=${this._save}>${flowUIGlyph('check')}</button>
                <button aria-label=${labelFor('project_cancel')} @click=${() => { this._draft = null; }}>${flowUIGlyph('close')}</button>
            </div>`}
            ${this._projects.filter(project => !project.archived).map(row)}
            ${row(null)}
            ${archive.length ? html`<details><summary>${labelFor('project_archived')} · ${archive.length}</summary>${archive.map(row)}</details>` : nothing}
        </div>`;
    }

    private _highlight(text: string, query: string) {
        const index = text.toLowerCase().indexOf(query);
        if (!query || index < 0) return text;
        return html`${text.slice(0, index)}<mark>${text.slice(index, index + query.length)}</mark>${text.slice(index + query.length)}`;
    }

    private _list(locale: string) {
        const labelFor = (key: string) => flowUIText(locale, key);
        const query = this._query.trim().toLowerCase();
        const today = new Date();
        today.setHours(0, 0, 0, 0);
        const yesterday = new Date(today);
        yesterday.setDate(today.getDate() - 1);
        const time = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' });
        const day = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short' });
        const groups = new Map<string, { item: ChatSession; at: number }[]>();
        for (const item of this._items) {
            const at = instantMilliseconds(item.last_activity);
            const group = at >= today.getTime() ? 'sessions_today' : at >= yesterday.getTime() ? 'sessions_yesterday' : 'sessions_earlier';
            const rows = groups.get(group);
            if (rows) rows.push({ item, at });
            else groups.set(group, [{ item, at }]);
        }
        const next = this._next;
        const failed = this._failedAt;
        return html`<div class="list" aria-busy=${this._request !== null}>
            ${query && !this._waiting && !this._request && !failed && groups.size ? html`<div class="count" role="status">${labelFor('sessions_found')} · ${this._total}</div>` : nothing}
            ${Array.from(groups, ([group, rows]) => html`
                <h3>${labelFor(group)}</h3>
                ${repeat(rows, ({ item }) => item.session_id, ({ item, at }) => {
                    const title = sessionLabel(item, locale);
                    const project = this._projects.find(p => p.project_id === item.project_id);
                    const source = [project?.name ?? labelFor('project_none'), item.flow_name, item.branch_id === 'default' ? '' : item.branch_id].filter(Boolean).join(' · ');
                    const targets = this._projects.filter(p => p.revision && !p.archived && p.project_id !== item.project_id);
                    const moving = this._move?.session_id === item.session_id;
                    return html`<div class="entry"><button class="session" title=${title}
                        aria-current=${this._isCurrent(item) ? 'page' : nothing}
                        @click=${() => this._select(item)}>
                        <span>${this._highlight(title, query)}</span>
                        <time datetime=${item.last_activity}>${at >= today.getTime() ? time.format(at) : day.format(at)}</time>
                        ${query && item.snippet ? html`<span class="excerpt">${this._highlight(item.snippet, query)}</span>` : nothing}
                        ${query || item.flow_id !== this._chat.flowId || item.branch_id !== this._chat.client?.target.branchId
                            ? html`<span class="source">${source}</span>` : nothing}
                    </button>
                    ${targets.length ? html`<button class="options move" aria-expanded=${moving}
                        aria-label=${labelFor('project_move') + ' · ' + title}
                        @click=${() => { this._move = moving ? null : item; this._actions = null; this._draft = this._rename = null; }}>…</button>` : nothing}
                    </div>
                    ${moving ? html`<div class="actions">
                        <small>${labelFor('project_move_hint')}</small>
                        ${targets.map(p => html`<button ?disabled=${!!this._saving} @click=${() => p.revision && this._change({
                            action: 'move', flow_id: item.flow_id, context_id: item.context_id,
                            previous_project_id: item.project_id, project_id: p.project_id, revision: p.revision,
                        })}>${flowUIGlyph('folder', 15)} ${p.name}</button>`)}
                    </div>` : nothing}`;
                })}`)}
            ${failed !== null ? html`<p role="alert">${labelFor('sessions_error')}</p>
                <button class="more" @click=${() => this._load(failed)}>${labelFor('sessions_retry')}</button>`
            : this._waiting || this._request !== null || this._scope === '' ? renderSkeletonRows(3, labelFor('loading_interface'))
            : html`${groups.size === 0 ? html`<p role="status">${labelFor(query ? 'sessions_no_results' : 'sessions_empty')}</p>` : nothing}
                ${next !== null ? html`<button class="more" @click=${() => this._load(next)}>${labelFor('sessions_more')}</button>` : nothing}`}
        </div>`;
    }

    private async _changeFolder(action: 'pick' | 'revoke', apply: () => Promise<void>) {
        if (this._folderAction) return;
        this._folderAction = action;
        try {
            await apply();
        } finally {
            this._folderAction = null;
            await this.updateComplete;
            this.renderRoot.querySelector<HTMLButtonElement>('.context .folder')?.focus();
        }
    }

    private _access({ folder, access }: LocalWorkspace) {
        const locale = resolveFlowUILocale(this.locale);
        const revoke = access?.revoke;
        const active = access?.options.find(option => option.active);
        if (!folder || !access || !active) return nothing;
        const project = this._projects.find(item => item.project_id === this._projectId);
        return html`<button class="access" aria-haspopup="dialog" title=${active.hint}
            aria-label=${access.title + ' · ' + active.label} ?disabled=${this._folderAction !== null}
            @click=${() => this.renderRoot.querySelector<HTMLDialogElement>('.access-panel')?.showModal()}>
            ${flowUIGlyph('lock', 14)}<span>${active.label}</span>${flowUIGlyph('chevron-down', 14)}
        </button>
        <dialog class="access-panel" aria-labelledby="access-heading">
            <div class="group"><h2 id="access-heading">${access.title}</h2>
                <button aria-label=${flowUIText(resolveFlowUILocale(this.locale), 'project_cancel')}
                    @click=${(e: Event) => (e.currentTarget as HTMLElement).closest('dialog')?.close()}>${flowUIGlyph('close')}</button>
            </div>
            <p dir="auto">${project ? project.name + ' · ' : nothing}${folder}</p>
            ${access.options.map(option => html`<button aria-pressed=${option.active}
                @click=${(e: Event) => {
                    (e.currentTarget as HTMLElement).closest('dialog')?.close();
                    if (!option.active) void option.select();
                }}>
                <span>${option.label}<small>${option.hint}</small></span>
                ${option.active ? flowUIGlyph('check') : nothing}
            </button>`)}
            ${revoke ? html`<button class="revoke" @click=${(event: Event) => {
                (event.currentTarget as HTMLElement).closest('dialog')?.close();
                void this._changeFolder('revoke', revoke);
            }}>
                <span>${flowUIText(locale, 'workspace_revoke')}<small>${flowUIText(locale, 'workspace_revoke_hint')}</small></span>
            </button>` : nothing}
        </dialog>`;
    }

    private async _reviewChanges(workspace: LocalWorkspace) {
        if (!workspace.repository) return;
        // The host recreates its view props on permission updates. The captured
        // operation itself validates the folder revision before calling IPC.
        const { _scope: scope, _active: session, _projectId: project } = this;
        const current = () => this.isConnected && this._scope === scope && this._active === session
            && this._projectId === project && this.workspace?.repository && this.workspace.folder === workspace.folder;
        try {
            const { WorkspaceRepository } = await import('./flow-ui-workspace-repository.js');
            if (!current()) return;
            if (!this._repository) {
                this._repository = new WorkspaceRepository(this);
                this.requestUpdate();
            }
            await this.updateComplete;
            if (current()) this._repository.open(workspace.repository);
        } catch (error) {
            this._reportError(error);
        }
    }

    private _folder(locale: string, workspace: LocalWorkspace) {
        const { folder, branch } = workspace;
        const labelFor = (key: string) => flowUIText(locale, key);
        const pending = this._folderAction === null ? null
            : labelFor(this._folderAction === 'pick' ? 'workspace_choose_pending' : 'workspace_revoking');
        const label = folder === null ? labelFor('workspace_pick') : labelFor('workspace_change');
        const hint = folder === null ? labelFor('workspace_none') : `${folder}\n${labelFor('workspace_scope')}`;
        const name = folder === null ? label : folder.replace(/[\\/]+$/, '').split(/[\\/]/).at(-1);
        const review = branch ? labelFor('repo_title') + ' · ' + branch : labelFor('repo_title');
        return html`<div class="context">
            <span class="device">${flowUIGlyph('monitor')}${labelFor('workspace_computer')}</span>
            <button class="folder" title=${hint} aria-label=${label} aria-description=${hint}
                ?disabled=${this._folderAction !== null} aria-busy=${this._folderAction !== null} @click=${() => this._changeFolder('pick', workspace.pick)}>
                ${flowUIGlyph('folder')}<span dir="auto">${pending ?? (name === '' ? folder : name)}</span>
                ${flowUIGlyph('chevron-down', 14)}
            </button>
            ${this._access(workspace)}
            ${workspace.repository ? html`<button class="branch" title=${review} aria-label=${review} aria-haspopup="dialog"
                @click=${() => this._reviewChanges(workspace)}>${flowUIGlyph('git-branch', 14)}<span>${labelFor('repo_changes')}</span>
            </button>${this._repository?.render(locale, workspace.repository)}`
                : branch === null ? nothing : html`<span class="branch" title=${branch}>${flowUIGlyph('git-branch', 14)}<span>${branch}</span></span>`}
        </div>`;
    }

    private _recentConversation() {
        if (!this._active || this._query || this._browse !== undefined || this._document.visible
            || this._failedAt !== null || this._request || this._saving) return null;
        const chat = this._chat;
        if (!chat.sessionNavigation || chat.store.turnActive || chat.store.streaming || chat.store.orderedTasks().length) return null;
        return this._items.find(row => row.context_id !== this._active && row.user_id === this.userId
            && row.flow_id === chat.flowId && row.branch_id === chat.client?.target.branchId
            && row.project_id === this._projectId);
    }

    override render() {
        const locale = resolveFlowUILocale(this.locale);
        const recent = this._recentConversation();
        const labelFor = (key: string) => flowUIText(locale, key);
        const covered = this._document.coversChat(this._compact);
        const overlay = !covered && this._drawer;
        const inPanel = this._visible && !this._floating;
        const rail = inPanel ? Math.round(Math.max(244, Math.min(280, this._width * 0.19))) : 0;
        const title = this.workspace && !recent ? this._sessionTitle : '';
        const current = this._projects.find(project => project.project_id === this._projectId);
        const showProject = (!this._visible || this._browse !== undefined) && current;
        const inlineResume = this.workspace && recent && inPanel && !showProject;
        const tools = this.compactTools || (this.workspace && this.querySelector('platform-flow-ui[data-chrome="minimal"]'));
        const resume = recent ? html`<button class="resume-session" data-action="resume-session"
            @click=${() => this._select(recent)}>
            ${flowUIGlyph('rotate-ccw', 16)}
            <strong>${labelFor('sessions_resume')}</strong>
            <span dir="auto">${sessionLabel(recent, locale)}</span>
            ${flowUIGlyph('chevron-right', 15)}
        </button>` : nothing;
        const project = showProject ? html`<button class="current-project" title=${showProject.name} @click=${() => this._toggle(true)}>
            ${flowUIGlyph('folder', 15)}<span dir="auto">${showProject.name}</span>${flowUIGlyph('chevron-down', 13)}
        </button>` : nothing;
        const toggle = html`<button class="toggle" aria-expanded=${this._visible}
            aria-label=${labelFor(this._visible ? 'sessions_close' : 'sessions_open')}
            title=${labelFor(this._visible ? 'sessions_close' : 'sessions_open')}
            @click=${() => this._toggle(!this._visible)}>${flowUIGlyph('panel-left', 18)}</button>`;
        const label = this.createSessionLabel === undefined ? labelFor('sessions_new') : this.createSessionLabel;
        const listed = this._projects.find(project => project.project_id === this._listedProject);
        const destination = this._browse === undefined ? '' : listed?.name ?? labelFor('project_none');
        const action = destination ? label + ' · ' + destination : label;
        const inSidebar = overlay || (inPanel && !!this.workspace);
        const labeled = inSidebar || (!this.workspace && !this._document.visible && this._width - rail >= 800);
        const create = html`<platform-button data-action="reset-context" variant=${labeled ? 'secondary' : 'ghost'}
            ?block=${inSidebar} ?toolbar=${!inSidebar} density=${inSidebar ? 'default' : 'compact'}
            ?icon-only=${!labeled} aria-label=${action} title=${destination ? action : this.createSessionHint ?? label}
            ?disabled=${!this._active || !!this._saving || this._projectId === undefined || !!listed?.archived}
            @click=${() => { if (this._listedProject !== undefined) void this._start(this._listedProject); }}>
            ${flowUIGlyph('plus', 18)}${labeled ? html`<span class="new-label">${action}</span>` : nothing}
        </platform-button>`;
        return html`
            ${overlay ? html`<div class="shade" ?data-closing=${this._closing} @click=${() => this._toggle(false)}></div>` : nothing}
            ${this._visible ? html`<aside style=${styleMap({width: inPanel ? rail + 'px' : undefined})} ?data-closing=${this._closing} ?inert=${covered || this._closing} class=${overlay ? 'overlay' : ''} aria-label=${labelFor('sessions_title')}>
                <div class="heading">${toggle}<h2>${labelFor('sessions_title')}</h2>
                    <button title=${labelFor('sessions_refresh')} aria-label=${labelFor('sessions_refresh')} ?disabled=${this._request !== null || !this._active}
                        @click=${() => this._load(0)}>${flowUIGlyph('refresh')}</button>
                </div>
                ${inSidebar ? create : nothing}
                <platform-field class="search" aria-keyshortcuts="Control+k Meta+k" mode="edit" input-type="search" pill-density="compact"
                    .value=${this._query} .placeholder=${labelFor('sessions_search')}
                    @change=${(event: CustomEvent<{value: string}>) => { this._search(event.detail.value); }}>
                    <span slot="prefix">${flowUIGlyph('search', 16)}</span>
                    ${this._query ? nothing : html`<kbd slot="suffix" aria-hidden="true">${navigator.userAgent.includes('Macintosh') ? '⌘ K' : 'Ctrl K'}</kbd>`}
                </platform-field>
                ${this._projectError ? html`<p role="alert">${labelFor('project_conflict')}</p>` : nothing}
                ${this._query.trim() ? nothing : this._projectList(locale)}
                ${this._list(locale)}
                <slot name="account"></slot>
            </aside>` : nothing}
            <div class="work-area" ?inert=${overlay}>
                <section ?data-local=${!!this.workspace} ?data-folded=${!!tools && !this._toolsOpen}
                    ?inert=${overlay || covered}>
                    <header ?data-session=${!!title || !!inlineResume}>
                        ${inPanel ? nothing : toggle}
                        <slot name="toolbar"></slot>
                        ${this.workspace && showProject ? project
                            : title ? html`<strong class="session-title" dir="auto" title=${this._visible ? nothing : title}>${title}</strong>` : nothing}
                        ${inlineResume ? resume : nothing}
                        ${inSidebar ? nothing : create}
                        <slot name="actions"></slot>
                        ${tools ? html`<platform-button class="tools" toolbar density="compact" variant="ghost" icon-only
                            aria-label=${labelFor('chat_tools')} title=${labelFor('chat_tools')} aria-expanded=${String(this._toolsOpen)}
                            @click=${() => { this._toolsOpen = !this._toolsOpen; }}>
                            ${flowUIGlyph('more-vert', 20)}
                        </platform-button>` : nothing}
                    </header>
                    <div class="session-info">
                        ${this._toolsOpen ? html`<slot name="utilities" @click=${() => { this._toolsOpen = false; }}></slot>` : nothing}
                        ${this._projectError && !this._visible ? html`<p role="alert">${labelFor('project_conflict')}</p>` : nothing}
                        ${this.workspace ? nothing : project}
                        ${inlineResume ? nothing : resume}
                    </div>
                    <slot @flow-ui-submit-start=${() => this.requestUpdate()}
                        @platform-document-request=${(event: CustomEvent<unknown>) => this._document.open(event, this._chat.client)}
                        @flow-ui-opening=${() => { this._document.reset(); this._openScope(); this._projects = []; }}
                        @flow-ui-ready=${this._ready}
                        @flow-ui-submit-end=${() => { this.requestUpdate(); if (this._visible || this.workspace) void this._load(0); }}></slot>
                    ${this.workspace === null || this._projectId === undefined ? nothing : this._folder(locale, this.workspace)}
                </section>
                ${this._document.render(this._compact, this._width - rail)}
            </div>`;
    }
}

customElements.define('flow-ui-workspace', FlowUiWorkspace);

/** Toolbar actions are supplied through a slot by the signed-in host. */
export function leaveChatWorkspace(event: Event, leave: () => void) {
    const workspace = event.composedPath().find(node => node instanceof FlowUiWorkspace);
    if (!workspace) throw new Error('flow-ui-workspace: toolbar must belong to a workspace');
    return workspace.leaveAfterSave(leave);
}
