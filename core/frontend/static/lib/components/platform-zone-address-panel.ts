/**
 * <platform-zone-address-panel> — панель «какие адреса попали в зону».
 *
 * Провайдер-агностична: запрос идёт через op фабрики хоста
 * (`addressesOpName` — канонический 'geo/addresses_in_zone'), зона — GeoJSON
 * полигона прямо из редактора. Контракт ответа — geo wire:
 * `{items: GeoAddressItem[], total}`.
 *
 * События наружу (для синка маркеров на карте):
 *   addresses-changed {items}      — перерисовать маркеры
 *   address-hover    {id|null}     — подсветить маркер строки
 *
 * Requery: debounce 300мс на изменение зоны/поиска, защита от гонок
 * номером запроса. Пагинация — серверная.
 */

import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';

import { PlatformElement } from '../platform-element/index.js';
import type { FactoryNameOfKind } from '../events/factory-registry.js';
import type { OpController } from '../base/use-resource.js';
import './platform-icon.js';
import './platform-spinner.js';

export interface GeoAddressItem {
    geo_address_id: number;
    display_name: string;
    city: string;
    street: string;
    housenumber: string;
    lat: number;
    lng: number;
}

interface ZoneAddressResult {
    items: GeoAddressItem[];
    total: number;
}

const _QUERY_DEBOUNCE_MS = 300;

export class PlatformZoneAddressPanel extends PlatformElement {
    static i18nNamespace = 'geo';

    static override properties: PropertyDeclarations = {
        addressesOpName: { type: String, attribute: 'addresses-op-name' },
        zone: { attribute: false },
        pageSize: { type: Number, attribute: 'page-size' },
        _items: { state: true },
        _total: { state: true },
        _page: { state: true },
        _q: { state: true },
        _loading: { state: true },
        _failed: { state: true },
        _hoveredId: { state: true },
        collapsed: { type: Boolean },
    };

    declare addressesOpName: FactoryNameOfKind<'async-op'> | null;
    declare zone: Record<string, unknown> | null;
    declare pageSize: number;
    declare _items: GeoAddressItem[];
    declare _total: number;
    declare _page: number;
    declare _q: string;
    declare _loading: boolean;
    declare _failed: boolean;
    declare _hoveredId: number | null;
    declare collapsed: boolean;

    private _op: OpController | null = null;
    private _reqSeq = 0;
    private _debounceTimer: number | null = null;

    constructor() {
        super();
        this.addressesOpName = null;
        this.zone = null;
        this.pageSize = 50;
        this._items = [];
        this._total = 0;
        this._page = 0;
        this._q = '';
        this._loading = false;
        this._failed = false;
        this._hoveredId = null;
        this.collapsed = false;
    }

    static override styles: CSSResultGroup = css`
        :host {
            display: flex;
            flex-direction: column;
            min-width: 0;
            height: 100%;
            background: var(--bg-secondary);
            border-left: 1px solid color-mix(in srgb, var(--text-primary) 12%, transparent);
            font-family: var(--font-family, inherit);
        }
        .search {
            padding: var(--space-3) var(--space-3) var(--space-2);
            border-bottom: 1px solid color-mix(in srgb, var(--text-primary) 12%, transparent);
        }
        .search-box {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            background: var(--glass-tint-medium);
            border: 1px solid color-mix(in srgb, var(--text-primary) 12%, transparent);
            border-radius: var(--radius-md);
            padding: 8px 12px;
            transition: border-color 0.15s, box-shadow 0.15s;
        }
        .search-box:focus-within {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px var(--accent-subtle);
        }
        .search-box platform-icon { color: var(--text-secondary); flex: none; }
        .search-box input {
            flex: 1;
            border: none;
            background: transparent;
            outline: none;
            font-size: var(--font-size-md, 14px);
            color: var(--text-primary);
            min-width: 0;
        }
        .search-box input::placeholder { color: var(--text-tertiary); }
        .count {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-2) var(--space-3);
            font-size: var(--font-size-sm, 13px);
            color: var(--text-secondary);
            border-bottom: 1px solid color-mix(in srgb, var(--text-primary) 12%, transparent);
            min-height: 20px;
        }
        .count b { color: var(--text-primary); font-weight: 600; }
        .count .err { color: var(--danger, #d92d20); }
        .collapse-btn {
            margin-left: auto;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: var(--inline-action-size);
            height: var(--inline-action-size);
            border: none;
            border-radius: var(--radius-full);
            background: transparent;
            color: var(--text-secondary);
            cursor: pointer;
            flex: none;
        }
        .collapse-btn:hover { background: var(--accent-subtle); color: var(--accent); }
        .rail {
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-2) 0;
        }
        .rail .collapse-btn { margin-left: 0; }
        .rail .rail-count {
            font-size: var(--font-size-sm, 13px);
            font-weight: 600;
            color: var(--text-secondary);
            font-variant-numeric: tabular-nums;
            max-height: 160px;
            overflow: hidden;
        }
        .rail .rail-count.err { color: var(--danger, #d92d20); }
        .list {
            flex: 1;
            overflow-y: auto;
            overscroll-behavior: contain;
        }
        .row {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            padding: 7px var(--space-3);
            cursor: pointer;
            border-left: 2px solid transparent;
        }
        .row:hover, .row.hovered {
            background: var(--accent-subtle);
            border-left-color: var(--accent);
        }
        .row platform-icon { color: var(--accent); flex: none; }
        .row .addr {
            flex: 1;
            min-width: 0;
            font-size: var(--font-size-sm, 13px);
            color: var(--text-primary);
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .empty {
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-6) var(--space-3);
            color: var(--text-tertiary);
            font-size: var(--font-size-sm, 13px);
            text-align: center;
        }
        .empty platform-icon { font-size: 28px; opacity: 0.6; }
        .pager {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: var(--space-2) var(--space-3);
            border-top: 1px solid color-mix(in srgb, var(--text-primary) 12%, transparent);
            font-size: var(--font-size-sm, 13px);
            color: var(--text-secondary);
        }
        .pager button {
            border: none;
            background: transparent;
            color: var(--accent);
            font: inherit;
            cursor: pointer;
            padding: 4px 8px;
            border-radius: var(--radius-full);
        }
        .pager button:hover:not(:disabled) { background: var(--accent-subtle); }
        .pager button:disabled { color: var(--text-tertiary); cursor: default; }
        .spin { display: flex; justify-content: center; padding: var(--space-4); }
    `;

    override connectedCallback(): void {
        super.connectedCallback();
        this._query();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this._reqSeq += 1;
        if (this._debounceTimer !== null) {
            window.clearTimeout(this._debounceTimer);
            this._debounceTimer = null;
        }
    }

    override willUpdate(changed: Map<string, unknown>): void {
        if (changed.has('zone')) {
            this._page = 0;
            this._scheduleQuery();
        }
    }

    private _ensureOp(): OpController {
        if (this.addressesOpName === null) {
            throw new Error('platform-zone-address-panel: addressesOpName required');
        }
        this._op ??= this.useOp(this.addressesOpName);
        return this._op;
    }

    private _scheduleQuery(): void {
        if (this._debounceTimer !== null) {
            window.clearTimeout(this._debounceTimer);
        }
        this._debounceTimer = window.setTimeout(() => {
            this._debounceTimer = null;
            this._query();
        }, _QUERY_DEBOUNCE_MS);
    }

    /**
     * GeoJSON-зона для запроса: недорисованное кольцо редактора замыкаем
     * копией первой точки — backend принимает только замкнутые rings
     * (`is_valid_delivery_zone`). Кольцо <3 точек ещё не зона → ``null``.
     */
    private _closedZone(zone: Record<string, unknown>): Record<string, unknown> | null {
        const closeRing = (ring: unknown): number[][] | null => {
            if (!Array.isArray(ring) || ring.length < 3) return null;
            const pts = ring as number[][];
            const first = pts[0]!;
            const last = pts[pts.length - 1]!;
            const closed = first[0] === last[0] && first[1] === last[1] ? pts : [...pts, first];
            return closed.length >= 4 ? closed : null;
        };
        if (zone['type'] === 'Polygon') {
            const coords = zone['coordinates'];
            const ring = closeRing(Array.isArray(coords) ? coords[0] : null);
            return ring === null ? null : { ...zone, coordinates: [ring] };
        }
        if (zone['type'] === 'MultiPolygon') {
            const polys = zone['coordinates'];
            if (!Array.isArray(polys)) return null;
            const rings = polys
                .map((p) => closeRing(Array.isArray(p) ? p[0] : null))
                .filter((r): r is number[][] => r !== null);
            return rings.length === 0 ? null : { ...zone, coordinates: rings.map((r) => [r]) };
        }
        return null;
    }

    private async _query(): Promise<void> {
        const zone = this.zone === null ? null : this._closedZone(this.zone);
        if (zone === null) {
            this._items = [];
            this._total = 0;
            this._loading = false;
            this._emitItems([]);
            return;
        }
        const seq = ++this._reqSeq;
        this._loading = true;
        this._failed = false;
        try {
            const result = (await this._ensureOp().run({
                zone,
                q: this._q || null,
                limit: this.pageSize,
                offset: this._page * this.pageSize,
            })) as ZoneAddressResult;
            if (seq !== this._reqSeq) return;
            this._items = result.items;
            this._total = result.total;
            this._emitItems(this._items);
        } catch {
            if (seq !== this._reqSeq) return;
            this._failed = true;
            this._items = [];
            this._total = 0;
            this._emitItems([]);
        } finally {
            if (seq === this._reqSeq) this._loading = false;
        }
    }

    private _emitItems(items: GeoAddressItem[]): void {
        this.dispatchEvent(
            new CustomEvent('addresses-changed', {
                detail: { items },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _setHover(id: number | null, item?: GeoAddressItem): void {
        if (this._hoveredId === id) return;
        this._hoveredId = id;
        this.dispatchEvent(
            new CustomEvent('address-hover', {
                detail: { id, lat: item?.lat ?? null, lng: item?.lng ?? null },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _onSearchInput(e: InputEvent): void {
        this._q = (e.target as HTMLInputElement).value.trim();
        this._page = 0;
        this._scheduleQuery();
    }

    private _setPage(page: number): void {
        const maxPage = Math.max(0, Math.ceil(this._total / this.pageSize) - 1);
        this._page = Math.min(Math.max(0, page), maxPage);
        this._query();
    }

    private _setCollapsed(collapsed: boolean): void {
        if (this.collapsed === collapsed) return;
        this.collapsed = collapsed;
        this.dispatchEvent(
            new CustomEvent('collapsed-changed', {
                detail: { collapsed },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private get _pageCount(): number {
        return Math.max(1, Math.ceil(this._total / this.pageSize));
    }

    private _renderRow(item: GeoAddressItem): TemplateResult {
        const hovered = item.geo_address_id === this._hoveredId;
        return html`
            <div
                class="row ${hovered ? 'hovered' : ''}"
                data-address-id=${item.geo_address_id}
                @mouseenter=${() => this._setHover(item.geo_address_id, item)}
                @mouseleave=${() => this._setHover(null)}
            >
                <platform-icon name="pin" size="14"></platform-icon>
                <span class="addr" title=${item.display_name}>${item.display_name}</span>
            </div>
        `;
    }

    override render(): TemplateResult {
        const hasZone = this.zone !== null;
        const showPager = this._total > this.pageSize;
        if (this.collapsed) {
            return html`
                <div class="rail">
                    <button
                        type="button"
                        class="collapse-btn"
                        data-action="panel-expand"
                        aria-label=${this.t('zone_panel.expand')}
                        title=${this.t('zone_panel.expand')}
                        @click=${() => this._setCollapsed(false)}
                    >
                        <platform-icon name="chevron-right" size="16"></platform-icon>
                    </button>
                    ${hasZone && !this._loading
                        ? html`<span class="rail-count ${this._failed ? 'err' : ''}">${this._total}</span>`
                        : nothing}
                </div>
            `;
        }
        return html`
            <div class="search">
                <div class="search-box">
                    <platform-icon name="search" size="16"></platform-icon>
                    <input
                        type="search"
                        placeholder=${this.t('zone_panel.search_placeholder')}
                        .value=${this._q}
                        ?disabled=${!hasZone}
                        @input=${this._onSearchInput}
                        aria-label=${this.t('zone_panel.search_placeholder')}
                    />
                </div>
            </div>
            <div class="count">
                ${this._loading
                    ? html`<platform-spinner size="14"></platform-spinner><span>${this.t('zone_panel.loading')}</span>`
                    : hasZone
                      ? html`<b>${this._total}</b><span>${this.t('zone_panel.count_suffix')}</span>`
                      : html`<span>${this.t('zone_panel.draw_first')}</span>`}
                ${this._failed ? html`<span class="err">${this.t('zone_panel.error')}</span>` : nothing}
                <button
                    type="button"
                    class="collapse-btn"
                    data-action="panel-collapse"
                    aria-label=${this.t('zone_panel.collapse')}
                    title=${this.t('zone_panel.collapse')}
                    @click=${() => this._setCollapsed(true)}
                >
                    <platform-icon name="chevron-left" size="16"></platform-icon>
                </button>
            </div>
            <div class="list" role="list">
                ${!hasZone
                    ? html`<div class="empty">
                          <platform-icon name="globe" size="28"></platform-icon>
                          <span>${this.t('zone_panel.empty_no_zone')}</span>
                      </div>`
                    : this._total === 0 && !this._loading
                      ? html`<div class="empty">
                            <platform-icon name="search" size="28"></platform-icon>
                            <span>${this.t('zone_panel.empty_no_hits')}</span>
                        </div>`
                      : this._items.map((item) => this._renderRow(item))}
            </div>
            ${showPager
                ? html`<div class="pager">
                      <button ?disabled=${this._page === 0} @click=${() => this._setPage(this._page - 1)}>
                          ← ${this.t('zone_panel.prev')}
                      </button>
                      <span>${this._page + 1} / ${this._pageCount}</span>
                      <button
                          ?disabled=${this._page >= this._pageCount - 1}
                          @click=${() => this._setPage(this._page + 1)}
                      >
                          ${this.t('zone_panel.next')} →
                      </button>
                  </div>`
                : nothing}
        `;
    }
}

customElements.define('platform-zone-address-panel', PlatformZoneAddressPanel);

declare global {
    interface HTMLElementTagNameMap {
        'platform-zone-address-panel': PlatformZoneAddressPanel;
    }
}
