import { menuItem } from '../../styles/shared/action-menu.styles.js';
import { countBadge } from '../../styles/shared/badge.styles.js';
import { DEFAULT_OFFSET } from '../../utils/floating-position.js';
import { MOBILE_MAX_WIDTH_PX } from '../../utils/viewport-breakpoints.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { mobileStickyHeaderPageHeaderShellStyles } from '../../styles/shared/mobile-sticky-header.styles.js';
import { pageHeaderActionFrame, pageHeaderCommand, pageHeaderIconCommand, surfaceActionStyles } from '../../styles/shared/button.styles.js';
import { pageTitleStyles } from '../../styles/shared/page-title.styles.js';
import '../platform-icon.js';
import '../platform-breadcrumbs.js';
import { PlatformPopover } from '../platform-popover.js';
import { PageHeaderActions } from './page-header-actions.js';

export class PageHeader extends PlatformElement {
    static override properties: PropertyDeclarations = {
        title: { type: String },
        subtitle: { type: String },
        count: { type: Number },
        descriptionOpen: { state: true },
        /** На mobile: "title" — только заголовок; "search" — слот toolbar-search */
        mobileToolbarMode: { type: String },
        breadcrumbLabel: { type: String, attribute: 'breadcrumb-label' },
    };
    declare title: string;
    declare subtitle: string;
    declare count?: number;
    private declare descriptionOpen: boolean;
    private readonly descriptionSize = new ResizeObserver(() => {
        requestAnimationFrame(() => {
            if (this.isConnected) this.fitDescription();
        });
    });
    declare mobileToolbarMode: string;
    declare breadcrumbLabel: string;
    private readonly actions = new PageHeaderActions(this);

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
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
                align-items: center;
            }
            .header-left {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }

            ::slotted([slot="leading"]) { flex: none; }

            .title-section {
                flex: 1;
                min-width: 0;
            }

            .count {
                ${countBadge}
                vertical-align: middle;
                letter-spacing: normal;
                color: var(--text-secondary);
                background: var(--glass-tint-medium);
            }

            .toolbar-search-host {
                flex: 1;
                min-width: 0;
                display: none;
                align-items: center;
            }

            .description {
                grid-column: 1 / -1;
                font-size: var(--text-base);
                color: var(--text-secondary);
                margin: var(--space-1) 0 0;
                max-width: 66ch;
                line-height: var(--leading-normal);
                text-wrap: pretty;
            }

            .subtitle { margin: 0; }
            .description-toggle { display: none; }

            ::slotted([slot="tools"]) {
                grid-area: 1 / 2;
                width: clamp(12rem, 26cqi, 28rem);
                align-self: center;
                margin-inline-start: var(--space-3);
                min-width: 0;
            }
            .actions {
                grid-area: 1 / 3;
                --action-share: 0.55;
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin-inline-start: var(--space-3);
            }

            .actions[hidden], .more[hidden] { display: none; }
            .actions > slot::slotted(*) { flex: none; }
            .actions > slot::slotted(platform-button),
            .header-left ::slotted(platform-button[slot="leading"]) {
                ${pageHeaderCommand}
            }
            .actions > slot::slotted(:is(button, a)),
            .header-left ::slotted(:is(button, a)[slot="leading"]) {
                ${pageHeaderActionFrame}
            }
            .actions > slot::slotted(a),
            .header-left ::slotted(a[slot="leading"]) {
                display: inline-flex;
                align-items: center;
                padding-inline: var(--space-3);
                background: var(--glass-solid-subtle);
                color: var(--text-primary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                text-decoration: none;
                white-space: nowrap;
            }
            .overflow ::slotted(a) {
                ${menuItem}
                text-decoration: none;
            }
            .header ::slotted(a:hover) { background-color: var(--glass-solid-medium); }
            .header ::slotted(a:focus-visible) { outline: var(--focus-outline); outline-offset: -2px; }
            .more {
                ${pageHeaderActionFrame}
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
                box-shadow: var(--platform-btn-edge);
                transition: var(--motion-transition-colors);
            }
            .more[aria-expanded="true"] { background-color: var(--glass-solid-medium); }
            :host([toolbar]) { --page-header-action-size: var(--toolbar-action-height); }
            @container page-header (min-width: 768px) {
                .header { --page-header-action-size: var(--toolbar-action-height); }
                .actions > slot::slotted(platform-button),
                .header-left ::slotted(platform-button[slot="leading"]) {
                    --btn-padding: 0 var(--space-3);
                }
            }
            @media (pointer: coarse), (hover: none) {
                :host, :host([toolbar]) { --page-header-action-size: var(--control-min-tap-target); }
            }
            .overflow {
                box-sizing: border-box;
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-1);
                min-inline-size: min(13rem, 80vw);
                max-inline-size: min(21rem, calc(100vw - 2 * var(--space-4)));
                padding: var(--space-1);
            }
            .overflow ::slotted(*) { max-width: 100%; }
            .overflow ::slotted(platform-button) { width: 100%; }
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
                }
                .header-left { gap: var(--space-1); }
                .actions, .header-left {
                    --control-height: var(--page-header-action-size);
                    --control-height-compact: var(--page-header-action-size);
                    --btn-padding: 0 var(--space-2);
                    --btn-font-size: var(--text-sm);
                }
                /* В слоте приоритет внешнего CSS выше. Геометрию задаёт только шапка. */
                .actions > slot::slotted(button), .actions > slot::slotted(platform-button),
                .header-left ::slotted([slot="leading"]:is(button, platform-button)) {
                    box-sizing: border-box;
                    height: var(--page-header-action-size) !important;
                    min-height: var(--page-header-action-size) !important;
                    padding-block: 0 !important;
                    white-space: nowrap;
                }
                .actions > slot::slotted(platform-button) { max-width: none; }
                .actions > slot::slotted(platform-button[icon]) {
                    ${pageHeaderIconCommand}
                }
                .actions > slot::slotted(platform-button[icon]),
                .actions > slot::slotted(:is(button, platform-button)[icon-only]),
                .header-left ::slotted(:is(button, platform-button)[icon-only]) {
                    width: var(--page-header-action-size) !important;
                    min-width: var(--page-header-action-size) !important;
                    padding: 0 !important;
                }
                .title {
                    font-size: var(--text-xl);
                    display: -webkit-box;
                    -webkit-box-orient: vertical;
                    -webkit-line-clamp: 3;
                    overflow: hidden;
                }
                ::slotted([slot="tools"]) {
                    grid-area: 3 / 1 / 4 / -1;
                    width: auto;
                    margin: var(--space-1) 0 0;
                }
                .actions {
                    gap: var(--space-1);
                    grid-area: 1 / 2;
                    --action-share: 0.5;
                    margin-inline-start: var(--space-1);
                }
                .description {
                    grid-row: 2;
                    max-width: 100%;
                    font-size: var(--text-sm);
                    line-height: 1.35;
                    display: flex;
                    align-items: flex-start;
                    gap: var(--space-1);
                    min-width: 0;
                    overflow-wrap: anywhere;
                }
                .subtitle { flex: 1; min-width: 0; }
                .description[data-foldable] .description-toggle {
                    --_surface-hover: var(--selection-bg);
                    transition: var(--motion-transition-colors);
                    display: grid;
                    place-items: center;
                    flex: none;
                    width: var(--page-header-action-size);
                    height: var(--page-header-action-size);
                    padding: 0;
                    border: 0;
                    border-radius: var(--radius-full);
                    color: var(--accent);
                    background: var(--accent-subtle);
                    cursor: pointer;
                }
                .description[data-foldable]:has([aria-expanded="false"]) .subtitle {
                    display: -webkit-box;
                    -webkit-box-orient: vertical;
                    -webkit-line-clamp: 1;
                    overflow: hidden;
                    align-self: center;
                }
            }
            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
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
        this.descriptionOpen = false;
        this.mobileToolbarMode = 'title';
        this.breadcrumbLabel = '';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this.updateComplete.then(() => {
            if (!this.isConnected) return;
            this.observeDescription();
            const row = this.renderRoot.querySelector<HTMLElement>('.header');
            const group = this.renderRoot.querySelector<HTMLElement>('.actions');
            const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.more');
            if (row && group && trigger) this.actions.connect(row, group, trigger);
        });
    }

    override disconnectedCallback(): void {
        this.descriptionSize.disconnect();
        this.actions.disconnect();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        if (changed.has('subtitle')) this.descriptionOpen = false;
    }

    protected override updated(changed: PropertyValues): void {
        super.updated(changed);
        if (changed.has('subtitle')) this.observeDescription();
    }

    private observeDescription(): void {
        this.descriptionSize.disconnect();
        const text = this.renderRoot.querySelector('.subtitle');
        if (text) this.descriptionSize.observe(text);
    }

    private fitDescription(): void {
        const text = this.renderRoot.querySelector<HTMLElement>('.subtitle');
        if (!text) return;
        // scrollHeight включает строки за пределами line-clamp.
        const lines = text.scrollHeight / parseFloat(getComputedStyle(text).lineHeight);
        text.parentElement?.toggleAttribute('data-foldable', lines > 2.5);
    }

    private toggleActions(event: MouseEvent): void {
        const anchor = event.currentTarget;
        const menu = this.renderRoot.querySelector<PlatformPopover>('platform-popover');
        const row = this.renderRoot.querySelector<HTMLElement>('.header-left');
        if (!(anchor instanceof HTMLElement) || !menu || !row) return;
        // A wrapped title is taller than the trigger. Keep the menu below both.
        menu.offset = DEFAULT_OFFSET + Math.max(0, row.getBoundingClientRect().bottom - anchor.getBoundingClientRect().bottom);
        menu.toggle(anchor);
    }

    private setExpanded(open: boolean): void {
        const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.more');
        trigger?.setAttribute('aria-expanded', String(open));
        if (open) {
            const items = this.querySelectorAll<HTMLElement>(':scope > :is([slot="overflow"], [slot="more"])');
            for (const item of items) {
                if (item.hidden || item.hasAttribute('disabled') || item.matches('[loading]')) continue;
                item.focus({ preventScroll: true });
                if (item.matches(':focus-within')) break;
            }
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
                            <slot name="title"><h1 class="title">${this.title}${this.count !== undefined && this.count > 0
                                ? html` <span class="count">${this.count}</span>` : nothing}</h1></slot>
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
                        <button type="button" class="more surface-action" hidden aria-expanded="false" aria-controls="header-actions"
                            aria-label=${this.t('menu.more_actions', {}, 'platform')}
                            @click=${this.toggleActions}>
                            <platform-icon name="more-vertical" size="16"></platform-icon>
                        </button>
                        <platform-popover id="header-actions" trigger="manual" placement="bottom-end"
                            @popover-open=${() => this.setExpanded(true)}
                            @popover-close=${() => this.setExpanded(false)}
                            @popover-dismiss=${(event: CustomEvent<{ reason: string }>) => {
                                if (event.detail.reason === 'escape') this.renderRoot.querySelector<HTMLButtonElement>('.more')?.focus();
                            }}
                            @click=${(event: MouseEvent) => {
                                if (event.currentTarget instanceof PlatformPopover) event.currentTarget.hide();
                            }}>
                            <div class="overflow" role="group" aria-label=${this.t('menu.more_actions', {}, 'platform')}>
                                <slot name="overflow"></slot>
                                <slot name="more"></slot>
                            </div>
                        </platform-popover>
                    </div>
                    ${this.subtitle ? html`
                        <div class="description">
                            <p class="subtitle" id="description">${this.subtitle}</p>
                            <button class="description-toggle surface-action" type="button" aria-controls="description"
                                aria-expanded=${String(this.descriptionOpen)}
                                aria-label=${this.t(this.descriptionOpen ? 'menu.hide_description' : 'menu.show_description', {}, 'platform')}
                                @click=${() => { this.descriptionOpen = !this.descriptionOpen; }}>
                                <platform-icon name=${this.descriptionOpen ? 'chevron-up' : 'chevron-down'} size="16"></platform-icon>
                            </button>
                        </div>
                    ` : nothing}
                </div>
            </div>
        `;
    }
}

customElements.define('page-header', PageHeader);
