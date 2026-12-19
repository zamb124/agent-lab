import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { mobileStickyHeaderPageHeaderShellStyles } from '../../styles/shared/mobile-sticky-header.styles.js';
import { pageTitleStyles } from '../../styles/shared/page-title.styles.js';
import '../platform-icon.js';
import '../platform-breadcrumbs.js';
import { PlatformPopover } from '../platform-popover.js';
import { PageHeaderActions } from './page-header-actions.js';

export class PageHeader extends PlatformElement {
    static override properties: PropertyDeclarations = {
        title: { type: String },
        subtitle: { type: String },
        /** На mobile: "title" — только заголовок; "search" — слот toolbar-search */
        mobileToolbarMode: { type: String },
        breadcrumbLabel: { type: String, attribute: 'breadcrumb-label' },
    };
    declare title: string;
    declare subtitle: string;
    declare mobileToolbarMode: string;
    declare breadcrumbLabel: string;
    private readonly actions = new PageHeaderActions(this);

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        mobileStickyHeaderPageHeaderShellStyles,
        pageTitleStyles,
        css`
            :host {
                display: block;
                container: page-header / inline-size;
                min-width: 0;
                margin-bottom: var(--page-section-gap);
                flex-shrink: 0;
            }

            .header {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto auto;
                align-items: start;
            }
            .header-left {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }

            ::slotted(.page-header-leading-btn) {
                flex-shrink: 0;
                width: 40px;
                height: 40px;
                margin-top: 2px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--border-subtle);
                color: var(--text-secondary);
                cursor: pointer;
                box-sizing: border-box;
                padding: 0;
            }
            ::slotted(.page-header-leading-btn):hover {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
            }

            .title-section {
                flex: 1;
                min-width: 0;
            }

            .toolbar-search-host {
                flex: 1;
                min-width: 0;
                display: none;
                align-items: center;
            }

            .subtitle {
                grid-column: 1;
                font-size: var(--text-base);
                color: var(--text-secondary);
                margin: var(--space-1) 0 0;
                max-width: 66ch;
                line-height: var(--leading-normal);
                text-wrap: pretty;
            }

            ::slotted([slot="tools"]) {
                grid-area: 1 / 2;
                width: clamp(12rem, 26cqi, 28rem);
                align-self: center;
                margin-inline-start: var(--space-3);
                min-width: 0;
            }
            .actions {
                grid-area: 1 / 3 / 3;
                --action-share: 0.55;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin-inline-start: var(--space-3);
            }
            .header:not(:has(.subtitle)) .actions { align-self: center; }
            .actions[hidden], .more[hidden] { display: none; }
            .actions > slot::slotted(*) { flex: none; }
            .more {
                box-sizing: border-box;
                display: grid;
                place-items: center;
                flex: none;
                width: var(--page-header-action-size);
                height: var(--page-header-action-size);
                padding: 0;
                cursor: pointer;
                color: var(--text-primary);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-md);
            }
            .more:hover, .more[aria-expanded="true"] { background: var(--glass-solid-medium); }
            .overflow {
                max-width: calc(100vw - 2 * var(--space-4));
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-2);
            }
            .overflow ::slotted(*) { max-width: 100%; }
            /* На среднем острове поиск получает свою строку, оставляя заголовку место рядом с действиями. */
            @container page-header (min-width: 768px) and (max-width: 1023px) {
                ::slotted([slot="tools"]) {
                    grid-area: 3 / 1 / 4 / -1;
                    width: auto;
                    margin: var(--space-2) 0 0;
                }
            }
            @container page-header (max-width: 767px) {
                .header {
                    grid-template-columns: minmax(0, 1fr) fit-content(50%);
                    align-items: center;
                }
                .header-left { gap: var(--space-1); }
                .actions, .header-left {
                    --control-height: var(--page-header-action-size);
                    --control-height-compact: var(--page-header-action-size);
                    --button-height: var(--page-header-action-size);
                    --btn-padding: 0 var(--space-2);
                    --btn-font-size: var(--text-sm);
                    --platform-button-icon-radius: var(--radius-md);
                }
                /* В слоте приоритет внешнего CSS выше. Геометрию задаёт только шапка. */
                .actions ::slotted(button), .actions ::slotted(platform-button),
                .header-left ::slotted([slot="leading"]:is(button, platform-button)) {
                    box-sizing: border-box;
                    height: var(--page-header-action-size) !important;
                    min-height: var(--page-header-action-size) !important;
                    padding-block: 0 !important;
                    white-space: nowrap;
                    --platform-button-icon-size: var(--page-header-action-size);
                }
                .actions > slot::slotted(platform-button) { max-width: none; }
                .actions ::slotted([icon-only]), .header-left ::slotted([icon-only]) {
                    width: var(--page-header-action-size) !important;
                    min-width: var(--page-header-action-size) !important;
                    padding: 0 !important;
                }
                .title {
                    overflow: hidden;
                    text-overflow: ellipsis;
                    white-space: nowrap;
                }
                ::slotted(.page-header-leading-btn) {
                    margin-top: 0;
                    width: var(--control-height-compact);
                    height: var(--control-height-compact);
                }
                ::slotted([slot="tools"]) {
                    grid-area: 2 / 1 / 3 / -1;
                    width: auto;
                    margin: var(--space-1) 0 0;
                }
                .actions {
                    gap: var(--space-1);
                    grid-area: 1 / 2;
                    --action-share: 0.5;
                    margin-inline-start: var(--space-1);
                }
                .subtitle {
                    grid-column: 1 / -1;
                    max-width: 100%;
                    font-size: var(--text-sm);
                    line-height: 1.35;
                }
            }
            @media (max-width: 767px) {
                .title { font-size: var(--text-xl); }
                .title-section:has(+ .toolbar-search-host) {
                    display: none;
                }

                .toolbar-search-host {
                    display: flex;
                }

                .toolbar-search-host slot {
                    display: contents;
                }

                .toolbar-search-host ::slotted(*) {
                    flex: 1 1 0%;
                    min-width: 0;
                    min-height: var(--platform-mobile-sticky-header-row-min-height);
                    display: grid;
                    grid-template-columns: auto minmax(0, 1fr);
                    align-items: center;
                    gap: var(--space-2);
                    box-sizing: border-box;
                }
            }

        `,
    ];

    constructor() {
        super();
        this.title = '';
        this.subtitle = '';
        this.mobileToolbarMode = 'title';
        this.breadcrumbLabel = '';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this.updateComplete.then(() => {
            if (!this.isConnected) return;
            const row = this.renderRoot.querySelector<HTMLElement>('.header');
            const group = this.renderRoot.querySelector<HTMLElement>('.actions');
            const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.more');
            if (row && group && trigger) this.actions.connect(row, group, trigger);
        });
    }

    override disconnectedCallback(): void {
        this.actions.disconnect();
        super.disconnectedCallback();
    }

    private toggleActions(event: MouseEvent): void {
        const anchor = event.currentTarget;
        if (anchor instanceof HTMLElement) this.renderRoot.querySelector<PlatformPopover>('platform-popover')?.toggle(anchor);
    }

    private setExpanded(open: boolean): void {
        const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.more');
        trigger?.setAttribute('aria-expanded', String(open));
        if (open) {
            this.querySelector<HTMLElement>(':scope > :is([slot="overflow"], [slot="more"]):not([disabled])')?.focus();
        }
    }

    override render(): TemplateResult {
        return html`
            <div class="header-wrap">
                <slot name="breadcrumbs">
                    <platform-breadcrumbs .currentLabel=${this.breadcrumbLabel}></platform-breadcrumbs>
                </slot>
                <div class="header">
                    <div class="header-left">
                        <slot name="leading"></slot>
                        <div class="title-section">
                            <slot name="title"><h1 class="title">${this.title}</h1></slot>
                        </div>
                        ${this.mobileToolbarMode === 'search' ? html`
                            <div class="toolbar-search-host">
                                <slot name="toolbar-search"></slot>
                            </div>
                        ` : nothing}
                    </div>
                    <slot name="tools"></slot>
                    <div class="actions">
                        <slot name="actions"></slot>
                        <button type="button" class="more" hidden aria-expanded="false"
                            aria-label=${this.t('menu.more_actions', {}, 'platform')}
                            @click=${this.toggleActions}>
                            <platform-icon name="more-vertical" size="16"></platform-icon>
                        </button>
                        <platform-popover trigger="manual" placement="bottom-end"
                            @popover-open=${() => this.setExpanded(true)}
                            @popover-close=${() => this.setExpanded(false)}
                            @popover-dismiss=${(event: CustomEvent<{ reason: string }>) => {
                                if (event.detail.reason === 'escape') this.renderRoot.querySelector<HTMLButtonElement>('.more')?.focus();
                            }}
                            @click=${(event: MouseEvent) => {
                                if (event.currentTarget instanceof PlatformPopover) event.currentTarget.hide();
                            }}>
                            <div class="overflow">
                                <slot name="overflow"></slot>
                                <slot name="more"></slot>
                            </div>
                        </platform-popover>
                    </div>
                    ${this.subtitle ? html`<p class="subtitle">${this.subtitle}</p>` : nothing}
                </div>
            </div>
        `;
    }
}

customElements.define('page-header', PageHeader);
