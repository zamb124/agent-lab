/** Личная навигация полноэкранного Flow UI. Embed, оператор и редактор её не монтируют. */
import { html, nothing, type PropertyValues } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { repeat } from 'lit/directives/repeat.js';
import './platform-button.js';
import './fields/platform-field.js';
import { deepFindFocusable } from './fields/platform-field-shell.js';
import type { ChatProject, ChatSession } from '../flow-ui/runtime/session-page.js';
import { flowUIGlyph } from '../flow-ui/utils/glyph.js';
import { flowUIText, resolveFlowUILocale } from '../flow-ui/utils/text.js';
import { PlatformFlowUI } from '../flow-ui/components/platform-flow-ui.js';
import { workspaceStyles } from './flow-ui-workspace.styles.js';

export interface LocalWorkspace {
    folder: string | null;
    branch: string | null;
    pick: () => Promise<void>;
}

export class FlowUiWorkspace extends PlatformElement {
    static override styles = [PlatformElement.styles, workspaceStyles];
    static override properties = {
        createSessionLabel: { attribute: false }, createSessionHint: { attribute: false },
        userId: { attribute: 'user-id' },
        locale: { type: String },
        workspace: { attribute: false },
        _visible: { state: true }, _compact: { state: true },
        _projects: { state: true }, _projectId: { state: true }, _draft: { state: true },
        _saving: { state: true }, _projectError: { state: true }, _waiting: { state: true },
        _items: { state: true }, _query: { state: true },
        _request: { state: true }, _failedAt: { state: true },
        _active: { state: true }, _picking: { state: true },
    };

    declare createSessionLabel?: string;
    declare createSessionHint?: string;
    declare userId: string;
    declare locale: string;
    declare workspace: LocalWorkspace | null;
    declare private _visible: boolean;
    declare private _compact: boolean;
    declare private _items: ChatSession[];
    declare private _query: string;
    declare private _request: AbortController | null;
    declare private _failedAt: number | null;
    declare private _active: string;
    declare private _picking: boolean;
    declare private _projects: ChatProject[];
    declare private _projectId: string | null | undefined;
    declare private _draft: string | null;
    declare private _saving: AbortController | null;
    declare private _projectError: boolean;
    declare private _waiting: boolean;
    private _timer?: number;
    private _total = 0;
    private _destination: ChatSession | null = null;
    private _next: number | null = null;
    private _scope = '';
    private readonly _observer = new ResizeObserver(() => this._resize());

    constructor() {
        super();
        this.userId = '';
        this.locale = 'auto';
        this.workspace = null;
        this._visible = false;
        this._compact = true;
        this._projects = [];
        this._draft = null;
        this._saving = null;
        this._projectError = false;
        this._waiting = false;
        this._items = [];
        this._query = '';
        this._request = null;
        this._failedAt = null;
        this._active = '';
        this._picking = false;
    }

    override connectedCallback() {
        super.connectedCallback();
        this._resize();
        this._observer.observe(this);
        this.addEventListener('keydown', this._keys);
    }

    override disconnectedCallback() {
        this._observer.disconnect();
        window.clearTimeout(this._timer);
        this._saving?.abort();
        this._request?.abort();
        this._request = null;
        this._scope = '';
        this.removeEventListener('keydown', this._keys);
        super.disconnectedCallback();
    }

    private get _chat() {
        const chat = this.querySelector('platform-flow-ui');
        if (!(chat instanceof PlatformFlowUI)) throw new Error('flow-ui-workspace: chat required');
        return chat;
    }

    private _resize() {
        const compact = this.clientWidth < 900;
        if (compact === this._compact) return;
        this._compact = compact;
        this._visible = !compact;
    }

    protected override updated(changed: PropertyValues) {
        if (changed.has('userId') && this._scope !== '') this._ready();
        if (changed.has('_visible') && this._visible && this._active && !this._request && !this._waiting) void this._load(0);
    }

    private _activate(projectId?: string | null) {
        if (this._projectId === projectId) return;
        this._projectId = projectId;
        this.dispatchEvent(new CustomEvent('flow-ui-project-change', { detail: { projectId } }));
    }

    private _openScope() {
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
        this._next = null;
        this._failedAt = null;
        this._activate();
    }

    private _ready() {
        const chat = this._chat;
        const client = chat.client;
        if (!client) return;
        const scope = JSON.stringify([this.userId, chat.companyId, client.target.baseUrl, client.target.flowId, client.target.branchId]);
        if (this._scope !== scope) this._projects = [];
        this._scope = scope;
        this._openScope();
        this._active = chat.contextId;
        this._revealResult();
        if (this.userId && this._active) void this._load(0);
    }

    private _search(value: string) {
        this._query = value;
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

    private async _start(projectId: string | null, name?: string) {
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
            if (request.signal.aborted || this._chat.client !== client) return;
            const browsing = !name && projectId !== this._projectId;
            if (this._compact && !browsing) void this._toggle(false);
            await this._chat.startNewContext(id);
        } catch {
            if (!request.signal.aborted) this._projectError = true;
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
            const page = await client.sessions.listSessions(this.userId, this._query.trim(), offset, request.signal);
            if (request.signal.aborted) return;
            const rows = new Map((offset === 0 ? [] : this._items).map(row => [row.session_id, row]));
            for (const row of page.items) rows.set(row.session_id, row);
            this._items = [...rows.values()];
            this._next = page.next;
            this._total = page.total;
            this._projects = page.projects;
            this._activate(page.active);
            if (!offset) this.renderRoot.querySelector('.list')?.scrollTo(0, 0);
        } catch (error) {
            if (request.signal.aborted) return;
            this._failedAt = offset;
            this.dispatchEvent(new CustomEvent('flow-ui-error', { detail: { error }, bubbles: true, composed: true }));
        } finally {
            if (request === this._request) this._request = null;
        }
    }

    private _focusField(selector = '.search') {
        const field = this.renderRoot.querySelector(selector);
        if (field?.shadowRoot) deepFindFocusable(field.shadowRoot)?.focus();
    }

    private async _toggle(visible: boolean, search = false) {
        this._visible = visible;
        await this.updateComplete;
        if (visible && (search || !this._compact)) requestAnimationFrame(() => this._focusField());
        else this.renderRoot.querySelector<HTMLElement>('.toggle')?.focus({ preventScroll: true });
    }

    private readonly _keys = (event: KeyboardEvent) => {
        if (event.isComposing) return;
        if ((event.metaKey || event.ctrlKey) && event.code === 'KeyK' && !event.altKey && !event.shiftKey) {
            event.stopPropagation();
            event.preventDefault();
            void this._toggle(true, true);
            return;
        }
        if (!this._visible) return;
        const panel = this.renderRoot.querySelector('aside');
        if (!panel || !event.composedPath().includes(panel)) return;
        if (event.key === 'Escape') {
            event.preventDefault();
            if (this._draft !== null) this._draft = null;
            else if (this._query !== '') this._search('');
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
        const item = this._destination;
        this._destination = null;
        if (!item?.match_task_id || item.user_id !== this.userId || item.flow_id !== this._chat.flowId
            || item.context_id !== this._active) return;
        this._chat.store.revealTaskId = item.match_task_id;
        this._chat.store.emitChange();
    }

    private _select(item: ChatSession) {
        this._destination = item;
        if (this._compact) void this._toggle(false);
        if (item.context_id === this._active && item.flow_id === this._chat.flowId) {
            this._revealResult();
            if (this._query) this._search('');
            return;
        }
        this.dispatchEvent(new CustomEvent('flow-ui-session-select', { detail: item }));
    }

    private _save() {
        const name = this._draft?.trim();
        if (name && name.length <= 100) void this._start(null, name);
    }

    private _projectList(locale: string) {
        const labelFor = (key: string) => flowUIText(locale, key);
        const disabled = !!this._saving || !this._active || (this._projectId === undefined && !!this._request);
        const row = (id: string | null, name: string) => html`<button class="project"
            title=${name} aria-pressed=${this._projectId === id} ?disabled=${disabled}
            @click=${() => { if (this._projectId !== id) void this._start(id); }}>
            ${flowUIGlyph('folder', 17)}<span dir="auto">${name}</span>
            ${this._projectId === id ? html`<i class="dot"></i>` : nothing}
        </button>`;
        return html`<div class="projects">
            <div class="group"><h3>${labelFor('projects')}</h3>
                <button class="add" aria-label=${labelFor('project_new')} title=${labelFor('project_new')} ?disabled=${disabled}
                    @click=${async () => {
                        this._draft = '';
                        await this.updateComplete;
                        requestAnimationFrame(() => this._focusField('.name'));
                    }}>${flowUIGlyph('plus', 17)}</button>
            </div>
            ${this._draft === null ? nothing : html`<div class="draft">
                <platform-field class="name" mode="edit" input-type="text" pill-density="compact"
                    .value=${this._draft} .placeholder=${labelFor('project_name')}
                    @change=${(event: CustomEvent<{value: string}>) => { this._draft = event.detail.value; }}></platform-field>
                <button class="save" aria-label=${labelFor('project_create')} ?disabled=${disabled || !this._draft.trim() || this._draft.trim().length > 100}
                    @click=${this._save}>${flowUIGlyph('check')}</button>
                <button aria-label=${labelFor('project_cancel')} @click=${() => { this._draft = null; }}>${flowUIGlyph('close')}</button>
            </div>`}
            ${this._projects.map(project => row(project.project_id, project.name))}
            ${row(null, labelFor('project_none'))}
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
        const groups = new Map<string, ChatSession[]>();
        for (const item of this._items) {
            const date = typeof item.last_activity === 'string' ? new Date(item.last_activity) : null;
            const group = date && date >= today ? 'sessions_today' : date && date >= yesterday ? 'sessions_yesterday' : 'sessions_earlier';
            const rows = groups.get(group);
            if (rows) rows.push(item);
            else groups.set(group, [item]);
        }
        const next = this._next;
        const failed = this._failedAt;
        return html`<div class="list" aria-busy=${this._request !== null}>
            ${query && !this._waiting && !this._request && !failed && groups.size ? html`<div class="count" role="status">${labelFor('sessions_found')} · ${this._total}</div>` : nothing}
            ${Array.from(groups, ([group, rows]) => html`
                <h3>${labelFor(group)}</h3>
                ${repeat(rows, item => item.session_id, item => {
                    const title = item.first_message?.trim() ? item.first_message.trim() : labelFor('sessions_untitled');
                    const date = typeof item.last_activity === 'string' ? new Date(item.last_activity) : null;
                    const project = this._projects.find(p => p.project_id === item.project_id);
                    const source = [project?.name ?? labelFor('project_none'), item.flow_name, item.branch_id === 'default' ? '' : item.branch_id].filter(Boolean).join(' · ');
                    return html`<button class="session" title=${title}
                        aria-current=${item.context_id === this._active && item.flow_id === this._chat.flowId ? 'page' : nothing}
                        @click=${() => this._select(item)}>
                        <span>${this._highlight(title, query)}</span>
                        ${date ? html`<time datetime=${date.toISOString()}>${date >= today ? time.format(date) : day.format(date)}</time>` : nothing}
                        ${query && item.snippet ? html`<span class="excerpt">${this._highlight(item.snippet, query)}</span>` : nothing}
                        ${query || item.flow_id !== this._chat.flowId || item.branch_id !== this._chat.client?.target.branchId
                            ? html`<span class="source">${source}</span>` : nothing}
                    </button>`;
                })}`)}
            ${failed !== null ? html`<p role="alert">${labelFor('sessions_error')}</p>
                <button class="more" @click=${() => this._load(failed)}>${labelFor('sessions_retry')}</button>`
            : this._waiting || this._request !== null || this._scope === '' ? html`<div class="loading" role="status" aria-label=${labelFor('loading_interface')}><i></i><i></i><i></i></div>`
            : html`${groups.size === 0 ? html`<p role="status">${labelFor(query ? 'sessions_no_results' : 'sessions_empty')}</p>` : nothing}
                ${next !== null ? html`<button class="more" @click=${() => this._load(next)}>${labelFor('sessions_more')}</button>` : nothing}`}
        </div>`;
    }

    private async _pick(workspace: LocalWorkspace) {
        if (this._picking) return;
        this._picking = true;
        try {
            await workspace.pick();
        } finally {
            this._picking = false;
        }
    }

    private _folder(locale: string, workspace: LocalWorkspace) {
        const { folder, branch } = workspace;
        const labelFor = (key: string) => flowUIText(locale, key);
        const label = folder === null ? labelFor('workspace_pick') : labelFor('workspace_change');
        const hint = folder === null ? labelFor('workspace_none') : `${folder}\n${labelFor('workspace_scope')}`;
        const name = folder === null ? label : folder.replace(/[\\/]+$/, '').split(/[\\/]/).at(-1);
        return html`<div class="context">
            <span class="device">${flowUIGlyph('monitor')}${labelFor('workspace_computer')}</span>
            <button class="folder" title=${hint} aria-label=${label} aria-description=${hint}
                ?disabled=${this._picking} aria-busy=${this._picking} @click=${() => this._pick(workspace)}>
                ${flowUIGlyph('folder')}<span dir="auto">${this._picking ? labelFor('workspace_choose_pending') : name === '' ? folder : name}</span>
                ${flowUIGlyph('chevron-down', 14)}
            </button>
            ${branch === null ? nothing : html`<span class="branch" title=${branch}>${flowUIGlyph('git-branch', 14)}<span>${branch}</span></span>`}
        </div>`;
    }

    override render() {
        const locale = resolveFlowUILocale(this.locale);
        const labelFor = (key: string) => flowUIText(locale, key);
        const overlay = this._compact && this._visible;
        const current = this._projects.find(project => project.project_id === this._projectId);
        const toggle = html`<button class="toggle" aria-expanded=${this._visible}
            aria-label=${labelFor(this._visible ? 'sessions_close' : 'sessions_open')}
            title=${labelFor(this._visible ? 'sessions_close' : 'sessions_open')}
            @click=${() => this._toggle(!this._visible)}>${flowUIGlyph('panel-left', 18)}</button>`;
        const label = this.createSessionLabel === undefined ? labelFor('sessions_new') : this.createSessionLabel;
        const create = html`<platform-button data-action="reset-context" variant=${this._visible ? 'secondary' : 'ghost'}
            ?block=${this._visible} density=${this._visible ? 'default' : 'compact'}
            ?icon-only=${!this._visible} aria-label=${label} title=${this.createSessionHint === undefined ? label : this.createSessionHint}
            ?disabled=${!this._active || !!this._saving || this._projectId === undefined}
            @click=${() => { if (this._projectId !== undefined) void this._start(this._projectId); }}>${flowUIGlyph('plus', 17)}${this._visible ? label : nothing}</platform-button>`;
        return html`
            ${overlay ? html`<div class="shade" @click=${() => this._toggle(false)}></div>` : nothing}
            ${this._visible ? html`<aside class=${overlay ? 'overlay' : ''} aria-label=${labelFor('sessions_title')}>
                <div class="heading">${toggle}<h2>${labelFor('sessions_title')}</h2>
                    <button title=${labelFor('sessions_refresh')} aria-label=${labelFor('sessions_refresh')} ?disabled=${this._request !== null || !this._active}
                        @click=${() => this._load(0)}>${flowUIGlyph('refresh')}</button>
                </div>
                ${create}
                <platform-field class="search" mode="edit" input-type="search" pill-density="compact"
                    .value=${this._query} .placeholder=${labelFor('sessions_search')}
                    @change=${(event: CustomEvent<{value: string}>) => { this._search(event.detail.value); }}>
                    <span slot="prefix">${flowUIGlyph('search', 16)}</span>
                </platform-field>
                ${this._projectError ? html`<p role="alert">${labelFor('project_error')}</p>` : nothing}
                ${this._query.trim() ? nothing : this._projectList(locale)}
                ${this._list(locale)}
                <slot name="account"></slot>
            </aside>` : nothing}
            <section ?inert=${overlay}>
                <header>${this._visible ? nothing : html`${toggle}${create}`}<slot name="toolbar"></slot></header>
                ${!this._visible && current ? html`<button class="current-project" @click=${() => this._toggle(true)}>
                    ${flowUIGlyph('folder', 15)}<span dir="auto">${current.name}</span>${flowUIGlyph('chevron-down', 13)}
                </button>` : nothing}
                <slot @flow-ui-opening=${() => { this._openScope(); this._projects = []; }}
                    @flow-ui-ready=${this._ready}
                    @flow-ui-submit-end=${() => { if (this._visible) void this._load(0); }}></slot>
                ${this.workspace === null || this._projectId === undefined ? nothing : this._folder(locale, this.workspace)}
            </section>`;
    }
}

customElements.define('flow-ui-workspace', FlowUiWorkspace);
