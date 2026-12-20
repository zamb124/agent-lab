/**
 * ShopSidebar — навигация конструктора витрин.
 *
 * Пункты разделов адресуются `:shopId` текущего маршрута; пока магазин не
 * выбран — активен только «Магазины».
 */

import { html, css, nothing } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import '@platform/lib/components/platform-icon.js';

const NAV_ITEMS = [
    { route: 'shop_home',     icon: 'store',   label_key: 'sidebar.nav.shop_home' },
    { route: 'shop_menu',     icon: 'book-open', label_key: 'sidebar.nav.shop_menu' },
    { route: 'shop_builder',  icon: 'edit',    label_key: 'sidebar.nav.shop_builder' },
    { route: 'shop_orders',   icon: 'scroll-text', label_key: 'sidebar.nav.shop_orders' },
    { route: 'shop_promos',   icon: 'tag',     label_key: 'sidebar.nav.shop_promos' },
    { route: 'shop_settings', icon: 'settings', label_key: 'sidebar.nav.shop_settings' },
];

export class ShopSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'shop';

    static override styles = [
        PlatformServiceNavigation.styles,
        css`
            .nav-item.disabled {
                opacity: 0.4;
                pointer-events: none;
            }
            .nav-badge {
                margin-left: auto;
                min-width: 20px;
                height: 20px;
                padding: 0 var(--space-1);
                border-radius: var(--radius-full, 10px);
                background: var(--color-primary, var(--text-secondary));
                color: var(--text-on-primary, var(--bg-surface));
                font-size: var(--text-2xs, 10px);
                font-weight: var(--font-semibold);
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }
            platform-service-sidebar[collapsed] .nav-badge {
                position: absolute;
                top: 2px;
                right: 2px;
                margin-left: 0;
            }
            platform-service-sidebar[collapsed] .nav-item { position: relative; }
        `,
    ];
    private _routeKeySel: SelectController<unknown>;
    private _routeParamsSel: SelectController<unknown>;
    private _ordersOp: OpController;
    private _ordersShopId = '';

    constructor() {
        super();
        this._routeKeySel = this.select((s) => s.router.routeKey);
        this._routeParamsSel = this.select((s) => s.router.params);
        this._ordersOp = this.useOp('shop/orders_list');
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const shopId = this._shopId();
        // Бейдж активных заказов держится на том же op — push shop/order/*
        // перезапускает его в фабрике, счётчик живой на любом маршруте.
        if (shopId !== '' && shopId !== this._ordersShopId) {
            this._ordersShopId = shopId;
            void this._ordersOp.run({ shop_id: shopId, limit: 200 });
        }
    }

    private _activeOrderCount(): number {
        const result = this._ordersOp.lastResult as { items?: { status?: string }[] } | null;
        const items = result !== null && result !== undefined && Array.isArray(result.items) ? result.items : [];
        return items.filter((o) => o.status === 'new' || o.status === 'accepted' || o.status === 'preparing' || o.status === 'delivering').length;
    }

    private _shopId(): string {
        const params = this._routeParamsSel.value as Record<string, string> | undefined;
        return params && typeof params.shopId === 'string' ? params.shopId : '';
    }

    private _isActive(route: string) {
        return this._routeKeySel.value === route;
    }

    override render() {
        const shopId = this._shopId();
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/shop_logo.svg',
            this.t('sidebar.title'),
            html`
                <nav>
                    ${NAV_ITEMS.map((item) => {
                        const needsShop = item.route !== 'shop_home';
                        const disabled = needsShop && shopId === '';
                        const badge = item.route === 'shop_orders' && !disabled ? this._activeOrderCount() : 0;
                        return html`
                            <button
                                class="nav-item ${this._isActive(item.route) ? 'active' : ''} ${disabled ? 'disabled' : ''}"
                                @click=${() => this.navigate(item.route, needsShop ? { shopId } : {})}
                            >
                                <platform-icon name=${item.icon}></platform-icon>
                                <span class="nav-label">${this.t(item.label_key)}</span>
                                ${badge > 0 ? html`<span class="nav-badge">${badge}</span>` : nothing}
                            </button>
                        `;
                    })}
                </nav>
            `,
        );
    }
}

customElements.define('shop-sidebar', ShopSidebar);
