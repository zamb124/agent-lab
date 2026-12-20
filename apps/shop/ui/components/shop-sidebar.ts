/**
 * ShopSidebar — навигация конструктора витрин.
 *
 * Пункты разделов адресуются `:shopId` текущего маршрута; пока магазин не
 * выбран — активен только «Магазины».
 */

import type { PropertyValues } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';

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

    private readonly routeKey = this.select(s => s.router.routeKey);
    private readonly shop = this.select(s => s.router.params.shopId ?? '');
    private readonly orders = this.useOp('shop/orders_list');
    private _ordersShopId = '';

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const shopId = this.shop.value;
        // Бейдж активных заказов держится на том же op — push shop/order/*
        // перезапускает его в фабрике, счётчик живой на любом маршруте.
        if (shopId === this._ordersShopId) return;
        this._ordersShopId = shopId;
        if (shopId) {
            void this.orders.run({ shop_id: shopId, limit: 200 });
        }
    }

    private _activeOrderCount(): number {
        const result = this.orders.lastResult as { items?: { status?: string }[] } | null;
        const items = result !== null && result !== undefined && Array.isArray(result.items) ? result.items : [];
        return items.filter((o) => o.status === 'new' || o.status === 'accepted' || o.status === 'preparing' || o.status === 'delivering').length;
    }

    override render() {
        const shopId = this.shop.value;
        const items = NAV_ITEMS.map(item => {
            if (item.route === 'shop_home') return item;
            if (!shopId) return { ...item, disabled: true };
            const count = item.route === 'shop_orders' ? this._activeOrderCount() : 0;
            return { ...item, params: { shopId }, count };
        });
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/shop_logo.svg',
            this.t('sidebar.title'),
            this.renderRouteMenu(items, this.routeKey.value),
        );
    }
}

customElements.define('shop-sidebar', ShopSidebar);
