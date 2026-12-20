/**
 * platform-bottom-nav — единая плавающая капсула первичной мобильной навигации (mobile shell 2026).
 *
 * Видим только на `max-width: 767px`. На десктопе хост `display: none`.
 *
 * Items — массив:
 *   {
 *     key:       string,        // уникальный ключ внутри nav (для key функции)
 *     routeKey:  string,        // ROUTER маршрут, открывается при tap
 *     params?:   object,        // params для navigate (опц.)
 *     sheet?:    string,        // вместо navigate открыть bottom-sheet этого kind
 *     sheetProps?: object|null, // props для bottom-sheet
 *     icon:      string,        // platform-icon name
 *     labelKey:  string,        // i18n ключ подписи (через t())
 *     badge?:    string|number, // опц. бейдж
 *   }
 *
 * Активная вкладка (для элемент с `routeKey`): среди маршрутов в `items` выбирается
 * **ближайший предок** текущего `state.router.routeKey` — обход от текущего ключа
 * вверх по `parent` в `state.router.routes`. Так на `/billing` активна только вкладка
 * `billing`, а не `dashboard`, хотя у маршрута в дереве родитель `dashboard`.
 * Дочерние страницы без своей вкладки подсвечивают первый совпавший предок (например
 * `platform_services` → вкладка `dashboard` в консоли).
 * Items только со `sheet` не получают активности по маршруту.
 *
 * hide-on-routes (атрибут JSON-массива routeKeys) — на этих маршрутах капсула скрыта
 * (полноэкранный редактор, OnlyOffice iframe и т.д.).
 */
import { MOBILE_MAX_WIDTH_PX } from '../../utils/viewport-breakpoints.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { CoreEvents } from '../../events/contract.js';
import { routeChain, type RouterRoute } from '../../events/reducers/router.js';
import type { SelectController } from '../../events/select-controller.js';
import '../platform-icon.js';

interface BottomNavItem {
    key?: string;
    routeKey?: string;
    params?: Record<string, unknown>;
    sheet?: string;
    sheetProps?: Record<string, unknown> | null;
    icon?: string;
    labelKey: string;
    badge?: string | number;
}

interface RouterSnapshot {
    routeKey: string | null;
    routes: readonly RouterRoute[];
}

export class PlatformBottomNav extends PlatformElement {
    static override properties: PropertyDeclarations = {
        items: { type: Array },
        hideOnRoutes: { type: Array, attribute: 'hide-on-routes' },
    };
    declare items: BottomNavItem[];
    declare hideOnRoutes: string[];

    private _routerSelect: SelectController<RouterSnapshot>;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: none;
            }

            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
                :host {
                    display: block;
                    position: fixed;
                    left: max(var(--platform-bottom-nav-inset), var(--platform-safe-left));
                    right: max(var(--platform-bottom-nav-inset), var(--platform-safe-right));
                    bottom: calc(var(--platform-safe-bottom) + var(--platform-bottom-nav-inset));
                    z-index: var(--platform-bottom-nav-z-index);
                    pointer-events: none;
                }

                :host([hidden]) {
                    display: none;
                }
            }

            .nav-capsule {
                pointer-events: auto;
                display: flex;
                align-items: stretch;
                justify-content: space-around;
                width: 100%;
                height: var(--platform-bottom-nav-height);
                padding: var(--space-1);
                padding-right: calc(var(--space-1) + var(--nav-accessory, 0px));
                box-sizing: border-box;
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--platform-bottom-nav-radius);
                box-shadow: var(--glass-shadow-strong), var(--glass-inner-glow-medium);
            }

            .nav-tab {
                flex: 1 1 max-content;
                min-width: min(20%, var(--platform-bottom-nav-tap-target));
                min-height: var(--platform-bottom-nav-tap-target);
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: 2px;
                padding: var(--space-1) 0;
                background: transparent;
                border: 0;
                border-radius: var(--radius-xl);
                color: var(--text-secondary);
                font-family: inherit;
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                line-height: 1.1;
                cursor: pointer;
                transition: background-color var(--motion-duration-micro) var(--motion-ease-standard),
                            color var(--motion-duration-micro) var(--motion-ease-standard),
                            transform var(--motion-duration-micro) var(--motion-ease-standard);
                -webkit-tap-highlight-color: transparent;
            }

            .nav-tab:hover {
                color: var(--text-primary);
                background: var(--glass-solid-medium);
            }

            .nav-tab:active {
                transform: scale(0.96);
            }

            .nav-tab:focus-visible {
                outline: var(--focus-outline);
            }

            .nav-tab.active {
                color: var(--accent);
                background: var(--accent-subtle);

            }

            .nav-tab-icon {
                position: relative;
                display: flex;
                align-items: center;
                justify-content: center;
                width: 26px;
                height: 26px;
            }

            .nav-tab-label {
                max-width: 100%;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                font-size: var(--text-xs);
            }
            @media (max-width: 374px) {
                .nav-tab-label {
                    font-size: 0.6875rem;
                    letter-spacing: var(--tracking-tight);
                }
            }

            @media (max-height: 600px) {
                .nav-tab { padding-block: 0; }
            }
            @media (min-width: 600px) and (max-height: 480px) {
                .nav-tab {
                    flex-direction: row;
                    gap: var(--space-1);
                }
                .nav-tab-icon { flex-shrink: 0; }
                .nav-tab-icon:has(.nav-tab-badge) { margin-inline-end: var(--space-2); }
            }
            @media (prefers-reduced-motion: reduce) {
                .nav-tab:active { transform: none; }
            }

            .nav-tab-badge {
                position: absolute;
                top: -4px;
                right: -8px;
                min-width: 16px;
                height: 16px;
                padding: 0 4px;
                box-sizing: border-box;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                background: var(--accent-secondary);
                color: var(--text-on-accent);
                font-size: 10px;
                font-weight: var(--font-semibold);
                line-height: 1;
                border-radius: var(--radius-full);
                box-shadow: 0 0 0 2px var(--glass-solid-strong);
            }
        `,
    ];

    constructor() {
        super();
        this.items = [];
        this.hideOnRoutes = [];
        this._routerSelect = this.select((s) => ({
            routeKey: s.router.routeKey,
            routes: s.router.routes,
        }));
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const { routeKey } = this._routerSelect.value;
        this.hidden = !this.items.length || (routeKey !== null && this.hideOnRoutes.includes(routeKey));
    }

    private _activeTab(): BottomNavItem | undefined {
        const { routeKey, routes } = this._routerSelect.value;
        if (!routeKey) return undefined;
        const direct = this.items.find(item => !item.sheet && item.routeKey === routeKey);
        if (direct) return direct;
        const chain = routeChain(routes, routeKey);
        for (let i = chain.length - 2; i >= 0; i--) {
            const ancestor = chain[i];
            if (!ancestor) continue;
            const tab = this.items.find(item => !item.sheet && item.routeKey === ancestor.key);
            if (tab) return tab;
        }
        return undefined;
    }

    _onTap(item: BottomNavItem): void {
        if (!item || typeof item !== 'object') {
            throw new Error('platform-bottom-nav: item must be a plain object');
        }
        if (typeof item.sheet === 'string' && item.sheet.length > 0) {
            const props = item.sheetProps === undefined ? null : item.sheetProps;
            this.dispatch(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, { kind: item.sheet, props });
            return;
        }
        if (typeof item.routeKey !== 'string' || item.routeKey.length === 0) {
            throw new Error(`platform-bottom-nav: item "${item.key}" missing routeKey/sheet`);
        }
        const params = item.params && typeof item.params === 'object' ? item.params : {};
        this.dispatch(CoreEvents.ROUTER_NAVIGATE_REQUESTED, { routeKey: item.routeKey, params });
    }

    _renderTab(item: BottomNavItem, active: boolean): TemplateResult {
        const label = this.t(item.labelKey);
        const badge = item.badge;
        return html`
            <button
                type="button"
                class="nav-tab ${active ? 'active' : ''}"
                role="tab"
                aria-selected=${active ? 'true' : 'false'}
                aria-label=${label}
                title=${label}
                @click=${() => this._onTap(item)}
            >
                <span class="nav-tab-icon">
                    <platform-icon name=${item.icon} size="22"></platform-icon>
                    ${badge !== undefined && badge !== null && badge !== '' && badge !== 0
                        ? html`<span class="nav-tab-badge">${badge}</span>`
                        : ''}
                </span>
                <span class="nav-tab-label">${label}</span>
            </button>
        `;
    }

    override render(): TemplateResult {
        if (!Array.isArray(this.items) || this.items.length === 0) {
            return html``;
        }
        const activeTab = this._activeTab();
        return html`
            <nav class="nav-capsule" role="tablist" aria-label=${this.t('mobile_nav.aria', null, 'platform')}>
                ${this.items.map((it) => this._renderTab(it, it === activeTab))}
            </nav>
        `;
    }
}

customElements.define('platform-bottom-nav', PlatformBottomNav);
