/**
 * office-catalog-context-menu — контекстное меню каталога в explorer tree.
 *
 * Пункты и клавиатура — платформенный `platform-menu`, слой — `platform-popover`
 * с якорем по координатам курсора, поэтому меню не обрезается деревом и не
 * уезжает за край экрана.
 *
 * Шлёт DOM-событие `ctx-action` с detail = { action, catalog }.
 */

import { html, css } from 'lit';
import { catalogActions } from './office-entry-actions-menu.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-menu.js';
import '@platform/lib/components/platform-popover.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class OfficeCatalogContextMenu extends PlatformElement {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        x: { type: Number },
        y: { type: Number },
        catalog: { type: Object, attribute: false },
        hasChildCatalogs: { type: Boolean, attribute: 'has-child-catalogs' },
        visible: { type: Boolean, reflect: true },
    }
    declare x: number;
    declare y: number;
    declare catalog: Record<string, unknown> | null;
    declare hasChildCatalogs: boolean;
    declare visible: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: contents;
            }
        `,
    ];

    constructor() {
        super();
        this.x = 0;
        this.y = 0;
        this.catalog = null;
        this.hasChildCatalogs = false;
        this.visible = false;
    }

    private _onSelect(event: CustomEvent<{ id?: unknown }>) {
        if (!this.catalog || typeof this.catalog !== 'object') {
            return;
        }
        this.emit('ctx-action', { action: event.detail.id, catalog: this.catalog });
    }

    override render(): TemplateResult {
        const items = this.catalog
            ? catalogActions(this.catalog, this.hasChildCatalogs, key => this.t(key), 'tree')
            : [];
        return html`
            <platform-popover
                trigger="manual"
                role="menu"
                placement="bottom-start"
                offset="2"
                .anchor=${{ x: this.x, y: this.y }}
                ?open=${this.visible && items.length > 0}
                @popover-dismiss=${() => this.emit('ctx-dismiss')}
            >
                <platform-menu compact .items=${items} @menu-select=${this._onSelect}></platform-menu>
            </platform-popover>
        `;
    }
}

customElements.define('office-catalog-context-menu', OfficeCatalogContextMenu);
