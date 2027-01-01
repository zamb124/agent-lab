/** Controlled workspace switcher. Only the owning service can commit a selection. */
import { css, html, nothing, type PropertyValues } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import type { ResourceController } from '../../base/use-resource.js';
import { requireNamespaceName, selectWorkspaceName, setPlatformNamespaceSelection } from '../../utils/platform-namespace.js';
import { menuItem } from '../../styles/shared/action-menu.styles.js';
import { PlatformMenu, type PlatformMenuItem } from '../platform-menu.js';
import '../platform-modal-search-field.js';
import '../platform-popover.js';
import '../platform-icon.js';
import '../platform-spinner.js';

export interface WorkspaceOption {
    name: string;
    title: string;
}

export function workspaceOptions(items: readonly Record<string, unknown>[], companyId: string): WorkspaceOption[] {
    return items.flatMap(item => {
        if (item.company_id !== undefined && item.company_id !== companyId) return [];
        if (item.kind !== undefined && item.kind !== 'company_workspace') return [];
        const name = requireNamespaceName(item.name);
        const title = typeof item.title === 'string' ? item.title.trim() : '';
        return [{ name, title: title || name }];
    });
}

/** Reconcile only on a successful list response. A render or a filtered result must never switch scope. */
export function bindWorkspaceSelection(
    host: PlatformElement,
    resource: ResourceController,
    fallback: 'all' | 'first',
    pinned?: () => boolean,
) {
    host.useEvent(resource.resource.events.LIST_LOADED, () => {
        const state = host.bus.getState();
        const companyId = state.auth.user?.company_id;
        if (!companyId || pinned?.()) return;
        const selected = selectWorkspaceName(state);
        const options = workspaceOptions(resource.items, companyId);
        if (options.some(option => option.name === selected)) return;
        if (resource.items.length && !options.length) return;
        const next = fallback === 'all' ? '' : options[0]?.name;
        if (next !== undefined && next !== selected) setPlatformNamespaceSelection(companyId, next);
    });
}

export class PlatformSidebarNamespaceSelect extends PlatformElement {
    static override properties = {
        label: { type: String },
        value: { type: String },
        options: { attribute: false },
        companyId: { attribute: 'company-id' },
        allLabel: { attribute: 'all-label' },
        addTitle: { attribute: 'add-title' },
        editTitle: { attribute: 'edit-title' },
        disabled: { type: Boolean },
        loading: { type: Boolean },
        failed: { type: Boolean },
        inline: { type: Boolean, reflect: true },
        expanded: { state: true },
        query: { state: true },
    };
    declare label: string;
    declare value: string;
    declare options: readonly WorkspaceOption[];
    declare companyId: string;
    declare allLabel: string;
    declare addTitle: string;
    declare editTitle: string;
    declare disabled: boolean;
    declare loading: boolean;
    declare failed: boolean;
    declare inline: boolean;
    declare expanded: boolean;
    declare query: string;

    static override styles = [
        PlatformElement.styles,
        css`
            :host { display: block; min-width: 0; }
            :host(:not([inline])) { margin-block-end: var(--space-3); }
            .btn.trigger {
                max-width: 100%;
                padding: var(--space-1) var(--space-2);
                gap: calc(var(--space-3) / 2);
                border-radius: var(--radius-full);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                line-height: 1.35;
                color: var(--text-primary);
                background: transparent;
                --_hover: var(--glass-tint-subtle);
                --_press: var(--glass-tint-medium);
            }
            .trigger span { overflow: hidden; text-overflow: ellipsis; }
            .trigger platform-icon {
                flex: none;
                transition: transform var(--motion-duration-micro) var(--motion-ease-decelerate);
            }
            .trigger[aria-expanded="true"] platform-icon { transform: rotate(180deg); }
            @media (prefers-reduced-motion: reduce) {
                .trigger platform-icon { transition: none; }
            }
            .panel {
                box-sizing: border-box;
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-1);
                padding: var(--space-1);
            }
            platform-popover .panel { width: min(20rem, calc(100vw - var(--space-6))); }
            .search { padding: var(--space-1); }
            platform-menu {
                min-width: 0;
                max-height: min(20rem, 45dvh);
                overflow-y: auto;
                overscroll-behavior: contain;
                scroll-padding-block: var(--space-1);
            }
            :host([inline]) platform-menu { max-height: none; overflow: visible; }
            .feedback {
                display: flex;
                align-items: center;
                justify-content: center;
                flex-wrap: wrap;
                gap: var(--space-2);
                padding: var(--space-3);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                text-align: center;
            }
            .commands {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                padding: var(--space-1);
                grid-auto-rows: 1fr;
                border-top: 1px solid var(--border-subtle);
            }
            .command-icon {
                display: inline-grid;
                place-items: center;
                flex: none;
                width: var(--space-5);
                height: var(--space-5);
            }
            .panel:focus { outline: none; }
            .commands [data-command] {
                ${menuItem}
                font-family: inherit;
                text-align: start;
                overflow-wrap: anywhere;
                transition: var(--motion-transition-colors);
            }
            .commands [data-command]:is(:hover, :focus-visible) {
                background: var(--glass-tint-medium);
            }
            @media (pointer: coarse), (hover: none) {
                .commands [data-command] { min-height: var(--control-min-tap-target); }
            }
        `,
    ];

    constructor() {
        super();
        this.label = '';
        this.value = '';
        this.options = [];
        this.companyId = '';
        this.allLabel = '';
        this.addTitle = '';
        this.editTitle = '';
        this.disabled = false;
        this.loading = false;
        this.failed = false;
        this.inline = false;
        this.expanded = false;
        this.query = '';
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (this.disabled || changed.has('companyId') || changed.has('value') || changed.has('inline')) {
            this.expanded = false;
            this.query = '';
        }
    }

    override disconnectedCallback() {
        this.expanded = false;
        this.query = '';
        super.disconnectedCallback();
    }

    private get trigger() { return this.renderRoot.querySelector<HTMLButtonElement>('.trigger'); }
    private get choices() {
        return this.allLabel ? [{ name: '', title: this.allLabel }, ...this.options] : this.options;
    }

    private matchesQuery(): PlatformMenuItem[] {
        const query = this.query.trim().toLowerCase();
        const words = query.replace(/[\s_-]+/g, ' ');
        const rows: PlatformMenuItem[] = [];
        const choices = this.choices;
        const titles = new Set<string>();
        const duplicates = new Set<string>();
        for (const option of choices) {
            const title = option.title.toLowerCase();
            if (titles.has(title)) duplicates.add(title);
            titles.add(title);
        }
        for (const { name, title } of choices) {
            const id = name.toLowerCase();
            const text = title.toLowerCase();
            const titleMatch = text.includes(query);
            if (!titleMatch && !id.includes(query) && !id.replace(/[_-]+/g, ' ').includes(words)) continue;
            const row: PlatformMenuItem = { id: name, label: title, selected: this.value === name };
            if (name && text !== id && (duplicates.has(text) || !titleMatch)) row.description = name;
            // Keep the current workspace in view, even on page two. An explicit search wins.
            if (query && id === query) rows.unshift(row);
            else if (!query && row.selected && name) rows.splice(this.allLabel ? 1 : 0, 0, row);
            else rows.push(row);
        }
        return rows;
    }

    private close(restore = true) {
        this.expanded = false;
        this.query = '';
        if (restore) this.trigger?.focus({ preventScroll: true });
    }

    private choose(id: string) {
        if (this.disabled || this.failed || this.loading || (!this.inline && !this.expanded)) return;
        if (!this.choices.some(option => option.name === id)) return;
        this.close();
        if (this.value !== id) this.emit('change', { value: id });
        else if (this.inline) this.emit('dismiss-request', {});
    }

    private command(action: 'edit-request' | 'add-request') {
        if (this.disabled) return;
        this.close();
        this.emit(action, {});
    }

    private onQuery(event: CustomEvent<{ value: string }>) {
        event.stopPropagation();
        this.query = event.detail.value;
        const menu = this.renderRoot.querySelector('platform-menu');
        if (menu) menu.scrollTop = 0;
    }

    private onSearchKey(event: KeyboardEvent) {
        if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
        if (event.key === 'Enter') {
            event.preventDefault();
            if (event.repeat || !this.query.trim()) return;
            const first = this.matchesQuery()[0];
            if (first) this.choose(first.id);
            return;
        }
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
        const menu = this.renderRoot.querySelector('platform-menu');
        if (!(menu instanceof PlatformMenu)) return;
        event.preventDefault();
        if (event.key === 'ArrowUp') menu.focusLastItem();
        else menu.focusFirstItem();
    }

    private onOpen() {
        // The nested search field mounts after the popover. Do not steal focus from a quick pick.
        requestAnimationFrame(() => {
            const panel = this.renderRoot.querySelector<HTMLElement>('.panel');
            if (!this.expanded || !panel || panel.matches(':focus-within')) return;
            const search = panel.querySelector<HTMLElement>('platform-modal-search-field');
            const target = search && !matchMedia('(pointer: coarse)').matches ? search : panel;
            target.focus({ preventScroll: true });
        });
    }

    private onFocusOut(event: FocusEvent) {
        const next = event.relatedTarget;
        if (next instanceof Node && !this.renderRoot.contains(next)) this.close(false);
    }

    private renderList() {
        if (this.loading) return html`<div class="feedback" role="status">
            <platform-spinner size="xs" aria-hidden="true"></platform-spinner>
            ${this.t('workspace_switcher.loading', null, 'platform')}
        </div>`;
        if (this.failed) return html`<div class="feedback" role="alert">
            ${this.t('workspace_switcher.failed', null, 'platform')}
            <button type="button" class="btn btn-secondary sm" @click=${() => this.emit('retry-request', {})}>
                ${this.t('workspace_switcher.retry', null, 'platform')}
            </button>
        </div>`;
        if (!this.choices.length) return html`<div class="feedback" role="status">
            ${this.t('workspace_switcher.empty', null, 'platform')}
        </div>`;
        const items = this.matchesQuery();
        return html`
            <div class="search">
                <platform-modal-search-field layout="fill"
                    .value=${this.query} .placeholder=${this.t('workspace_switcher.search', null, 'platform')}
                    @change=${this.onQuery} @keydown=${this.onSearchKey}
                ></platform-modal-search-field>
            </div>
            <platform-menu radio .ariaLabel=${this.label} .items=${items}
                @menu-select=${(event: CustomEvent<{ id: string }>) => {
                    event.stopPropagation();
                    this.choose(event.detail.id);
                }}>
                <span slot="empty" role="status">${this.t('workspace_switcher.no_match', null, 'platform')}</span>
            </platform-menu>
        `;
    }

    private renderCommand(action: 'edit' | 'add', title: string) {
        // The pencil occupies 720/960 of its viewBox, the plus 560/960.
        return html`<button type="button" data-command=${action}
            @click=${() => this.command(action === 'edit' ? 'edit-request' : 'add-request')}>
            <span class="command-icon" aria-hidden="true">
                <platform-icon name=${action === 'edit' ? 'edit' : 'plus'} size=${action === 'edit' ? 18 : 20}></platform-icon>
            </span>${title}
        </button>`;
    }

    private panel() {
        const canEdit = this.editTitle && this.value && !this.failed && !this.loading
            && this.options.some(option => option.name === this.value);
        return html`<div class="panel" tabindex="-1">
            ${this.renderList()}
            ${this.addTitle || canEdit ? html`<div class="commands">
                ${canEdit ? this.renderCommand('edit', this.editTitle) : nothing}
                ${this.addTitle ? this.renderCommand('add', this.addTitle) : nothing}
            </div>` : nothing}
        </div>`;
    }

    override render() {
        if (this.inline) return this.panel();
        const title = this.choices.find(option => option.name === this.value)?.title || this.label;
        return html`
            <button class="btn trigger" type="button" ?disabled=${this.disabled}
                aria-haspopup="dialog" aria-expanded=${String(this.expanded)} aria-controls="workspaces"
                aria-label=${this.label === title ? title : `${this.label}, ${title}`} title=${title}
                data-namespace=${this.value}
                @click=${() => this.expanded ? this.close() : this.expanded = true}
                @keydown=${(event: KeyboardEvent) => {
                    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                        event.preventDefault();
                        this.expanded = true;
                    }
                }}>
                <span>${title}</span><platform-icon name="chevron-down" size="14" aria-hidden="true"></platform-icon>
            </button>
            <platform-popover id="workspaces" role="dialog" trigger="manual" placement="bottom-start"
                aria-label=${this.label} .anchor=${this.expanded ? this.trigger : null} ?open=${this.expanded}
                @popover-open=${this.onOpen}
                @popover-dismiss=${(event: CustomEvent<{ reason: string }>) => this.close(event.detail.reason === 'escape')}
                @focusout=${this.onFocusOut}>
                ${this.expanded ? this.panel() : nothing}
            </platform-popover>
        `;
    }
}

customElements.define('platform-sidebar-namespace-select', PlatformSidebarNamespaceSelect);
