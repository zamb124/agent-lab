/**
 * office-file-actions-menu — kebab-меню действий над документом.
 */

import { menuItem, menuTrigger } from '@platform/lib/styles/shared/action-menu.styles.js';
import { actionMenu } from '../styles/office-shared.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class OfficeFileActionsMenu extends PlatformElement {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        menuOpen: { type: Boolean, attribute: 'menu-open', reflect: true },
        fileMissing: { type: Boolean, attribute: 'file-missing', reflect: true },
    }
    declare menuOpen: boolean;
    declare fileMissing: boolean;
;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                position: relative;
                display: inline-flex;
            }
            .trigger { ${menuTrigger} }
            .trigger:hover,
            :host([menu-open]) .trigger {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
            }
            .menu { ${actionMenu} }
            .item { ${menuItem} }
            .item:hover {
                background: var(--glass-solid-medium);
            }
            .item.danger {
                color: var(--error);
            }
        `,
    ];

    constructor() {
        super();
        this.menuOpen = false;
        this.fileMissing = false;
        this._onDocClick = this._onDocClick.bind(this);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(document, 'click', this._onDocClick, true);
    }


    private _onDocClick(e: MouseEvent) {
        if (!this.menuOpen) return;
        const path = e.composedPath();
        if (path.includes(this)) return;
        this.menuOpen = false;
    }

    private _toggle(e: Event) {
        e.stopPropagation();
        this.menuOpen = !this.menuOpen;
    }

    private _emit(action: string) {
        this.menuOpen = false;
        this.emit('action', { action });
    }

    override render(): TemplateResult {
        return html`
            <button class="trigger" type="button" title=${this.t('list.colActions')} @click=${this._toggle}>
                <platform-icon name="more-vert" size="16"></platform-icon>
            </button>
            ${this.menuOpen ? html`
                <div class="menu" role="menu" @click=${(e: Event) => e.stopPropagation()}>
                    ${this.fileMissing ? '' : html`
                        <button class="item" type="button" role="menuitem" @click=${() => this._emit('open')}>
                            <platform-icon name="external-link" size="14"></platform-icon>
                            ${this.t('list.open')}
                        </button>
                        <button class="item" type="button" role="menuitem" @click=${() => this._emit('rename')}>
                            <platform-icon name="edit" size="14"></platform-icon>
                            ${this.t('list.rename')}
                        </button>
                        <button class="item" type="button" role="menuitem" @click=${() => this._emit('share')}>
                            <platform-icon name="link" size="14"></platform-icon>
                            ${this.t('access.menuShare')}
                        </button>
                    `}
                    <button class="item danger" type="button" role="menuitem" @click=${() => this._emit('delete')}>
                        <platform-icon name="trash" size="14"></platform-icon>
                        ${this.t('list.delete')}
                    </button>
                </div>
            ` : ''}
        `;
    }
}

customElements.define('office-file-actions-menu', OfficeFileActionsMenu);
