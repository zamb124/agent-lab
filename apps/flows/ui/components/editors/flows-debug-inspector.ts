import { css, html, nothing, type PropertyDeclarations, type PropertyValues, type TemplateResult } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import '@platform/lib/components/platform-modal-search-field.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { Inspection } from '@platform/lib/codemirror/debugger.js';
import type { DebugPage, DebugPause, DebugValueInfo } from '@platform/lib/events/wire/flows.gen.js';

const GROUP_SIZE = 12;

class TreeState {
    readonly expanded = new Set<string>();
    readonly visible = new Map<string, number>();
    query = '';
}

type Path = DebugValueInfo['path'];
type Status = DebugValueInfo['status'] | 'outside' | 'missing' | 'unloaded' | 'index_missing';
interface Entry {
    path: Path;
    key: string;
    type: string;
    status: Status;
    raw: unknown;
    size: number | null;
    children: Entry[];
    cursor?: string | null | undefined;
    loading?: boolean;
    failed?: boolean;
    pending?: Entry | undefined;
    change: 'added' | 'changed' | null;
}

function makeEntry(info: DebugValueInfo, raw: unknown): Entry {
    return {
        key: JSON.stringify(info.path), path: info.path, cursor: info.cursor,
        raw, status: info.status, type: info.type_name,
        children: [], size: info.size ?? null, change: null,
    };
}

function read(root: unknown, path: Path): unknown {
    let value = root;
    for (const key of path) {
        if (!value || typeof value !== 'object' || !Object.hasOwn(value, key)) return undefined;
        value = Reflect.get(value, key);
    }
    return value;
}

function label(path: Path) {
    return path.map((part, i) => typeof part === 'number' || !/^[$_\p{ID_Start}][$\p{ID_Continue}]*$/u.test(part.toString())
        ? '[' + JSON.stringify(part) + ']' : (i ? '.' : '') + part).join('');
}

function display(entry: Entry, language: string) {
    const {raw, status, type, size} = entry;
    if (status === 'undefined') return 'undefined';
    if (status === 'numeric') return String(raw) + (type === 'bigint' ? 'n' : '');
    if (status === 'masked') return '•••';
    if (status !== 'value' && status !== 'partial') return '';
    if (raw === null) {
        if (status === 'partial') return '…';
        return language === 'python' ? 'None' : language === 'go' ? 'nil' : 'null';
    }
    if (typeof raw === 'boolean' && language === 'python') return raw ? 'True' : 'False';
    if (typeof raw === 'string') return JSON.stringify(raw) + (status === 'partial' ? '…' : '');
    if (typeof raw !== 'object') return String(raw);
    const nonempty = (size ?? entry.children.length) > 0 || entry.cursor;
    if (type === 'set' || type === 'frozenset') return type + (nonempty ? '(…)' : '()');
    const [left, right] = type === 'tuple' ? ['(', ')'] : Array.isArray(raw) ? ['[', ']'] : ['{', '}'];
    return left + (nonempty ? '…' : '') + right;
}

function itemCount(entry: Entry) {
    return entry.raw !== null && typeof entry.raw === 'object'
        ? entry.size ?? (entry.cursor ? undefined : entry.children.length) : undefined;
}

// The tree, the inline widgets and the hover all read one immutable pause.
export class DebugSnapshot extends EventTarget implements Inspection {
    readonly roots: Entry[] = [];
    readonly tree: TreeState;
    private readonly entries = new Map<string, Entry>();
    readonly pause: DebugPause;
    readonly language: string;

    constructor(pause: DebugPause, language: string, previous: DebugSnapshot | null,
        private readonly fetchPage?: (cursor: string) => Promise<DebugPage | null>) {
        super();
        this.pause = pause;
        this.language = language;
        const same = previous?.pause.call_id === pause.call_id
            && JSON.stringify(previous.pause.stack) === JSON.stringify(pause.stack);
        this.tree = same ? previous.tree : new TreeState();
        for (const info of pause.values) {
            const entry = makeEntry(info, read(pause.variables, info.path));
            const previousEntry = same ? previous.entries.get(entry.key) : undefined;
            const added = !previousEntry || previousEntry.status === 'unassigned';
            if (same && entry.status !== 'unassigned') {
                if (added) entry.change = 'added';
                else if (previousEntry.status !== entry.status || previousEntry.type !== entry.type
                    || previousEntry.size !== entry.size || JSON.stringify(previousEntry.raw) !== JSON.stringify(entry.raw)) {
                    entry.change = 'changed';
                }
            }
            this.entries.set(entry.key, entry);
        }
        for (const entry of this.entries.values()) {
            if (entry.path.length === 1) this.roots.push(entry);
            else this.entries.get(JSON.stringify(entry.path.slice(0, -1)))?.children.push(entry);
        }
        const rank = (e: Entry) => e.status === 'unassigned' ? 3
            : ['args', 'state'].includes(String(e.path[0])) ? 2 : e.change ? 0 : 1;
        this.roots.sort((a, b) => rank(a) - rank(b));
    }

    async load(parent: Entry) {
        if (!this.fetchPage || !parent.cursor || parent.loading) return;
        parent.loading = true;
        parent.failed = false;
        this.dispatchEvent(new Event('change'));
        try {
            const page = await this.fetchPage(parent.cursor);
            if (!page || page.pause_id !== this.pause.pause_id ||
                page.values.some(info => JSON.stringify(info.path.slice(0, -1)) !== parent.key)) {
                parent.failed = true;
                return;
            }
            for (const info of page.values) {
                const child = makeEntry(info, info.data);
                this.entries.set(child.key, child);
                parent.children.push(child);
            }
            parent.cursor = page.next_cursor;
        } catch (error) {
            if (!(error instanceof Error)) throw error;
            parent.failed = true;
        } finally {
            parent.loading = false;
            this.dispatchEvent(new Event('change'));
        }
    }

    hint(name: string) {
        const entry = this.entries.get(JSON.stringify([name]));
        if (!entry || entry.status === 'unassigned' || entry.status === 'unavailable') return null;
        const count = itemCount(entry);
        const text = count && entry.type ? entry.type + ' · ' + count : display(entry, this.language);
        const points = text.length > 38 ? Array.from(text) : null;
        return {text: points && points.length > 38 ? points.slice(0, 37).join('') + '…' : text, changed: Boolean(entry.change)};
    }

    resolve(path: Path, outside: boolean, local = false): Entry | null {
        const first = path[0];
        let current = this.entries.get(JSON.stringify([first]));
        if (!current && !local) return null;
        if (!current || outside) {
            // A declaration in the editor is not proof of assignment. In particular
            // an absent root in a truncated frame must never look like null.
            return {
                path, key: JSON.stringify(path), status: outside ? 'outside' : this.pause.truncated ? 'partial' : 'unavailable',
                type: '', raw: null, size: null, children: [], change: null,
            };
        }
        for (const part of path.slice(1)) {
            if (current.status !== 'value' && current.status !== 'partial') return current;
            const key = typeof part === 'number' && part < 0 && this.language === 'python' && current.size != null
                ? current.size + part : part;
            const child: Entry | undefined = this.entries.get(JSON.stringify([...current.path, key]));
            if (!child) {
                const index = typeof key === 'number' && Array.isArray(current.raw);
                const beyond = index && current.size != null && (key < 0 || key >= current.size);
                const pending = !beyond && current.cursor ? current : undefined;
                const status = beyond ? 'index_missing' : pending ? 'unloaded'
                    : current.status === 'partial' ? 'partial' : index ? 'index_missing' : 'missing';
                return {...current, path, status, cursor: null, pending, raw: null, type: '', children: [], change: null};
            }
            current = child;
        }
        return current;
    }

    inspect(path: Path, outside: boolean, local: boolean) {
        const entry = this.resolve(path, outside, local);
        if (!entry) return null;
        const view = new FlowsDebugInspector();
        view.className = 'cm-debug-inspector';
        view.snapshot = this;
        view.focused = {path, outside, local};
        return view;
    }
}

class FlowsDebugInspector extends PlatformElement {
    static i18nNamespace = 'flows';
    static override properties: PropertyDeclarations = {
        snapshot: {attribute: false}, focused: {attribute: false},
    };
    declare snapshot: DebugSnapshot | null;
    declare focused?: {path: Path; outside: boolean; local: boolean};
    private unsubscribe?: () => void;
    private readonly hoverTree = new TreeState();

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        if (changed.has('snapshot')) {
            this.unsubscribe?.();
            if (this.snapshot) this.unsubscribe = this.useDomEvent(this.snapshot, 'change', () => this.requestUpdate());
        }
        const target = this.target();
        // Hovering a nested path fetches just its ancestors, never unrelated roots.
        const entry = target?.pending ?? target;
        if (entry?.cursor && !entry.failed && (target?.pending || !entry.children.length)) {
            const snapshot = this.snapshot;
            queueMicrotask(() => {
                if (this.isConnected && this.snapshot === snapshot) void snapshot?.load(entry);
            });
        }
    }

    private target() {
        return this.focused ? this.snapshot?.resolve(this.focused.path, this.focused.outside, this.focused.local) : null;
    }

    static override styles = css`
        :host { display: block; min-width: 0; white-space: normal; color: var(--text-primary); font: var(--text-xs)/1.5 var(--font-mono); }
        .filter { padding: var(--space-1) var(--space-2) var(--space-2); }
        .line { display: flex; gap: var(--space-2); align-items: baseline; flex-wrap: wrap; min-width: 0; padding: var(--space-1) var(--space-2); overflow-wrap: anywhere; }
        .line:hover { background: var(--glass-tint-medium); }
        .name { color: var(--text-primary); font-weight: 500; }
        .type { color: var(--text-purple); margin-inline-start: auto; }
        .count { color: var(--text-secondary); font-variant-numeric: tabular-nums; }
        .op, .note { color: var(--text-secondary); }
        .note { font-family: var(--font-sans); }
        .value { color: var(--accent); white-space: pre-wrap; user-select: text; }
        .number, .numeric { color: var(--warning); }
        .string { color: var(--success); }
        .changed { background: var(--accent-subtle); box-shadow: inset 2px 0 var(--accent); }
        .children { margin-inline-start: var(--space-3); border-inline-start: 1px solid var(--border-subtle); }
        details > summary::after { margin-inline-start: var(--space-1); align-self: center; }
        .note { padding-block: var(--space-1); }
        :host(.cm-debug-inspector) .line { padding-inline: 0; }
        :host(.cm-debug-inspector) .line:hover { background: transparent; }
        :host(.cm-debug-inspector) .name { color: var(--accent); }
        :host(.cm-debug-inspector) { font-size: var(--text-sm); max-width: min(32rem, 80vw); }
        .more { margin-inline: var(--space-2); color: var(--text-secondary); }
    `;

    private row(entry: Entry, root = false): TemplateResult {
        if (!this.snapshot) return html``;
        const {status, raw, change, children, key, path} = entry;
        const name = root ? label(path) : String(path.at(-1));
        const text = display(entry, this.snapshot.language);
        const count = itemCount(entry);
        const note = status === 'value' || status === 'numeric' || status === 'undefined' ? '' : this.t('code_editor.' + status);
        const body = html`
            <span class="name">${name}</span>
            ${text ? html`<span class="op">=</span><span class=${'value ' + (status === 'numeric' ? status : typeof raw)}>${text}</span>` : nothing}
            ${note ? html`<span class="note">${note}</span>` : nothing}
            ${change ? html`<span class="note">${this.t('code_editor.' + change)}</span>` : nothing}
            ${entry.type ? html`<span class="type">${entry.type}${count ? html`<span class="count"> · ${count}</span>` : nothing}</span>` : nothing}
        `;
        const classes = change && !this.focused ? 'line changed' : 'line';
        if (entry.pending) return html`<div class=${classes}>${body}</div>${this.more(entry.pending)}`;
        if (!children.length && !entry.cursor) return html`<div class=${classes}>${body}</div>`;
        const {expanded} = this.focused ? this.hoverTree : this.snapshot.tree;
        const open = root || expanded.has(key);
        return html`<details ?open=${open} @toggle=${(event: Event) => {
            if (!(event.target instanceof HTMLDetailsElement)) return;
            if (event.target.open && !children.length && !entry.failed) void this.snapshot?.load(entry);
            if (root) return;
            if (event.target.open) expanded.add(key);
            else expanded.delete(key);
            this.requestUpdate();
        }}>
            <summary class=${classes}>${body}</summary>
            ${open ? html`<div class="children">${this.rows(children, entry)}</div>` : nothing}
        </details>`;
    }

    private more(entry: Entry) {
        return html`<platform-button class="more" toolbar density="compact" variant="secondary"
            ?disabled=${entry.loading} @click=${() => this.snapshot?.load(entry)}>
            ${this.t('code_editor.' + (entry.failed ? 'page_retry' : entry.loading ? 'page_loading' : 'more'))}
        </platform-button>`;
    }

    private rows(entries: Entry[], parent?: Entry): TemplateResult {
        const key = parent?.key ?? '';
        if (!this.snapshot) return html``;
        const {visible} = this.focused ? this.hoverTree : this.snapshot.tree;
        const limit = visible.get(key) ?? GROUP_SIZE;
        return html`${repeat(entries.slice(0, limit), child => child.key, child => this.row(child))}
            ${entries.length > limit ? html`<platform-button class="more" toolbar density="compact" variant="secondary"
                @click=${() => { visible.set(key, limit + GROUP_SIZE); this.requestUpdate(); }}>
                ${this.t('code_editor.more')} · ${entries.length - limit}
            </platform-button>` : parent?.cursor ? this.more(parent) : nothing}`;
    }

    override render() {
        if (!this.snapshot) return html`<div class="line note" role="status">${this.t('code_editor.running')}</div>`;
        const target = this.target();
        if (target) return this.row(target, true);
        const {tree, roots} = this.snapshot;
        const query = tree.query.trim().toLowerCase();
        const matches = query ? roots.filter(item => String(item.path[0]).toLowerCase().includes(query)) : roots;
        return html`
            ${roots.length > GROUP_SIZE || tree.query ? html`
                <div class="filter">
                    <platform-modal-search-field layout="fill" .value=${tree.query}
                        placeholder=${this.t('code_editor.find_variable')}
                        @change=${(event: CustomEvent<{value: string}>) => {
                            tree.query = event.detail.value;
                            this.requestUpdate();
                        }}></platform-modal-search-field>
                </div>` : nothing}
            ${query && !matches.length ? html`<div class="line note" role="status">${this.t('code_editor.no_variables')}</div>` : this.rows(matches)}
            ${this.snapshot.pause.truncated ? html`<div class="note">${this.t('code_editor.partial')}</div>` : nothing}`;
    }
}

customElements.define('flows-debug-inspector', FlowsDebugInspector);
