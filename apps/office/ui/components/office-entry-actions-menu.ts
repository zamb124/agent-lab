/** One trigger for a file or a catalog, with the shared keyboard menu in the top layer. */
import { css, html, nothing, type PropertyValues } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { menuTrigger } from '@platform/lib/styles/shared/action-menu.styles.js';
import { surfaceActionStyles } from '@platform/lib/styles/shared/button.styles.js';
import { PlatformMenu, type PlatformMenuItem } from '@platform/lib/components/platform-menu.js';
import { PlatformPopover } from '@platform/lib/components/platform-popover.js';
import '@platform/lib/components/platform-icon.js';

/** The tree offers management commands only. The explorer also navigates and creates folders. */
function catalogActions(
    catalog: Record<string, unknown>,
    hasChildren: boolean,
    t: (key: string) => string,
    surface: 'tree' | 'explorer' | 'details',
): PlatformMenuItem[] {
    const owner = catalog.is_owner === true;
    const items: PlatformMenuItem[] = [];
    if (surface === 'explorer') items.push({ id: 'open', label: t('list.open'), icon: 'folder' });
    if (owner) {
        items.push({ id: 'edit', label: t('catalog_context_menu.edit'), icon: 'edit' });
        if (surface !== 'details') items.push({ id: 'access', label: t('catalog_context_menu.access'), icon: 'link' });
        if (catalog.company_visible !== true) {
            items.push({ id: 'members', label: t('catalog_context_menu.members'), icon: 'users' });
        }
        items.push({ id: 'rag', label: t('catalog_context_menu.rag'), icon: 'search' });
    }
    if (surface !== 'tree') {
        items.push({ id: 'create-subcatalog', label: t('tree.newSubcatalog'), icon: 'plus' });
    }
    if (owner) {
        items.push(
            { id: 'sep', kind: 'separator' },
            { id: 'delete', label: t('catalog_context_menu.delete'), icon: 'trash', danger: true,
                disabled: catalog.file_count !== 0 || hasChildren },
        );
    }
    return items;
}

export class OfficeEntryActionsMenu extends PlatformElement {
    static i18nNamespace = 'documents';

    static override properties = {
        menuOpen: { type: Boolean, attribute: 'menu-open', reflect: true },
        surface: { type: String },
        deleted: { type: Boolean },
        fileMissing: { type: Boolean, attribute: 'file-missing' },
        catalog: { attribute: false },
        hasChildCatalogs: { type: Boolean, attribute: 'has-child-catalogs' },
        entryLabel: { type: String, attribute: 'entry-label' },
    };

    declare menuOpen: boolean;
    declare surface: 'tree' | 'explorer' | 'details';
    private point?: { x: number; y: number } | undefined;
    declare deleted: boolean;
    declare fileMissing: boolean;
    declare catalog: Record<string, unknown> | null;
    declare hasChildCatalogs: boolean;
    declare entryLabel: string;

    static override styles = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host { display: inline-flex; }
            .trigger { ${menuTrigger} }
            .trigger[aria-expanded=true] {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
            }
        `,
    ];

    constructor() {
        super();
        this.menuOpen = false;
        this.surface = 'explorer';
        this.deleted = false;
        this.fileMissing = false;
        this.catalog = null;
        this.hasChildCatalogs = false;
        this.entryLabel = '';
    }

    openAt(x: number, y: number): void {
        this.point = { x, y };
        this.menuOpen = true;
        const popover = this.renderRoot.querySelector('platform-popover');
        if (popover instanceof PlatformPopover) popover.show(this.point);
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (!changed.has('menuOpen') || !this.menuOpen) return;
        const anchor = this.renderRoot.querySelector('button.trigger');
        const popover = this.renderRoot.querySelector('platform-popover');
        if (anchor instanceof HTMLButtonElement && popover instanceof PlatformPopover) popover.show(this.point ?? anchor);
    }

    private items(): PlatformMenuItem[] {
        if (this.catalog) return catalogActions(this.catalog, this.hasChildCatalogs, key => this.t(key), this.surface);
        if (this.deleted) return [
            { id: 'restore', label: this.t('trash.restore') },
            { id: 'delete', label: this.t('trash.deletePermanent'), icon: 'trash', danger: true },
        ];
        const actions: PlatformMenuItem[] = [];
        if (!this.fileMissing) {
            if (this.surface !== 'details') actions.push({ id: 'open', label: this.t('list.open'), icon: 'external-link' });
            actions.push({ id: 'rename', label: this.t('list.rename'), icon: 'edit' });
            if (this.surface !== 'details') actions.push({ id: 'share', label: this.t('access.menuShare'), icon: 'link' });
        }
        actions.push({ id: 'delete', label: this.t('list.delete'), icon: 'trash', danger: true });
        return actions;
    }

    private close(restore: boolean) {
        this.point = undefined;
        this.menuOpen = false;
        if (restore) this.renderRoot.querySelector<HTMLButtonElement>('button.trigger')?.focus({ preventScroll: true });
    }

    private onMenuSelect(event: CustomEvent<{ id: string }>) {
        event.stopPropagation();
        const action = event.detail.id;
        if (!this.menuOpen || !this.items().some(item => item.id === action && !item.kind && !item.disabled)) return;
        this.close(true);
        this.emit('action', { action });
    }

    override render() {
        const title = this.surface === 'tree' ? this.t('tree.catalogMenu')
            : this.surface === 'details' ? this.t('toolbar.moreActions') : this.t('list.colActions');
        const label = this.entryLabel ? `${title} · ${this.entryLabel}` : title;
        return html`
            <button class="trigger surface-action" type="button" title=${title} aria-label=${label}
                aria-haspopup="menu" aria-expanded=${String(this.menuOpen)}
                @click=${() => { if (this.menuOpen) this.close(false); else this.menuOpen = true; }}
                @keydown=${(event: KeyboardEvent) => {
                    if (event.key !== 'ArrowDown') return;
                    event.preventDefault();
                    this.menuOpen = true;
                }}>
                <platform-icon name="more-vert" size="16"></platform-icon>
            </button>
            ${this.menuOpen ? html`
                <platform-popover role="presentation" placement="bottom-end"
                    @popover-open=${() => {
                        const menu = this.renderRoot.querySelector('platform-menu');
                        if (menu instanceof PlatformMenu) menu.focusFirstItem();
                    }}
                    @popover-dismiss=${(e: CustomEvent<{ reason: string }>) => this.close(e.detail.reason === 'escape')}>
                    <platform-menu .items=${this.items()} aria-label=${label} @menu-select=${this.onMenuSelect}
                        @keydown=${(event: KeyboardEvent) => {
                            if (event.key === 'Tab') this.close(true);
                        }}></platform-menu>
                </platform-popover>
            ` : nothing}
        `;
    }
}

customElements.define('office-entry-actions-menu', OfficeEntryActionsMenu);
