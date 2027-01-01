/**
 * <platform-map> — единый виджет карты платформы.
 *
 * Все сценарии (обзор слоёв geo, route lab, превью и редактор зон shop,
 * embed в wiki/tracker/flow-ui) идут через один сериализуемый `config` —
 * в духе options-объекта JS API Яндекс.Карт: что пришло в config, то
 * и работает, ничего больше. Секции:
 *
 *   center/zoom/interactive      — камера и жесты
 *   controls.zoom/layers/locate  — встроенные контролы
 *   layers.fetch/hidden          — канонические geo-слои по bbox
 *   featureCards.hover/click     — хинт и карточка фичи (Яндекс-стиль)
 *   markers[]                    — точечные маркеры (маршруты, locate)
 *   overlays[]                   — произвольные GeoJSON-слои (зоны, треки)
 *   draw                         — TerraDraw-редактирование полигона зоны
 *   addressesPanel               — боковая панель адресов в зоне
 *
 * События (bubbles+composed): pm-ready, pm-click, pm-marker-click,
 * pm-draw-change, pm-layer-toggle, pm-locate, pm-address-hover.
 */

import { menuItem, menuSurface } from '../styles/shared/action-menu.styles.js';
import { html, css, nothing } from 'lit';
import type { PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { CoreEvents } from '../events/contract.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { SliceControllerOf, OpControllerOf } from '../base/use-resource.js';
import { maplibreCssLink, loadMapLibre, basemapStyleUrl } from '@platform/lib/map/maplibre.js';
import type { BasemapScheme, MapLibreModule } from '@platform/lib/map/maplibre.js';
import { createBasemap } from '@platform/lib/map/basemap.js';
import type { PlatformMap } from '@platform/lib/map/basemap.js';
import { createZoneDraw } from '@platform/lib/map/zone-draw.js';
import type { ZoneDraw } from '@platform/lib/map/zone-draw.js';
import { ringAreaM2, ringPerimeterM, haversineM, fmtArea } from '@platform/lib/map/geo-math.js';
import { renderFeatureCard, featureTitle } from '@platform/lib/map/feature-card.js';
import { MOBILE_MAX_WIDTH_PX } from '../utils/viewport-breakpoints.js';
import './platform-icon.js';
import { PlatformMenu } from './platform-menu.js';
import { PlatformPopover } from './platform-popover.js';

import './platform-zone-address-panel.js';
import '../events/resources/geo-layers.resource.js';
import '../events/resources/geo-addresses.resource.js';
import '../events/resources/geo-route.resource.js';
import type { geoLayersOp, geoLayerFeaturesOp, geoMapSlice } from '../events/resources/geo-layers.resource.js';
import type { geoAddressNearestOp, geoAddressSuggestOp } from '../events/resources/geo-addresses.resource.js';
import type { geoRouteOp, geoIsochroneOp } from '../events/resources/geo-route.resource.js';
import type { GeoAddressHit, GeoFeature, GeoLayerInfo } from '../events/wire/geo.gen.js';
import type {
    Feature,
    FeatureCollection,
    GeoJsonProperties,
    Geometry,
    LineString,
    MultiPolygon,
    Point,
    Polygon,
} from 'geojson';

export type LngLat = [number, number];

interface MapAction {
    id: string;
    icon: string;
    label: string;
    run: () => void;
    selected?: boolean;
}

export interface PlatformMapMarker {
    key?: string;
    lngLat: LngLat;
    color?: string;
    title?: string;
    size?: number;
    /** DOM-маркер с drag-жестом; по отпусканию — событие pm-marker-drag. */
    draggable?: boolean;
}

export interface PlatformMapOverlay {
    name: string;
    data: Feature | FeatureCollection;
    color?: string;
    opacity?: number;
    width?: number;
    fit?: boolean;
    fitPadding?: number;
}

export type PlatformMapRouteMode = 'car' | 'foot' | 'bike' | 'scooter';

export interface PlatformMapConfig {
    center?: LngLat;
    zoom?: number;
    minZoom?: number;
    maxZoom?: number;
    interactive?: boolean;
    /** Безопасные поля камеры — панели хоста не перекрывают контент. */
    padding?: number;
    /** По умолчанию карта следует теме приложения. Для системной темы задайте auto. */
    scheme?: 'light' | 'dark' | 'auto' | 'platform';
    /** Поворот/наклон камеры жестами (dragRotate/two-finger); нужен для compass. */
    rotate?: boolean;
    /** Embed-режим: Ctrl/⌘+scroll для зума — страница не залипает на карте. */
    cooperativeGestures?: boolean;
    /** Синхронизация камеры с URL-хэшем `map=z/lat/lng` — шаринг позиции. */
    hash?: boolean;
    controls?: {
        zoom?: boolean;
        layers?: boolean;
        locate?: boolean;
        /** Поиск адреса по каноническому справочнику (geo/addresses_suggest). */
        search?: boolean;
        fullscreen?: boolean;
        /** Метрический масштаб в углу (нативный ScaleControl). */
        scale?: boolean;
        /** Линейка: клики ставят вершины, длина на сегментах и итог. */
        ruler?: boolean;
        /** Линейка площади: клики строят полигон, итог — площадь в м²/км². */
        rulerArea?: boolean;
        /** Кнопка «к содержимому»: fitBounds по оверлеям/маркерам/слоям. */
        fit?: boolean;
        /** Компас: показывает bearing, клик — север вверх. */
        compass?: boolean;
        /** Переключатель светлой/тёмной схемы базовой карты. */
        scheme?: boolean;
        /** Кнопка «маршрут»: режим построения кликами (требует route.build). */
        route?: boolean;
        /** Экспорт видимой области карты в PNG (preserveDrawingBuffer). */
        export?: boolean;
        /** Мини-карта обзора в углу: та же схема + прямоугольник viewport. */
        miniMap?: boolean;
        /** Наклон карты 3D (pitch 0 ↔ 60). */
        tilt?: boolean;
        /** Поделиться: копия deep-link URL с камерой `#map=` в буфер + тост. */
        share?: boolean;
    };
    layers?: {
        fetch?: boolean;
        hidden?: string[];
    };
    featureCards?: {
        hover?: boolean;
        click?: boolean;
        /** Админ-действия карточки (скрыть фичу/закрыть дорогу) → `pm-feature-admin`. */
        admin?: boolean;
    };
    markers?: PlatformMapMarker[];
    /** Кластеризация точечных маркеров (кружки со счётчиком, zoom по клику). */
    markersCluster?: boolean;
    overlays?: PlatformMapOverlay[];
    /** Поиск по карте: параметры suggest-дропдауна и поведение выбора. */
    search?: {
        placeholder?: string;
        limit?: number;
        /** Zoom после выбора подсказки (default 16). */
        flyZoom?: number;
        /** Ставить pin на выбранном результате (default true). */
        pin?: boolean;
    } | false;
    /** Правый клик: меню «Что здесь?» (reverse geocode) + копирование координат. */
    contextMenu?: boolean;
    /** Нижняя строка состояния: координаты курсора и zoom. */
    statusBar?: boolean;
    draw?: {
        zone?: Polygon | MultiPolygon | null;
    } | false;
    addressesPanel?: {
        zone?: Polygon | MultiPolygon | null;
        title?: string;
    } | false;
    locateTo?: {
        lngLat: LngLat;
        zoom?: number;
    } | false;
    /** Слежение за геолокацией: синяя точка + круг точности, первый fix — перелёт. */
    locateWatch?: boolean;
    /**
     * Маршрут A → via… → B по дорожному графу (geo/route на каждое плечо).
     * Линия + точки с буквами + ETA-чип «N км · M мин» с выбором режима.
     * `build: true` — точки расставляются кликами по карте (A, B, далее via).
     */
    route?: {
        points?: LngLat[];
        mode?: PlatformMapRouteMode;
        /** controls.route — кнопка входа в режим построения кликами. */
        build?: boolean;
        /** fitBounds по линии после расчёта (default true при build). */
        fit?: boolean;
        color?: string;
        /** Чип режима A↔B: смена mode пересчитывает маршрут (default true). */
        panel?: boolean;
    } | false;
    /**
     * Контуры достижимости за N минут от точки (geo/isochrone на каждый
     * порог; бóльшие рисуются под меньшими). Маркер центра + лейблы минут.
     */
    isochrone?: {
        center: LngLat;
        minutes: number[];
        mode?: PlatformMapRouteMode;
        colors?: string[];
    } | false;
    /** Событие pm-move на каждый moveend — синхронизация состояния для хостов. */
    moveEvent?: boolean;
}

type FeatureGeometry = Point | LineString | Polygon | MultiPolygon;
type GeoFeatureOf = Feature<FeatureGeometry, GeoJsonProperties>;
type DrawFeature = Feature<Polygon | MultiPolygon>;

const DEFAULT_CENTER: LngLat = [37.6184, 55.7512];
const DEFAULT_ZOOM = 10;
const REFRESH_DEBOUNCE_MS = 250;
const OVERLAY_COLOR = '#2563eb';
const MARKER_COLOR = '#f2542d';

const _EMPTY_FC: FeatureCollection = { type: 'FeatureCollection', features: [] };

function _zoneStats(zone: Polygon | MultiPolygon): { areaM2: number; perimeterM: number } {
    const rings =
        zone.type === 'Polygon' ? [zone.coordinates[0] ?? []] : zone.coordinates.map((p) => p[0] ?? []);
    let areaM2 = 0;
    let perimeterM = 0;
    for (const ring of rings) {
        const r = ring as LngLat[];
        areaM2 += ringAreaM2(r);
        perimeterM += ringPerimeterM(r);
    }
    return { areaM2, perimeterM };
}

export class PlatformMapEl extends PlatformElement {
    static i18nNamespace = 'geo';

    static override properties: PropertyDeclarations = {
        config: { type: Object, attribute: false },
        _ready: { state: true },
        _zoneStats: { state: true },
        _mode: { state: true },
        _error: { state: true },
        _searchQuery: { state: true },
        _suggestItems: { state: true },
        _suggestOpen: { state: true },
        _suggestBusy: { state: true },
        _fullscreen: { state: true },
        _layersOpen: { state: true },
        _menu: { state: true },
        _searchPin: { state: true },
        _bearing: { state: true },
        _routeInfo: { state: true },
        _routeBusy: { state: true },
        _routeBuildPts: { state: true },
        _routeLegsOpen: { state: true },
        _toast: { state: true },
        _tilted: { state: true },
        _panelCollapsed: { state: true },
        _compactPanel: { state: true },
        _shortPanel: { state: true },
    };

    declare config: PlatformMapConfig;
    declare _ready: boolean;
    declare _zoneStats: { areaM2: number; perimeterM: number; valid: boolean } | null;
    declare _mode: 'select' | 'ruler' | 'area' | 'route';
    declare _error: 'style' | 'init' | null;
    declare _searchQuery: string;
    declare _suggestItems: GeoAddressHit[];
    declare _suggestOpen: boolean;
    declare _suggestBusy: boolean;
    private _cursorText = '';
    declare _fullscreen: boolean;
    declare _layersOpen: boolean;
    declare _menu: { x: number; y: number; lngLat: LngLat } | null;
    declare _searchPin: LngLat | null;
    declare _bearing: number;
    declare _routeInfo: { distanceM: number; durationS: number; legs: { distanceM: number; durationS: number }[] } | null;
    declare _routeBusy: boolean;
    declare _routeBuildPts: LngLat[];
    declare _routeLegsOpen: boolean;
    declare _toast: string;
    declare _tilted: boolean;
    declare _panelCollapsed: boolean;

    declare private _compactPanel: boolean;
    declare private _shortPanel: boolean;
    private readonly _panelSize = new ResizeObserver(([entry]) => {
        if (!entry || entry.contentRect.width === 0) return;
        const { width, height } = entry.contentRect;
        this._shortPanel = width >= 520 && height < 300;
        const compact = width < 640 || this._shortPanel;
        if (compact === this._compactPanel) return;
        this._compactPanel = compact;
        this._panelCollapsed = compact;
    });

    private _el: HTMLDivElement | null = null;
    private _map: PlatformMap | null = null;
    private _maplibre: MapLibreModule | null = null;
    private _mapCtl: SliceControllerOf<typeof geoMapSlice> | null = null;
    private _featuresOp: OpControllerOf<typeof geoLayerFeaturesOp> | null = null;
    private _layersOp: OpControllerOf<typeof geoLayersOp> | null = null;
    private _nearestOp: OpControllerOf<typeof geoAddressNearestOp> | null = null;
    private _suggestOp: OpControllerOf<typeof geoAddressSuggestOp> | null = null;
    private _routeOp: OpControllerOf<typeof geoRouteOp> | null = null;
    private _isoOp: OpControllerOf<typeof geoIsochroneOp> | null = null;
    private _routeSeq = 0;
    private _isoSeq = 0;
    private readonly _theme = this.select((s) => s.theme.mode);
    private _scheme: BasemapScheme = 'light';
    private _schemeMedia: MediaQueryList | null = null;
    private _lpTimer: number | null = null;
    private _mini: PlatformMap | null = null;
    private _balloonPopup: { remove(): void } | null = null;
    private _locateWatchId: number | null = null;
    private _userLocation: FeatureCollection = _EMPTY_FC;
    private _refreshTimer: number | null = null;
    private _suggestTimer: number | null = null;
    private _hintPopup: { remove(): void; setLngLat(l: unknown): unknown } | null = null;
    private _cardPopup: { remove(): void } | null = null;
    private _pinnedBuilding: GeoJSON.Feature | null = null;
    private _buildingGrowRaf = 0;
    private _hoverBuilding: GeoJSON.Feature | null = null;
    private _zoneDraw: ZoneDraw | null = null;
    private _locateMarker: { remove(): void } | null = null;
    private _domMarkers: { remove(): void }[] = [];
    private _clusterHandlersBound = false;
    private _rulerPoints: LngLat[] = [];
    private _configLayersApplied = false;
    private _mapLayers = new Set<string>();
    private _pendingStyle: { zones: ReturnType<ZoneDraw['draw']['getSnapshot']> } | null = null;

    constructor() {
        super();
        this.config = {};
        this._ready = false;
        this._zoneStats = null;
        this._mode = 'select';
        this._error = null;
        this._searchQuery = '';
        this._suggestItems = [];
        this._suggestOpen = false;
        this._suggestBusy = false;
        this._fullscreen = false;
        this._layersOpen = false;
        this._menu = null;
        this._searchPin = null;
        this._bearing = 0;
        this._routeInfo = null;
        this._routeBusy = false;
        this._routeBuildPts = [];
        this._routeLegsOpen = false;
        this._toast = '';
        this._tilted = false;
        this._panelCollapsed = false;
        this._compactPanel = false;
        this._shortPanel = false;
    }

    /** MapLibre-карта — для потребителей, которым нужен прямой API (fitBounds и т.п.). */
    getMap(): PlatformMap | null {
        return this._map;
    }

    /** TerraDraw-инстанс режима `draw` — контролы редактора зовут setMode/clear. */
    getDraw(): ZoneDraw | null {
        return this._zoneDraw;
    }

    /** Принудительный рефетч фич слоёв (после админ-правки снаружи). */
    refresh(): void {
        this._refresh();
    }

    /** Пересчёт canvas под текущий размер контейнера (после смены layout хостом). */
    resize(): void {
        this._map?.resize();
    }

    private get _layersFetch(): boolean {
        return this.config.layers?.fetch !== false;
    }

    private get _hoverEnabled(): boolean {
        return this.config.featureCards?.hover !== false;
    }

    private get _clickCardEnabled(): boolean {
        return this.config.featureCards?.click !== false;
    }

    private get _layerNames(): string[] {
        return (this._layersOp?.lastResult?.layers ?? []).map((l: GeoLayerInfo) => l.name);
    }

    private _layerColor(name: string): string {
        return (
            (this._layersOp?.lastResult?.layers ?? []).find((l) => l.name === name)?.color ??
            '#475569'
        );
    }

    private _layerMinZoom(name: string): number {
        return (this._layersOp?.lastResult?.layers ?? []).find((l) => l.name === name)?.min_zoom ?? 0;
    }

    private get _showMiniMap(): boolean {
        return this.config.controls?.miniMap === true && this._ready && !this._compactPanel;
    }

    private get _interactive(): boolean {
        return this.config.interactive !== false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.config.addressesPanel || this.config.controls) this._panelSize.observe(this);
        const syncScheme = () => {
            if (this._ready && this._schemeSource === 'platform') this._applyScheme(this._resolveScheme());
        };
        this.useEvent(CoreEvents.THEME_CHANGED, syncScheme);
        this.useEvent(CoreEvents.THEME_SYSTEM_CHANGED, syncScheme);
        if (this._layersFetch) {
            this._mapCtl = this.useSlice('geo/map');
            this._featuresOp = this.useOp('geo/layer_features');
            this._layersOp = this.useOp('geo/layers');
            void this._layersOp.run({});
        }
        if (this.config.controls?.locate === true || this.config.contextMenu === true) {
            this._nearestOp = this.useOp('geo/addresses_nearest');
        }
        if (this.config.controls?.search === true && this.config.search !== false) {
            this._suggestOp = this.useOp('geo/addresses_suggest');
        }
        if (this.config.route) {
            this._routeOp = this.useOp('geo/route');
        }
        if (this.config.isochrone) {
            this._isoOp = this.useOp('geo/isochrone');
        }
    }

    override render() {
        const cls = `pm-wrap${this._shortPanel ? ' short' : ''}${this._interactive ? ' interactive' : ''}${this._ready ? ' ready' : ''}${this._mode === 'ruler' || this._mode === 'area' ? ' ruler' : ''}${this._mode === 'route' ? ' route-build' : ''}`;
        const panel = this.config.addressesPanel;
        return html`
            ${maplibreCssLink()}
            <div class=${cls} @click=${() => (this._menu = null)}>
                <div
                    class="map-canvas"
                    @mousedown=${(e: MouseEvent) => e.stopPropagation()}
                    @touchstart=${this._onTouchStart}
                    @touchmove=${this._onTouchCancel}
                    @touchend=${this._onTouchCancel}
                    @touchcancel=${this._onTouchCancel}
                    @wheel=${(e: WheelEvent) => e.stopPropagation()}
                    @contextmenu=${this._onContextMenu}
                ></div>
                ${this._renderSearch()}
                ${this._renderControls()}
                ${this._renderRouteChip()}
                ${this.config.draw ? this._renderZoneStats() : nothing}
                ${panel ? this._renderAddressesPanel(panel) : nothing}
                ${this._showMiniMap ? html`<div class="pm-minimap" @click=${(e: Event) => e.stopPropagation()}></div>` : nothing}
                ${this._menu ? this._renderMenu() : nothing}
                ${this._toast !== '' ? html`<div class="pm-toast" role="status">${this._toast}</div>` : nothing}
                ${!this._ready && this._error === null ? html`<div class="pm-overlay pm-loading"><span class="pm-spinner"></span>${this.t('map.loading')}</div>` : nothing}
                ${this._error !== null
                    ? html`<div class="pm-overlay pm-error">
                          <div class="pm-error-title">${this.t('map.error_title')}</div>
                          <button type="button" class="pm-retry" @click=${this._onRetry}>${this.t('map.retry')}</button>
                      </div>`
                    : nothing}
            </div>
        `;
    }

    private _renderSearch() {
        const enabled = this.config.controls?.search === true && this.config.search !== false && this._interactive;
        if (!enabled) return nothing;
        const cfg = typeof this.config.search === 'object' ? this.config.search : undefined;
        return html`
            <div class=${`pm-search${this.config.addressesPanel ? ' with-panel' : ''}`}>
                <input
                    class="pm-search-input"
                    aria-label=${cfg?.placeholder || this.t('map.search_placeholder')}
                    type="text"
                    .value=${this._searchQuery}
                    placeholder=${cfg?.placeholder ?? this.t('map.search_placeholder')}
                    @input=${this._onSearchInput}
                    @focus=${() => (this._suggestOpen = this._suggestItems.length > 0)}
                    @keydown=${this._onSearchKeydown}
                />
                ${this._suggestBusy ? html`<span class="pm-search-busy"></span>` : nothing}
                ${this._suggestOpen && this._suggestItems.length > 0
                    ? html`<div class="pm-suggest">
                          ${this._suggestItems.map(
                              (hit, i) => html`
                                  <button
                                      type="button"
                                      class="pm-suggest-item"
                                      @mousedown=${(e: MouseEvent) => {
                                          e.preventDefault();
                                          this._pickSuggest(hit);
                                      }}
                                  >
                                      <span class="pm-suggest-name">${hit.display_name}</span>
                                      ${hit.city ? html`<span class="pm-suggest-sub">${hit.city}</span>` : nothing}
                                  </button>
                              `,
                          )}
                      </div>`
                    : nothing}
            </div>
        `;
    }

    private _renderControls() {
        const c = this.config.controls ?? {};
        const zoom = c.zoom !== false && this._ready && this._interactive;
        const layers = c.layers !== false && this._ready && this._layerNames.length > 0;
        const locate = c.locate === true && this._ready && this._interactive;
        const actions: MapAction[] = [];
        if (this._ready) {
            if (c.ruler && this._interactive) actions.push({ id: 'ruler', icon: 'ruler', label: this.t('map.ruler'), selected: this._mode === 'ruler', run: () => this._toggleRuler('ruler') });
            if (c.rulerArea && this._interactive) actions.push({ id: 'ruler-area', icon: 'square', label: this.t('map.ruler_area'), selected: this._mode === 'area', run: () => this._toggleRuler('area') });
            if (c.fit) actions.push({ id: 'fit', icon: 'expand', label: this.t('map.fit'), run: this._fitContent });
            if (c.compass) actions.push({ id: 'compass', icon: 'rotate-ccw', label: this.t('map.compass'), run: this._resetNorth });
            if (c.scheme) actions.push({ id: 'scheme', icon: this._scheme === 'dark' ? 'sun' : 'moon', label: this.t(this._scheme === 'dark' ? 'map.scheme_light' : 'map.scheme_dark'), run: this._toggleScheme });
            if (c.route && this._interactive && this._routeCfg?.build) actions.push({ id: 'route', icon: 'git-branch', label: this.t('map.route_build'), selected: this._mode === 'route', run: this._toggleRouteBuild });
            if (c.export) actions.push({ id: 'export-png', icon: 'download', label: this.t('map.export_png'), run: this._exportPng });
            if (c.tilt) actions.push({ id: 'tilt', icon: 'box', label: this.t('map.tilt'), selected: this._tilted, run: this._toggleTilt });
            if (c.share) actions.push({ id: 'share', icon: 'share', label: this.t('map.share'), run: this._shareLink });
            if (c.fullscreen) actions.push({ id: 'fullscreen', icon: this._fullscreen ? 'minimize' : 'fullscreen', label: this.t(this._fullscreen ? 'map.exit_fullscreen' : 'map.fullscreen'), run: this._toggleFullscreen });
        }
        const status = this.config.statusBar === true && this._ready;
        if (!status && !zoom && !layers && !locate && !actions.length) return nothing;
        const hidden = this._mapCtl?.value.hidden ?? {};
        return html`
            <div class="pm-controls">
                ${zoom
                    ? html`<div class="pm-ctrl pm-zoom">
                          <button type="button" aria-label=${this.t('map.zoom_in')} title=${this.t('map.zoom_in')} @click=${() => this._map?.zoomIn()}><platform-icon name="plus" size="18"></platform-icon></button>
                          <button type="button" aria-label=${this.t('map.zoom_out')} title=${this.t('map.zoom_out')} @click=${() => this._map?.zoomOut()}><platform-icon name="minus" size="18"></platform-icon></button>
                      </div>`
                    : nothing}
                ${locate
                    ? html`<button
                          type="button"
                          class="pm-ctrl pm-icon-btn"
                          data-action="locate"
                          aria-label=${this.t('map.locate')} title=${this.t('map.locate')}
                          @click=${this._onLocate}
                      >
                          <platform-icon name="target" size="18"></platform-icon>
                      </button>`
                    : nothing}
                ${this._renderMapActions(actions)}
                ${layers
                    ? html`<button
                          type="button"
                          class="pm-ctrl pm-icon-btn pm-layers-toggle"
                          aria-label=${this.t('map.layers')}
                          title=${this.t('map.layers')}
                          aria-expanded=${String(this._layersOpen)}
                          aria-controls="pm-layers"
                          @click=${() => { this._layersOpen = !this._layersOpen; }}
                      ><platform-icon name="layers" size="18"></platform-icon></button>
                      <div id="pm-layers" class="pm-ctrl pm-layers">
                          ${(this._layersOp!.lastResult!.layers ?? []).map(
                              (layer: GeoLayerInfo) => html`
                                  <button
                                      type="button"
                                      class=${hidden[layer.name] ? '' : 'active'}
                                      aria-pressed=${String(!hidden[layer.name])}
                                      style="--swatch:${layer.color}"
                                      @click=${() => this._toggleLayer(layer.name)}
                                  >
                                      <span class="pm-dot"></span>${this.t(`layers.${layer.name}`)}
                                      <span class="pm-count">${(layer.features ?? 0).toLocaleString()}</span>
                                  </button>
                              `,
                          )}
                      </div>`
                    : nothing}
                ${status ? this._renderStatusBar() : nothing}
            </div>
        `;
    }

    private _renderMapActions(actions: MapAction[]) {
        if (!actions.length) return nothing;
        if (!this._compactPanel || actions.length <= (this._shortPanel ? 1 : 3)) {
            const buttons = actions.map(action => html`
                <button type="button" class=${`pm-ctrl pm-icon-btn${action.selected ? ' active' : ''}`}
                    data-action=${action.id} title=${action.label} aria-label=${action.label}
                    aria-pressed=${action.selected === undefined ? nothing : String(action.selected)}
                    @click=${action.run}>
                    ${action.id === 'compass'
                        ? html`<span class="pm-compass-arrow" style="transform:rotate(${-this._bearing}deg)">▲</span>`
                        : html`<platform-icon name=${action.icon} size="18"></platform-icon>`}
                </button>
            `);
            return actions.length <= 3 ? buttons : html`<div class="pm-ctrl pm-tools">${buttons}</div>`;
        }
        const label = this.t('map.tools');
        return html`
            <button type="button" class=${`pm-ctrl pm-icon-btn${actions.some(action => action.selected) ? ' active' : ''}`} aria-haspopup="menu" aria-expanded="false"
                title=${label} aria-label=${label} @click=${this._toggleTools}>
                <platform-icon name="more-vert" size="18"></platform-icon>
            </button>
            <platform-popover placement="bottom-end"
                @popover-open=${this._toolsOpened}
                @popover-close=${this._toolsClosed}>
                <platform-menu aria-label=${label} .items=${actions}
                    @menu-select=${(event: CustomEvent<{ id: string }>) => {
                        const action = actions.find(item => item.id === event.detail.id);
                        if (!action) throw new Error('platform-map: unknown tool');
                        this.renderRoot.querySelector<PlatformPopover>('platform-popover')?.hide();
                        action.run();
                    }}></platform-menu>
            </platform-popover>
        `;
    }

    private _toggleTools(event: MouseEvent): void {
        if (!(event.currentTarget instanceof HTMLButtonElement)) return;
        this.renderRoot.querySelector<PlatformPopover>('platform-popover')?.toggle(event.currentTarget);
    }

    private _toolsOpened(event: Event): void {
        const popup = event.currentTarget;
        if (!(popup instanceof PlatformPopover) || !(popup.anchor instanceof HTMLElement)) return;
        popup.anchor.setAttribute('aria-expanded', 'true');
        const menu = popup.querySelector('platform-menu');
        if (menu instanceof PlatformMenu) menu.focusFirstItem();
    }

    private _toolsClosed(event: Event): void {
        const popup = event.currentTarget;
        if (!(popup instanceof PlatformPopover) || !(popup.anchor instanceof HTMLElement)) return;
        popup.anchor.setAttribute('aria-expanded', 'false');
        const focused = this.shadowRoot?.activeElement;
        if (!focused || popup.contains(focused)) popup.anchor.focus({ preventScroll: true });
    }

    private _zoomLabel() {
        const zoom = this._map ? Math.round(this._map.getZoom() * 10) / 10 : 0;
        const bearing = Math.abs(this._bearing) >= 1 ? ` ↻${Math.round(this._bearing)}°` : '';
        return `${bearing} z${zoom}`;
    }

    private _renderStatusBar() {
        return html`<div class="pm-status"><span class="pm-status-coords" .textContent=${this._cursorText}></span><span class="pm-status-zoom" .textContent=${this._zoomLabel()}></span></div>`;
    }

    private _renderMenu() {
        const m = this._menu!;
        const route = this._routeCfg !== null;
        return html`
            <div class="pm-menu" style="left:${m.x}px; top:${m.y}px" @click=${(e: Event) => e.stopPropagation()}>
                <button type="button" data-action="whats-here" @click=${() => this._menuWhatsHere(m.lngLat)}>${this.t('map.whats_here')}</button>
                ${route
                    ? html`<button type="button" data-action="route-from" @click=${() => this._menuRouteFrom(m.lngLat)}>${this.t('map.route_from')}</button>
                          <button type="button" data-action="route-to" @click=${() => this._menuRouteTo(m.lngLat)}>${this.t('map.route_to')}</button>`
                    : nothing}
                <button type="button" data-action="copy-coords" @click=${() => this._menuCopyCoords(m.lngLat)}>${this.t('map.copy_coords')}</button>
            </div>
        `;
    }

    /** Чип маршрута: режимы car/foot/bike/scooter + «N км · M мин» + очистка. */
    private _renderRouteChip() {
        const cfg = this.config.route;
        if (!cfg || this._interactive === false) return nothing;
        const info = this._routeInfo;
        const pts = this._routePoints();
        const modes: PlatformMapRouteMode[] = ['car', 'foot', 'bike', 'scooter'];
        const modeIcons: Record<PlatformMapRouteMode, string> = { car: 'route-car', foot: 'route-walk', bike: 'route-bike', scooter: 'route-scooter' };
        const cur = cfg.mode ?? 'car';
        const showPanel = cfg.panel !== false;
        const building = this._mode === 'route';
        // Ничего не рисуем, пока нет ни линии, ни активного строительства.
        if (!info && !this._routeBusy && !building) return nothing;
        return html`
            <div class="pm-route-chip">
                ${showPanel
                    ? html`<span class="pm-route-modes">
                          ${modes.map(
                              (m) => html`<button
                                  type="button"
                                  class=${m === cur ? 'active' : ''}
                                  data-mode=${m}
                                  aria-label=${this.t(`map.mode_${m}`)}
                                  aria-pressed=${String(m === cur)}
                                  title=${this.t(`map.mode_${m}`)}
                                  @click=${() => this._setRouteMode(m)}
                              >
                                  <platform-icon name=${modeIcons[m]} size="18"></platform-icon>
                              </button>`,
                          )}
                      </span>`
                    : nothing}
                <div class="pm-route-summary">
                    ${this._routeBusy
                        ? html`<span class="pm-route-busy"></span>`
                        : info
                          ? html`<span class="pm-route-text">${this._fmtDist(info.distanceM)} · ${this._fmtDuration(info.durationS)}</span>`
                          : building
                            ? html`<span class="pm-route-hint">${this.t(this._routeBuildPts.length === 0 ? 'map.route_hint_a' : 'map.route_hint_b')}</span>`
                            : nothing}
                    ${pts.length >= 2
                        ? html`<button type="button" class="pm-route-clear" data-action="route-swap" aria-label=${this.t('map.route_swap')} title=${this.t('map.route_swap')} @click=${this._swapRoute}><platform-icon name="swap-horiz" size="16"></platform-icon></button>`
                        : nothing}
                    ${info && info.legs.length > 1
                        ? html`<button
                              type="button"
                              class="pm-route-clear"
                              data-action="route-legs"
                              aria-label=${this.t('map.route_legs')} title=${this.t('map.route_legs')}
                              @click=${() => {
                                  this._routeLegsOpen = !this._routeLegsOpen;
                              }}
                              ><platform-icon name="more-vert" size="16"></platform-icon></button>`
                        : nothing}
                    <button type="button" class="pm-route-clear" data-action="route-clear" aria-label=${this.t('map.route_clear')} title=${this.t('map.route_clear')} @click=${this.clearRoute}><platform-icon name="close" size="16"></platform-icon></button>
                </div>
                ${info && this._routeLegsOpen && info.legs.length > 1
                    ? html`<div class="pm-route-legs">
                          ${info.legs.map(
                              (leg, i) => html`<div class="pm-route-leg">
                                  <span class="pm-route-leg-pts">${String.fromCharCode(65 + i)} → ${String.fromCharCode(66 + i)}</span>
                                  <span class="pm-route-leg-m">${this._fmtDist(leg.distanceM)} · ${this._fmtDuration(leg.durationS)}</span>
                              </div>`,
                          )}
                      </div>`
                    : nothing}
            </div>
        `;
    }

    private _fmtDuration(s: number): string {
        const m = Math.round(s / 60);
        if (m < 60) return `${m} ${this.t('map.min')}`;
        return `${Math.floor(m / 60)} ${this.t('map.hr')} ${m % 60} ${this.t('map.min')}`;
    }

    /** «111 м» / «1.2 км» — единицы по величине, не всегда км. */
    private _fmtDist(m: number): string {
        return m >= 1000
            ? `${(m / 1000).toFixed(1)} ${this.t('map.km')}`
            : `${Math.round(m)} ${this.t('map.m')}`;
    }

    /** «420 м²» / «0.85 км²» — то же для площади. */
    private _fmtAreaM2(m2: number): string {
        return m2 >= 1_000_000
            ? `${fmtArea(m2)} ${this.t('map.km2')}`
            : `${Math.round(m2)} ${this.t('map.m2')}`;
    }

    private _renderZoneStats() {
        const s = this._zoneStats;
        if (!s) return nothing;
        return html`
            <div class="pm-stats${this._showMiniMap ? ' pm-stats-raised' : ''}">
                <span>${this.t('zone_editor.area')} <b>${this._fmtAreaM2(s.areaM2)}</b></span>
                <span>${this.t('zone_editor.perimeter')} <b>${this._fmtDist(s.perimeterM)}</b></span>
                ${!s.valid ? html`<span class="pm-stats-err">${this.t('zone_editor.self_intersection')}</span>` : nothing}
            </div>
        `;
    }

    private _renderAddressesPanel(panel: { zone?: Polygon | MultiPolygon | null; title?: string }) {
        return html`
            <div class="pm-panel${this._panelCollapsed ? ' collapsed' : ''}">
                <platform-zone-address-panel
                    .collapsed=${this._panelCollapsed}
                    .zone=${panel.zone ?? null}
                    .title=${panel.title ?? this.t('map.addresses_title')}
                    .addressesOpName=${'geo/addresses_in_zone'}
                    @address-hover=${this._onAddressHover}
                    @collapsed-changed=${(e: CustomEvent<{ collapsed: boolean }>) => {
                        this._panelCollapsed = e.detail.collapsed === true;
                    }}
                ></platform-zone-address-panel>
            </div>
        `;
    }

    private _toggleLayer(name: string): void {
        this._mapCtl?.toggle({ name });
        this._applyVisibility();
        this.dispatchEvent(new CustomEvent('pm-layer-toggle', { detail: { name }, bubbles: true, composed: true }));
    }

    private _onAddressHover(e: Event): void {
        const detail = (e as CustomEvent<{ lat?: number; lng?: number }>).detail;
        this.dispatchEvent(new CustomEvent('pm-address-hover', { detail, bubbles: true, composed: true }));
        const map = this._map;
        const src = map?.getSource('pm-addr-hl') as
            | { setData(d: FeatureCollection): Promise<void> }
            | undefined;
        if (!src) return;
        const ok = typeof detail?.lat === 'number' && typeof detail.lng === 'number';
        void src.setData(
            ok
                ? {
                      type: 'FeatureCollection',
                      features: [
                          {
                              type: 'Feature',
                              properties: {},
                              geometry: { type: 'Point', coordinates: [detail.lng!, detail.lat!] },
                          },
                      ],
                  }
                : _EMPTY_FC,
        );
    }

    // ---- Search ----

    private _onSearchInput = (e: Event): void => {
        const q = (e.target as HTMLInputElement).value;
        this._searchQuery = q;
        if (this._suggestTimer !== null) window.clearTimeout(this._suggestTimer);
        if (q.trim().length < 2 || !this._suggestOp) {
            this._suggestItems = [];
            this._suggestOpen = false;
            this._suggestBusy = false;
            return;
        }
        this._suggestBusy = true;
        const op = this._suggestOp;
        this._suggestTimer = window.setTimeout(() => {
            const cfg = typeof this.config.search === 'object' ? this.config.search : undefined;
            const c = this._map?.getCenter();
            void op
                .run({
                    q: q.trim(),
                    limit: cfg?.limit ?? 7,
                    ...(c ? { lat: c.lat, lng: c.lng } : {}),
                })
                .then((res) => {
                if (this._suggestOp !== op) return;
                this._suggestBusy = false;
                this._suggestItems = res?.items ?? [];
                this._suggestOpen = this._suggestItems.length > 0;
            });
        }, 220);
    };

    private _onSearchKeydown = (e: KeyboardEvent): void => {
        if (e.key === 'Escape') {
            this._suggestOpen = false;
            (e.target as HTMLInputElement).blur();
        } else if (e.key === 'Enter' && this._suggestItems.length > 0) {
            e.preventDefault();
            this._pickSuggest(this._suggestItems[0]!);
        }
    };

    private _pickSuggest(hit: GeoAddressHit): void {
        const map = this._map;
        this._suggestOpen = false;
        this._searchQuery = hit.display_name;
        if (!map) return;
        const cfg = typeof this.config.search === 'object' ? this.config.search : undefined;
        const lngLat: LngLat = [hit.lng, hit.lat];
        map.easeTo({ center: lngLat, zoom: cfg?.flyZoom ?? 16, duration: 700 });
        if (cfg?.pin !== false) {
            this._searchPin = lngLat;
            this._syncSearchPin();
        }
        this.dispatchEvent(new CustomEvent('pm-search-select', { detail: { hit }, bubbles: true, composed: true }));
    }

    private _syncSearchPin(): void {
        const pin = this._searchPin;
        const fc: FeatureCollection = pin
            ? {
                  type: 'FeatureCollection',
                  features: [
                      { type: 'Feature', geometry: { type: 'Point', coordinates: pin }, properties: {} },
                  ],
              }
            : _EMPTY_FC;
        this._setSourceData('pm-search-pin', fc);
    }

    // ---- Ruler ----

    private _toggleRuler(mode: 'ruler' | 'area'): void {
        if (this._mode === mode) {
            this._exitRuler();
            return;
        }
        this._mode = mode;
        this._rulerPoints = [];
        this._hideHint();
        this._syncRuler();
    }

    private _exitRuler(): void {
        this._mode = 'select';
        this._emitRuler(true);
    }

    private _rulerAddPoint(lngLat: LngLat): void {
        this._rulerPoints = [...this._rulerPoints, lngLat];
        this._syncRuler();
        this._emitRuler(false);
    }

    private _rulerDistanceM(): number {
        let d = 0;
        for (let i = 1; i < this._rulerPoints.length; i++) {
            d += haversineM(this._rulerPoints[i - 1]!, this._rulerPoints[i]!);
        }
        return d;
    }

    private _rulerAreaM2(): number {
        return this._rulerPoints.length >= 3 ? ringAreaM2(this._rulerPoints) : 0;
    }

    private _syncRuler(): void {
        const pts = this._rulerPoints;
        const area = this._mode === 'area';
        const features: Feature[] = pts.map((p, i) => ({
            type: 'Feature',
            geometry: { type: 'Point', coordinates: p },
            properties: {
                idx: i,
                label:
                    i === 0
                        ? ''
                        : area
                          ? ''
                          : this._fmtDist(haversineM(pts[i - 1]!, p)),
                total:
                    i === pts.length - 1 && pts.length > 1
                        ? area
                            ? pts.length >= 3
                                ? this._fmtAreaM2(this._rulerAreaM2())
                                : ''
                            : this._fmtDist(this._rulerDistanceM())
                        : '',
            },
        }));
        if (area) {
            if (pts.length >= 3) {
                features.push({
                    type: 'Feature',
                    geometry: { type: 'Polygon', coordinates: [[...pts, pts[0]!]] },
                    properties: { area: true },
                });
            }
            if (pts.length > 1) {
                features.push({
                    type: 'Feature',
                    geometry: { type: 'LineString', coordinates: [...pts, pts[0]!] },
                    properties: {},
                });
            }
        } else if (pts.length > 1) {
            features.push({
                type: 'Feature',
                geometry: { type: 'LineString', coordinates: pts },
                properties: {},
            });
        }
        this._setSourceData('pm-ruler', { type: 'FeatureCollection', features });
    }

    private _emitRuler(finished: boolean): void {
        this.dispatchEvent(
            new CustomEvent('pm-ruler-change', {
                detail: {
                    points: this._rulerPoints,
                    distanceM: this._rulerDistanceM(),
                    areaM2: this._rulerAreaM2(),
                    mode: this._mode,
                    finished,
                },
                bubbles: true,
                composed: true,
            }),
        );
    }

    /** Очистить линейку из хоста (или повторным кликом по контролу). */
    clearRuler(): void {
        this._rulerPoints = [];
        this._syncRuler();
    }

    // ---- Route / isochrone / scheme / compass ----

    private get _routeCfg(): Exclude<PlatformMapConfig['route'], false | undefined> | null {
        return this.config.route || null;
    }

    /** Очистка маршрута (линия, точки, чип); хост может звать напрямую. */
    clearRoute = (): void => {
        this._routeBuildPts = [];
        this._routeInfo = null;
        this._routeBusy = false;
        this._mode = 'select';
        this._setSourceData('pm-route', _EMPTY_FC);
        this._setSourceData('pm-route-pts', _EMPTY_FC);
        // config.route.points — базовый маршрут хоста; build-точки очищены →
        // refresh вернёт его на карту, а без точек просто прячет чип.
        this._refreshRoute();
    };

    /** Кнопка «маршрут»: вход/выход в режим построения кликами. */
    private _toggleRouteBuild = (): void => {
        if (this._mode === 'route') {
            this._mode = 'select';
            if (!this._routeBuildPts.length) this._refreshRoute();
            return;
        }
        this._mode = 'route';
        this._routeBuildPts = [];
        this._refreshRoute();
        this._hideHint();
    };

    private _setRouteMode(mode: PlatformMapRouteMode): void {
        const cfg = this._routeCfg;
        if (!cfg) return;
        this.config = { ...this.config, route: { ...cfg, mode } };
        this._refreshRoute();
    }

    /** ⇅ в чипе: разворачивает порядок точек (B становится стартом). */
    private _swapRoute = (): void => {
        const pts = this._routePoints();
        if (pts.length < 2) return;
        this._routeBuildPts = [...pts].reverse();
        this._refreshRoute();
    };

    /** Контекстное меню: «маршрут отсюда» — точка A = место клика. */
    private _menuRouteFrom(lngLat: LngLat): void {
        this._menu = null;
        const pts = this._routePoints();
        this._routeBuildPts = [lngLat, ...pts.slice(1)];
        this._refreshRoute();
    }

    /** Контекстное меню: «маршрут сюда» — последняя точка = место клика. */
    private _menuRouteTo(lngLat: LngLat): void {
        this._menu = null;
        const pts = this._routePoints();
        this._routeBuildPts = pts.length >= 2 ? [...pts.slice(0, -1), lngLat] : [...pts, lngLat];
        this._refreshRoute();
    }

    /** Экспорт видимой области в PNG (нужен preserveDrawingBuffer). */
    private _exportPng = (): void => {
        const map = this._map;
        if (!map) return;
        const canvas = map.getCanvas();
        const a = document.createElement('a');
        a.href = canvas.toDataURL('image/png');
        a.download = 'map.png';
        a.click();
        this.dispatchEvent(new CustomEvent('pm-export', { detail: { format: 'png' }, bubbles: true, composed: true }));
    };

    /** 3D-наклон камеры: toggle pitch 0 ↔ ~60°. */
    private _toggleTilt = (): void => {
        const map = this._map;
        if (!map) return;
        this._tilted = !this._tilted;
        map.easeTo({ pitch: this._tilted ? 60 : 0, duration: 400 });
    };

    /** Копия deep-link в буфер: текущий URL + #map= камера; тост-подтверждение. */
    private _shareLink = (): void => {
        const map = this._map;
        const url = new URL(window.location.href);
        if (map) {
            const c = map.getCenter();
            url.hash = `map=${map.getZoom().toFixed(2)}/${c.lat.toFixed(5)}/${c.lng.toFixed(5)}`;
        }
        const link = url.toString();
        void navigator.clipboard
            ?.writeText(link)
            .catch(() => {
                const input = document.createElement('input');
                input.value = link;
                document.body.appendChild(input);
                input.select();
                document.execCommand('copy');
                input.remove();
            });
        this._showToast(this.t('map.link_copied'));
        this.dispatchEvent(new CustomEvent('pm-share', { detail: { url: link }, bubbles: true, composed: true }));
    };

    private _toastTimer: ReturnType<typeof setTimeout> | null = null;

    /** Краткое всплывающее сообщение внизу карты (share, копия координат). */
    private _showToast(text: string): void {
        this._toast = text;
        if (this._toastTimer) clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this._toast = '';
        }, 2200);
    }

    /** Точки маршрута: build-состояние (клики/меню) важнее config.points. */
    private _routePoints(): LngLat[] {
        const cfg = this._routeCfg;
        if (!cfg) return [];
        if (this._mode === 'route' || this._routeBuildPts.length) return this._routeBuildPts;
        return cfg.points ?? [];
    }

    /** Пересчёт маршрута: плечи параллельно, линия + точки + чип + fit. */
    private _refreshRoute(): void {
        const map = this._map;
        // An empty manual route must also invalidate any outstanding host route.
        const seq = ++this._routeSeq;
        const op = this._routeOp;
        const cfg = this._routeCfg;
        if (!map || !cfg) return;
        const pts = this._routePoints();
        this._syncRoutePoints(pts);
        if (pts.length < 2 || !op) {
            this._routeInfo = null;
            this._routeBusy = false;
            this._setSourceData('pm-route', _EMPTY_FC);
            return;
        }
        const mode = cfg.mode ?? 'car';
        this._routeBusy = true;
        const legs = pts.slice(0, -1).map(
            (p, i): Promise<unknown> =>
                op.run({
                    from_point: { lng: p[0], lat: p[1] },
                    to_point: { lng: pts[i + 1]![0], lat: pts[i + 1]![1] },
                    mode,
                }),
        );
        void Promise.all(legs).then((results) => {
            if (seq !== this._routeSeq) return;
            this._routeBusy = false;
            const features: Feature[] = [];
            const legs: { distanceM: number; durationS: number }[] = [];
            let distanceM = 0;
            let durationS = 0;
            for (const res of results) {
                const r = res as { distance_m?: number; duration_s?: number; geometry?: { type: string; coordinates: unknown } | null } | null;
                if (!r?.geometry) continue;
                distanceM += r.distance_m ?? 0;
                durationS += r.duration_s ?? 0;
                legs.push({ distanceM: r.distance_m ?? 0, durationS: r.duration_s ?? 0 });
                features.push({ type: 'Feature', geometry: r.geometry as Feature['geometry'], properties: {} });
            }
            this._setSourceData('pm-route', { type: 'FeatureCollection', features });
            if (features.length === 0) {
                this._routeInfo = null;
                return;
            }
            this._routeInfo = { distanceM, durationS, legs };
            if (cfg.fit !== false) {
                this._fitFeatures(features);
            }
            this.dispatchEvent(
                new CustomEvent('pm-route', {
                    detail: { distanceM, durationS, mode, points: pts },
                    bubbles: true,
                    composed: true,
                }),
            );
        });
    }

    private _fitFeatures(features: Feature[]): void {
        const map = this._map;
        if (!map) return;
        let w = Infinity;
        let e = -Infinity;
        let s = Infinity;
        let n = -Infinity;
        const walk = (c: unknown): void => {
            if (!Array.isArray(c)) return;
            const [x, y] = c as [number, number];
            if (typeof x === 'number' && typeof y === 'number') {
                w = Math.min(w, x);
                e = Math.max(e, x);
                s = Math.min(s, y);
                n = Math.max(n, y);
                return;
            }
            for (const cc of c) walk(cc);
        };
        for (const f of features) walk((f.geometry as { coordinates?: unknown })?.coordinates);
        if (!Number.isFinite(w)) return;
        if (w === e && s === n) map.easeTo({ center: [w, s], duration: 500 });
        else map.fitBounds([[w, s], [e, n]], { padding: 80, duration: 600 });
    }

    /** A/B/via-точки маршрута с буквенными лейблами. */
    private _syncRoutePoints(pts: LngLat[]): void {
        const letters = 'ABCDEFGH';
        const features: Feature[] = pts.map((p, i) => ({
            type: 'Feature',
            geometry: { type: 'Point', coordinates: p },
            properties: { label: letters[i] ?? `${i + 1}`, end: i === 0 || i === pts.length - 1 },
        }));
        this._setSourceData('pm-route-pts', { type: 'FeatureCollection', features });
    }

    /** Клик в build-режиме: добавить точку и пересчитать. */
    private _routeAddPoint(lngLat: LngLat): void {
        if (this._routeBuildPts.length >= 8) return;
        this._routeBuildPts = [...this._routeBuildPts, lngLat];
        this.dispatchEvent(new CustomEvent('pm-route-point', { detail: { lngLat, count: this._routeBuildPts.length }, bubbles: true, composed: true }));
        this._refreshRoute();
    }

    /** Контуры достижимости: N опов параллельно, бóльшие — под меньшими. */
    private _refreshIso(): void {
        const map = this._map;
        const op = this._isoOp;
        const cfg = this.config.isochrone;
        if (!map || !cfg || !op) return;
        const minutes = [...cfg.minutes].sort((a, b) => b - a);
        const mode = cfg.mode ?? 'car';
        const seq = ++this._isoSeq;
        void Promise.all(
            minutes.map((m) =>
                op.run({ center: { lng: cfg.center[0], lat: cfg.center[1] }, minutes: m, mode }),
            ),
        ).then((results) => {
            if (seq !== this._isoSeq) return;
            const colors = cfg.colors ?? ['#2563eb', '#7c3aed', '#db2777', '#ea580c'];
            const features: Feature[] = [];
            results.forEach((res, i) => {
                const r = res as { polygon?: { type: string; coordinates: unknown } | null } | null;
                if (!r?.polygon) return;
                features.push({
                    type: 'Feature',
                    geometry: r.polygon as Feature['geometry'],
                    properties: {
                        minutes: minutes[i],
                        color: colors[i % colors.length],
                        label: `${minutes[i]} ${this.t('map.min')}`,
                    },
                });
            });
            this._setSourceData('pm-iso', { type: 'FeatureCollection', features });
            const pts: Feature[] = [
                { type: 'Feature', geometry: { type: 'Point', coordinates: cfg.center }, properties: {} },
                ...features
                    .map((f) => {
                        const ring = ((f.geometry as { coordinates?: unknown })?.coordinates as LngLat[][] | undefined)?.[0];
                        const mid = ring?.[Math.floor((ring.length ?? 0) / 2)];
                        return mid
                            ? ({ type: 'Feature', geometry: { type: 'Point', coordinates: mid }, properties: f.properties } as Feature)
                            : null;
                    })
                    .filter((f): f is Feature => f !== null),
            ];
            this._setSourceData('pm-iso-pts', { type: 'FeatureCollection', features: pts });
            this.dispatchEvent(
                new CustomEvent('pm-isochrone', {
                    detail: { center: cfg.center, minutes, count: features.length },
                    bubbles: true,
                    composed: true,
                }),
            );
        });
    }

    private _resetNorth = (): void => {
        this._map?.easeTo({ bearing: 0, pitch: 0, duration: 400 });
    };

    private get _schemeSource() {
        return this.config.scheme ?? 'platform';
    }

    /** Схема по config: 'auto' следует prefers-color-scheme. */
    private _resolveScheme(): BasemapScheme {
        const s = this._schemeSource;
        if (s === 'platform') return this._theme.value;
        if (s === 'auto') {
            return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        }
        return s;
    }

    /** scheme:'auto' — подписка на смену системной темы. */
    private _watchAutoScheme(): void {
        if (this._schemeSource !== 'auto' || this._schemeMedia) return;
        this._schemeMedia = window.matchMedia('(prefers-color-scheme: dark)');
        this._schemeMedia.addEventListener('change', this._onSchemeMedia);
    }

    private _onSchemeMedia = (): void => {
        this._applyScheme(this._resolveScheme());
    };

    private _toggleScheme = (): void => {
        this._applyScheme(this._scheme === 'dark' ? 'light' : 'dark');
    };

    /** Смена схемы с переустановкой всех pm-* источников и слоёв. */
    private _applyScheme(target: BasemapScheme): void {
        const map = this._map;
        if (!map || this._scheme === target) return;
        this._scheme = target;
        // Повторное переключение может опередить style.load. Только последний
        // обработчик устанавливает источники и запрашивает данные для нового стиля.
        // Unregister while the old layers still exist. stop() clears the store.
        const draw = this._zoneDraw?.draw;
        const zones = this._pendingStyle?.zones ?? draw?.getSnapshot().filter(f => f.geometry.type === 'Polygon') ?? [];
        const pending = { zones };
        this._pendingStyle = pending;
        draw?.stop();
        map.once('style.load', () => {
            if (this._map !== map || this._pendingStyle !== pending) return;
            this._pendingStyle = null;
            this._mapLayers = new Set();
            this._installSources(map);
            // Миникарта следует схеме основной карты.
            this._mini?.setStyle(basemapStyleUrl(this._scheme));
            if (draw) {
                draw.start();
                if (zones.length) draw.addFeatures(zones);
            }
            this._syncOverlays();
            this._syncMarkers();
            this._syncSearchPin();
            this._syncRuler();
            this._syncRoutePoints(this._routePoints());
            this._refreshRoute();
            this._refreshIso();
            if (this._interactive && this._layersFetch) {
                this._applyConfigHiddenLayers();
                this._refresh();
            }
        });
        map.setStyle(basemapStyleUrl(target), { diff: false });
    };

    // ---- Fit / fullscreen / retry ----

    private _fitContent = (): void => {
        const map = this._map;
        if (!map) return;
        let w = Infinity;
        let e = -Infinity;
        let s = Infinity;
        let n = -Infinity;
        const extend = (c: unknown): void => {
            if (!Array.isArray(c)) return;
            const [x, y] = c as [number, number];
            if (typeof x === 'number' && typeof y === 'number') {
                w = Math.min(w, x);
                e = Math.max(e, x);
                s = Math.min(s, y);
                n = Math.max(n, y);
                return;
            }
            for (const cc of c) extend(cc);
        };
        const walk = (g: Geometry | null | undefined): void => {
            if (g) extend((g as { coordinates?: unknown }).coordinates);
        };
        for (const m of this.config.markers ?? []) extend(m.lngLat);
        for (const ov of this.config.overlays ?? []) {
            const d = ov.data;
            if (d.type === 'FeatureCollection') for (const f of d.features) walk(f.geometry);
            else walk(d.geometry);
        }
        const style = (map as unknown as { getStyle(): { sources?: Record<string, { data?: FeatureCollection }> } }).getStyle();
        for (const name of this._mapLayers) {
            const data = style?.sources?.[`pm-src-${name}`]?.data;
            if (data) for (const f of data.features ?? []) walk(f.geometry);
        }
        if (!Number.isFinite(w)) return;
        if (w === e && s === n) map.easeTo({ center: [w, s], zoom: 15, duration: 500 });
        else map.fitBounds([[w, s], [e, n]], { padding: 60, duration: 500 });
    };

    private _toggleFullscreen = (): void => {
        const wrap = this.renderRoot.querySelector('.pm-wrap');
        if (!(wrap instanceof HTMLElement)) return;
        if (document.fullscreenElement) {
            void document.exitFullscreen().catch(() => undefined);
        } else {
            void wrap.requestFullscreen?.().catch(() => undefined);
        }
    };

    private _onFullscreenChange = (): void => {
        this._fullscreen = document.fullscreenElement !== null;
        this._map?.resize();
    };

    private _onRetry = (): void => {
        this._error = null;
        void this._initMap();
    };

    // ---- Context menu ----

    private _onContextMenu = (e: MouseEvent): void => {
        const map = this._map;
        if (this.config.contextMenu !== true || !map) return;
        e.preventDefault();
        const el = e.currentTarget as HTMLElement;
        const rect = el.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const ll = (map as unknown as { unproject(p: [number, number]): { lng: number; lat: number } }).unproject([x, y]);
        this._menu = { x, y, lngLat: [ll.lng, ll.lat] };
    };

    /** Долгий тап ≥600мс — то же меню, что и правый клик (тач-устройства). */
    private _onTouchStart = (e: TouchEvent): void => {
        e.stopPropagation();
        if (this.config.contextMenu !== true || e.touches.length !== 1) return;
        if (this._lpTimer !== null) window.clearTimeout(this._lpTimer);
        const t = e.touches[0]!;
        this._lpTimer = window.setTimeout(() => {
            this._lpTimer = null;
            const map = this._map;
            const el = this._el;
            if (!map || !el) return;
            const rect = el.getBoundingClientRect();
            const x = t.clientX - rect.left;
            const y = t.clientY - rect.top;
            const ll = (map as unknown as { unproject(p: [number, number]): { lng: number; lat: number } }).unproject([x, y]);
            this._menu = { x, y, lngLat: [ll.lng, ll.lat] };
        }, 600);
    };

    private _onTouchCancel = (e: TouchEvent): void => {
        e.stopPropagation();
        if (this._lpTimer !== null) {
            window.clearTimeout(this._lpTimer);
            this._lpTimer = null;
        }
    };

    private _menuWhatsHere(lngLat: LngLat): void {
        this._menu = null;
        const map = this._map;
        const maplibre = this._maplibre;
        if (!map || !maplibre || !this._nearestOp) return;
        void this._nearestOp.run({ lat: lngLat[1], lng: lngLat[0], limit: 1 }).then((res) => {
            const hit = res?.items?.[0];
            if (!hit) return;
            this._cardPopup?.remove();
            this._cardPopup = new maplibre.Popup({ closeButton: true, className: 'pm-card-popup', maxWidth: '340px' })
                .setLngLat(lngLat)
                .setHTML(
                    renderFeatureCard(
                        {
                            layer: 'addresses',
                            properties: {
                                display_name: hit.display_name,
                                city: hit.city,
                                street: hit.street,
                                housenumber: hit.housenumber,
                                __coords: `${lngLat[1].toFixed(5)}, ${lngLat[0].toFixed(5)}`,
                            },
                        },
                        (k, vars, ns) => this.t(k, vars, ns),
                        this._layerColor('addresses'),
                    ),
                )
                .addTo(map) as unknown as { remove(): void };
        });
    }

    private _menuCopyCoords(lngLat: LngLat): void {
        this._menu = null;
        const text = `${lngLat[1].toFixed(6)}, ${lngLat[0].toFixed(6)}`;
        void navigator.clipboard?.writeText(text).catch(() => undefined);
        this.dispatchEvent(new CustomEvent('pm-coords-copy', { detail: { lngLat, text }, bubbles: true, composed: true }));
    }

    override firstUpdated(): void {
        this._el = this.renderRoot.querySelector('.map-canvas');
        void this._initMap();
    }

    override updated(changed: PropertyValues): void {
        if (changed.has('_ready') || changed.has('_compactPanel') || changed.has('config')) {
            if (!this._showMiniMap) this._removeMiniMap();
            else if (!this._mini) {
                const miniEl = this.renderRoot.querySelector<HTMLElement>('.pm-minimap');
                if (miniEl) void this._initMiniMap(miniEl);
            }
        }
        if (!changed.has('config') || !this._ready) return;
        // Контроллеры op/slice при изменении состояния зовут host.requestUpdate —
        // выносим side-effects в микротаск, чтобы не планировать update
        // внутри завершённого цикла (Lit dev-warning change-in-update).
        queueMicrotask(() => {
            if (!this._ready) return;
            this._syncOverlays();
            this._syncMarkers();
            if (this._routeCfg) this._refreshRoute();
            if (this.config.isochrone) this._refreshIso();
            if (this._interactive && this._layersFetch) {
                this._applyConfigHiddenLayers();
                this._refresh();
            }
            const lt = this.config.locateTo;
            if (lt && this._map) {
                this._map.easeTo({ center: lt.lngLat, zoom: lt.zoom ?? 15, duration: 600 });
            }
        });
    }

    private _removeMiniMap(): void {
        this._mini?.remove();
        this._mini = null;
    }

    /** Inset-обзор: та же схема, zoom-5, прямоугольник viewport основной карты. */
    private async _initMiniMap(el: HTMLElement): Promise<void> {
        const main = this._map;
        if (!main || this._mini) return;
        const c = main.getCenter();
        const mini = await createBasemap(el, {
            center: [c.lng, c.lat],
            zoom: Math.max(0, main.getZoom() - 5),
            interactive: false,
            scheme: this._scheme,
        });
        if (this._map !== main || !el.isConnected || this._mini) {
            mini.remove();
            return;
        }
        this._mini = mini;
        mini.on('style.load', () => {
            if (mini.getSource('pm-minimap-box')) return;
            mini.addSource('pm-minimap-box', { type: 'geojson', data: _EMPTY_FC } as never);
            mini.addLayer({
                id: 'pm-minimap-box-fill',
                type: 'fill',
                source: 'pm-minimap-box',
                paint: { 'fill-color': '#155dfc', 'fill-opacity': 0.12 },
            } as never);
            mini.addLayer({
                id: 'pm-minimap-box-line',
                type: 'line',
                source: 'pm-minimap-box',
                paint: { 'line-color': '#155dfc', 'line-width': 1.5 },
            } as never);
            this._syncMini();
        });
        this._syncMini();
    }

    private _syncMini = (): void => {
        const main = this._map;
        const mini = this._mini;
        if (!main || !mini) return;
        const c = main.getCenter();
        mini.jumpTo({
            center: [c.lng, c.lat],
            zoom: Math.max(0, main.getZoom() - 5),
            bearing: main.getBearing(),
        });
        const b = main.getBounds();
        const ring: LngLat[] = [
            [b.getWest(), b.getSouth()],
            [b.getEast(), b.getSouth()],
            [b.getEast(), b.getNorth()],
            [b.getWest(), b.getNorth()],
            [b.getWest(), b.getSouth()],
        ];
        const src = mini.getSource('pm-minimap-box') as { setData(d: FeatureCollection): Promise<void> } | undefined;
        void src?.setData({
            type: 'FeatureCollection',
            features: [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [ring] } }],
        });
    };

    /** Непрерывная геолокация: синяя точка + круг точности (locateWatch). */
    private _startLocateWatch(): void {
        if (this._locateWatchId !== null || !navigator.geolocation) return;
        this._locateWatchId = navigator.geolocation.watchPosition(
            (pos) => {
                const lngLat: LngLat = [pos.coords.longitude, pos.coords.latitude];
                const firstFix = !this._userLocation.features.length;
                this._syncUserDot(lngLat, pos.coords.accuracy);
                if (firstFix) {
                    this._map?.easeTo({ center: lngLat, zoom: 16, duration: 700 });
                }
                this.dispatchEvent(
                    new CustomEvent('pm-locate', {
                        detail: { lngLat, accuracy: pos.coords.accuracy },
                        bubbles: true,
                        composed: true,
                    }),
                );
            },
            () => {
                this.dispatchEvent(new CustomEvent('pm-locate', { detail: { error: 'denied' }, bubbles: true, composed: true }));
            },
            { enableHighAccuracy: true, maximumAge: 5000 },
        );
    }

    /** Точка пользователя + круг точности ~accuracy метров (64-сегментная окружность). */
    private _syncUserDot(lngLat: LngLat, accuracy: number): void {
        if (!this._map) return;
        const r = Math.max(accuracy, 10);
        const latR = r / 111_320;
        const lngR = latR / Math.cos((lngLat[1] * Math.PI) / 180);
        const ring: LngLat[] = [];
        for (let i = 0; i <= 64; i++) {
            const a = (i / 64) * Math.PI * 2;
            ring.push([lngLat[0] + Math.cos(a) * lngR, lngLat[1] + Math.sin(a) * latR]);
        }
        this._userLocation = {
            type: 'FeatureCollection',
            features: [
                { type: 'Feature', properties: { kind: 'acc' }, geometry: { type: 'Polygon', coordinates: [ring] } },
                { type: 'Feature', properties: { kind: 'dot' }, geometry: { type: 'Point', coordinates: lngLat } },
            ],
        };
        this._setSourceData('pm-user', this._userLocation);
    }

    private async _initMap(): Promise<void> {
        const el = this._el;
        if (!el || this._map) return;
        const interactive = this._interactive;
        let maplibre: MapLibreModule;
        let map: PlatformMap;
        try {
            maplibre = await loadMapLibre();
            if (!this.isConnected || this._el !== el) return;
            this._maplibre = maplibre;
            this._scheme = this._resolveScheme();
            map = await createBasemap(el, {
                center: this.config.center ?? DEFAULT_CENTER,
                zoom: this.config.zoom ?? DEFAULT_ZOOM,
                interactive,
                scheme: this._scheme,
                rotate: this.config.rotate === true,
                cooperativeGestures: this.config.cooperativeGestures === true,
                hash: this.config.hash === true,
                preserveBuffer: this.config.controls?.export === true,
            });
        } catch (error) {
            if (!this.isConnected || this._el !== el) return;
            // При недоступном WebGL конструктор успевает вставить canvas до ошибки.
            el.replaceChildren();
            this._error = 'init';
            this.emit('pm-error', { stage: 'init', error });
            return;
        }
        if (!this.isConnected || this._el !== el) {
            map.remove();
            return;
        }
        if (this.config.minZoom !== undefined) map.setMinZoom(this.config.minZoom);
        if (this.config.maxZoom !== undefined) map.setMaxZoom(this.config.maxZoom);
        if (this.config.padding !== undefined) {
            const p = this.config.padding;
            map.setPadding({ top: p, right: p, bottom: p, left: p });
        }
        map.touchZoomRotate?.enableRotation();
        this._map = map;
        if (this.config.controls?.scale === true) {
            map.addControl(new maplibre.ScaleControl({ maxWidth: 100, unit: 'metric' }), 'bottom-left');
        }
        // Источники можно добавлять после style.load. Событие load ждёт ещё
        // и тайлы, поэтому медленная сеть или недостающий глиф не должны
        // превращать рабочую карту в экран ошибки.
        if (!map.isStyleLoaded()) {
            const ready = await new Promise<boolean>((resolve) => {
                const finish = (loaded: boolean) => {
                    window.clearTimeout(timeout);
                    map.off('style.load', onStyle);
                    map.off('remove', onRemove);
                    resolve(loaded);
                };
                const onStyle = () => finish(true);
                const onRemove = () => finish(false);
                const timeout = window.setTimeout(() => finish(map.isStyleLoaded() === true), 15_000);
                map.on('style.load', onStyle);
                map.on('remove', onRemove);
            });
            if (this._map !== map) return;
            if (!ready) {
                this._map = null;
                map.remove();
                this._error = 'style';
                this.emit('pm-error', { stage: 'style' });
                return;
            }
        }
        this._installSources(map);
        if (interactive) {
            this._installInteractions(maplibre, map);
        }
        this._syncOverlays();
        this._syncMarkers();
        if (this.config.controls?.compass === true || this.config.rotate === true) {
            this._bearing = map.getBearing();
            map.on('rotate', () => {
                this._bearing = map.getBearing();
            });
        }
        this._watchAutoScheme();
        if (this._schemeSource === 'platform' || this._schemeSource === 'auto') this._applyScheme(this._resolveScheme());
        this._ready = true;
        if (interactive && this._layersFetch) {
            this._applyConfigHiddenLayers();
            this._refresh();
            map.on('moveend', this._onMoveEnd);
        }
        if (this.config.draw) {
            await this._initDraw();
        }
        if (this._routeCfg) {
            this._refreshRoute();
        }
        if (this.config.isochrone) {
            this._refreshIso();
        }
        if (this.config.locateWatch === true && interactive) {
            this._startLocateWatch();
        }
        if (this.config.controls?.miniMap === true && interactive) {
            map.on('move', this._syncMini);
        }
        if (this.config.moveEvent === true) {
            map.on('moveend', () => {
                const c = map.getCenter();
                const b = map.getBounds();
                this.dispatchEvent(
                    new CustomEvent('pm-move', {
                        detail: {
                            center: [c.lng, c.lat] as LngLat,
                            zoom: map.getZoom(),
                            bearing: map.getBearing(),
                            bounds: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()],
                        },
                        bubbles: true,
                        composed: true,
                    }),
                );
            });
        }
        if (this.config.statusBar === true) {
            map.on('mousemove', (e: { lngLat: { lng: number; lat: number } }) => {
                // The pointer moves independently of the layer list, tools and search.
                const coords = `${e.lngLat.lat.toFixed(5)}, ${e.lngLat.lng.toFixed(5)}`;
                if (coords === this._cursorText) return;
                this._cursorText = coords;
                const label = this.renderRoot.querySelector('.pm-status-coords');
                if (label) label.textContent = coords;
            });
            map.on('zoom', () => {
                const label = this.renderRoot.querySelector('.pm-status-zoom');
                if (!label) return;
                const zoom = this._zoomLabel();
                if (label.textContent !== zoom) label.textContent = zoom;
            });
        }
        document.addEventListener('fullscreenchange', this._onFullscreenChange);
        // locateTo из стартового конфига — иначе перелёт, заказанный до _ready,
        // терялся бы: updated() применяет его только при смене config на живой карте.
        const lt = this.config.locateTo;
        if (lt) {
            map.easeTo({ center: lt.lngLat, zoom: lt.zoom ?? 15, duration: 600 });
        }
        // Контейнер мог получить финальный layout после создания карты
        // (портал модалки, enter-motion): MapLibre trackResize ловит смену
        // размеров, но не сам факт «контейнер был 0px на init» — добиваем
        // явным resize на следующий кадр.
        requestAnimationFrame(() => map.resize());
        this.dispatchEvent(new CustomEvent('pm-ready', { detail: { map }, bubbles: true, composed: true }));
    }

    private _installSources(map: PlatformMap): void {
        const cluster = this.config.markersCluster === true;
        // Подсветка контуров зданий под ховером/кликом адресной фичи (Яндекс-стиль).
        // Слои ставятся под базовые подписи (symbol), чтобы текст читался поверх заливки.
        // pm-building-hl — плоская подсветка на hover; pm-building-hl-3d — экструзия
        // с анимацией роста на закреплённом кликом здании.
        const firstSymbol = ((map.getStyle() as { layers?: { id?: string; type?: string }[] }).layers ?? [])
            .find((l) => l.type === 'symbol' && typeof l.id === 'string' && l.id.length > 0)?.id;
        map.addSource('pm-building-hl', { type: 'geojson', data: _EMPTY_FC } as never);
        map.addLayer(
            {
                id: 'pm-building-hl-fill',
                type: 'fill',
                source: 'pm-building-hl',
                paint: { 'fill-color': '#2563eb', 'fill-opacity': 0.14 },
            } as never,
            firstSymbol,
        );
        map.addLayer(
            {
                id: 'pm-building-hl-line',
                type: 'line',
                source: 'pm-building-hl',
                paint: { 'line-color': '#2563eb', 'line-width': 2, 'line-opacity': 0.85 },
            } as never,
            firstSymbol,
        );
        map.addSource('pm-building-hl-3d', { type: 'geojson', data: _EMPTY_FC } as never);
        map.addLayer(
            {
                id: 'pm-building-hl-3d',
                type: 'fill-extrusion',
                source: 'pm-building-hl-3d',
                paint: {
                    'fill-extrusion-color': '#2563eb',
                    'fill-extrusion-height': ['coalesce', ['get', 'h'], 0],
                    'fill-extrusion-base': 0,
                    'fill-extrusion-opacity': 0.42,
                    'fill-extrusion-vertical-gradient': true,
                },
            } as never,
            firstSymbol,
        );
        map.addSource('pm-markers', {
            type: 'geojson',
            data: _EMPTY_FC,
            ...(cluster ? { cluster: true, clusterMaxZoom: 15, clusterRadius: 48 } : {}),
        } as never);
        if (cluster) {
            map.addLayer({
                id: 'pm-cluster-circle',
                type: 'circle',
                source: 'pm-markers',
                filter: ['has', 'point_count'],
                paint: {
                    'circle-color': '#2563eb',
                    'circle-radius': ['step', ['get', 'point_count'], 16, 10, 20, 50, 26],
                    'circle-stroke-width': 3,
                    'circle-stroke-color': '#ffffff',
                },
            } as never);
            map.addLayer({
                id: 'pm-cluster-count',
                type: 'symbol',
                source: 'pm-markers',
                filter: ['has', 'point_count'],
                layout: {
                    'text-field': ['get', 'point_count_abbreviated'],
                    'text-size': 12,
                    'text-font': ['Noto Sans Regular'],
                },
                paint: { 'text-color': '#ffffff' },
            } as never);
        }
        map.addLayer({
            id: 'pm-markers-circle',
            type: 'circle',
            source: 'pm-markers',
            ...(cluster ? { filter: ['!', ['has', 'point_count']] } : {}),
            paint: {
                'circle-radius': ['coalesce', ['get', 'size'], 9],
                'circle-color': ['coalesce', ['get', 'color'], MARKER_COLOR],
                'circle-stroke-width': 3,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
        map.addSource('pm-user', { type: 'geojson', data: this._userLocation });
        map.addLayer({
            id: 'pm-user-acc',
            type: 'fill',
            source: 'pm-user',
            filter: ['==', ['get', 'kind'], 'acc'],
            paint: { 'fill-color': '#155dfc', 'fill-opacity': 0.12 },
        } as never);
        map.addLayer({
            id: 'pm-user-dot',
            type: 'circle',
            source: 'pm-user',
            filter: ['==', ['get', 'kind'], 'dot'],
            paint: {
                'circle-radius': 7,
                'circle-color': '#155dfc',
                'circle-stroke-width': 3,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
        map.addSource('pm-search-pin', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-search-pin-circle',
            type: 'circle',
            source: 'pm-search-pin',
            paint: {
                'circle-radius': 10,
                'circle-color': '#155dfc',
                'circle-stroke-width': 4,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
        map.addSource('pm-route', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-route-halo',
            type: 'line',
            source: 'pm-route',
            paint: {
                'line-color': this._routeCfg?.color ?? '#155dfc',
                'line-width': 15,
                'line-opacity': 0.16,
                'line-blur': 4,
            },
            layout: { 'line-cap': 'round', 'line-join': 'round' },
        } as never);
        map.addLayer({
            id: 'pm-route-casing',
            type: 'line',
            source: 'pm-route',
            paint: {
                'line-color': '#ffffff',
                'line-width': 9.5,
                'line-opacity': 0.9,
            },
            layout: { 'line-cap': 'round', 'line-join': 'round' },
        } as never);
        map.addLayer({
            id: 'pm-route-line',
            type: 'line',
            source: 'pm-route',
            paint: {
                'line-color': this._routeCfg?.color ?? '#155dfc',
                'line-width': 5.5,
            },
            layout: { 'line-cap': 'round', 'line-join': 'round' },
        } as never);
        map.addSource('pm-route-pts', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-route-pt-circle',
            type: 'circle',
            source: 'pm-route-pts',
            paint: {
                'circle-radius': ['case', ['==', ['get', 'end'], true], 10, 7],
                'circle-color': ['case', ['==', ['get', 'idx'], 0], '#16a34a', '#155dfc'],
                'circle-stroke-width': 3,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
        map.addLayer({
            id: 'pm-route-pt-label',
            type: 'symbol',
            source: 'pm-route-pts',
            layout: {
                'text-field': ['get', 'label'],
                'text-size': 11,
                'text-font': ['Noto Sans Regular'],
            },
            paint: { 'text-color': '#ffffff' },
        } as never);
        map.addSource('pm-iso', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-iso-fill',
            type: 'fill',
            source: 'pm-iso',
            paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.16 },
        } as never);
        map.addLayer({
            id: 'pm-iso-line',
            type: 'line',
            source: 'pm-iso',
            paint: { 'line-color': ['get', 'color'], 'line-width': 2 },
        } as never);
        map.addSource('pm-iso-pts', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-iso-label',
            type: 'symbol',
            source: 'pm-iso-pts',
            filter: ['has', 'minutes'],
            layout: {
                'text-field': ['get', 'label'],
                'text-size': 12,
                'text-font': ['Noto Sans Regular'],
            },
            paint: {
                'text-color': ['get', 'color'],
                'text-halo-color': '#ffffff',
                'text-halo-width': 2.5,
            },
        } as never);
        map.addLayer({
            id: 'pm-iso-center',
            type: 'circle',
            source: 'pm-iso-pts',
            filter: ['!', ['has', 'minutes']],
            paint: {
                'circle-radius': 7,
                'circle-color': '#0f172a',
                'circle-stroke-width': 3,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
        map.addSource('pm-ruler', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-ruler-fill',
            type: 'fill',
            source: 'pm-ruler',
            filter: ['==', ['geometry-type'], 'Polygon'],
            paint: { 'fill-color': '#7c3aed', 'fill-opacity': 0.14 },
        } as never);
        map.addLayer({
            id: 'pm-ruler-line',
            type: 'line',
            source: 'pm-ruler',
            filter: ['==', ['geometry-type'], 'LineString'],
            paint: { 'line-color': '#7c3aed', 'line-width': 3, 'line-dasharray': [2, 1.4] },
        } as never);
        map.addLayer({
            id: 'pm-ruler-vertex',
            type: 'circle',
            source: 'pm-ruler',
            filter: ['==', ['geometry-type'], 'Point'],
            paint: {
                'circle-radius': 6,
                'circle-color': '#ffffff',
                'circle-stroke-width': 3,
                'circle-stroke-color': '#7c3aed',
            },
        } as never);
        map.addLayer({
            id: 'pm-ruler-label',
            type: 'symbol',
            source: 'pm-ruler',
            filter: ['==', ['geometry-type'], 'Point'],
            layout: {
                'text-field': ['coalesce', ['get', 'total'], ['get', 'label']],
                'text-size': 12,
                'text-offset': [0, -1.4],
                'text-anchor': 'bottom',
                'text-font': ['Noto Sans Regular'],
            },
            paint: {
                'text-color': '#4c1d95',
                'text-halo-color': '#ffffff',
                'text-halo-width': 2,
            },
        } as never);
        // Hover строки панели адресов — адресная точка «вырастает»
        // поверх обычных точек слоя (Яндекс-стиль), камера не дёргается.
        map.addSource('pm-addr-hl', { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: 'pm-addr-hl-glow',
            type: 'circle',
            source: 'pm-addr-hl',
            paint: {
                'circle-radius': 16,
                'circle-color': '#f2542d',
                'circle-opacity': 0.22,
            },
        } as never);
        map.addLayer({
            id: 'pm-addr-hl-dot',
            type: 'circle',
            source: 'pm-addr-hl',
            paint: {
                'circle-radius': 9,
                'circle-color': '#f2542d',
                'circle-stroke-width': 3,
                'circle-stroke-color': '#ffffff',
            },
        } as never);
    }

    /** Три style-layer на логический канонический слой: заливка, линии, точки. */
    private _ensureLayer(name: string): void {
        const map = this._map;
        if (!map || this._mapLayers.has(name)) return;
        this._mapLayers.add(name);
        const src = `pm-src-${name}`;
        const color = this._layerColor(name);
        const minzoom = this._layerMinZoom(name);
        map.addSource(src, { type: 'geojson', data: _EMPTY_FC });
        map.addLayer({
            id: `pm-lyr-${name}-fill`,
            type: 'fill',
            source: src,
            minzoom,
            filter: ['in', ['geometry-type'], ['literal', ['Polygon', 'MultiPolygon']]],
            paint: { 'fill-color': color, 'fill-opacity': 0.12 },
        } as never);
        map.addLayer({
            id: `pm-lyr-${name}-line`,
            type: 'line',
            source: src,
            minzoom,
            filter: [
                'in',
                ['geometry-type'],
                ['literal', ['LineString', 'MultiLineString', 'Polygon', 'MultiPolygon']],
            ],
            paint: { 'line-color': color, 'line-width': 2.5 },
        } as never);
        map.addLayer({
            id: `pm-lyr-${name}-point`,
            type: 'circle',
            source: src,
            minzoom,
            filter: ['in', ['geometry-type'], ['literal', ['Point', 'MultiPoint']]],
            paint: {
                'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 4, 15.5, 5, 18, 5.5],
                'circle-color': color,
                'circle-opacity': 0.9,
                'circle-stroke-color': '#ffffff',
                'circle-stroke-width': 1.8,
            },
        } as never);
        // Адреса — Яндекс-стиль: номер дома текстом на здании с z≥14.
        // Точка остаётся под подписью мелкой — кликабельна и даёт hover-таргет.
        if (name === 'addresses') {
            const dark = this._scheme === 'dark';
            map.addLayer({
                id: `pm-lyr-${name}-label`,
                type: 'symbol',
                source: src,
                minzoom: Math.max(minzoom, 14),
                filter: [
                    'all',
                    ['in', ['geometry-type'], ['literal', ['Point', 'MultiPoint']]],
                    ['has', 'housenumber'],
                    ['!=', ['get', 'housenumber'], ''],
                ],
                layout: {
                    'text-field': ['get', 'housenumber'],
                    'text-size': ['interpolate', ['linear'], ['zoom'], 14, 10.5, 16.5, 12.5, 18, 14],
                    'text-font': ['Noto Sans Regular'],
                    'text-allow-overlap': false,
                    'text-padding': 6,
                    'text-offset': [0, 0.55],
                    'text-anchor': 'top',
                },
                paint: {
                    'text-color': dark ? '#d6d3d1' : '#57534e',
                    'text-halo-color': dark ? 'rgba(15, 23, 42, 0.95)' : 'rgba(255, 255, 255, 0.95)',
                    'text-halo-width': 1.6,
                },
            } as never);
        }
    }

    private _featureLayerIds(): string[] {
        const map = this._map;
        if (!map) return [];
        const ids: string[] = [];
        for (const name of this._mapLayers) {
            for (const kind of ['fill', 'line', 'point', 'label']) {
                const id = `pm-lyr-${name}-${kind}`;
                if (map.getLayer(id)) ids.push(id);
            }
        }
        return ids;
    }

    private _applyVisibility(): void {
        const map = this._map;
        if (!map) return;
        const hidden = this._mapCtl?.value.hidden ?? {};
        for (const name of this._mapLayers) {
            const visibility = hidden[name] === true ? 'none' : 'visible';
            for (const kind of ['fill', 'line', 'point', 'label']) {
                const id = `pm-lyr-${name}-${kind}`;
                if (map.getLayer(id)) {
                    map.setLayoutProperty(id, 'visibility', visibility);
                }
            }
        }
    }

    private _installInteractions(maplibre: MapLibreModule, map: PlatformMap): void {
        const { Popup } = maplibre;
        map.on('click', (e: { lngLat: { lng: number; lat: number }; point: { x: number; y: number } }) => {
            if (this._mode === 'ruler' || this._mode === 'area') {
                this._rulerAddPoint([e.lngLat.lng, e.lngLat.lat]);
                return;
            }
            if (this._mode === 'route') {
                this._routeAddPoint([e.lngLat.lng, e.lngLat.lat]);
                return;
            }
            if (this.config.markersCluster === true && this._clickCluster(map, e.point)) {
                return;
            }
            const feats = this._featuresAt(map, e.point);
            if (feats.some((f) => f.layer === 'addresses')) {
                this._pinnedBuilding = this._buildingAt(map, e.point);
                this._setBuildingHighlight(map, null);
                this._setBuildingPinned(map, this._pinnedBuilding);
            } else {
                this._pinnedBuilding = null;
                this._setBuildingPinned(map, null);
            }
            const detail = {
                lngLat: [e.lngLat.lng, e.lngLat.lat] as LngLat,
                features: feats.map((f) => ({ layer: f.layer, properties: f.properties })),
            };
            this.dispatchEvent(new CustomEvent('pm-click', { detail, bubbles: true, composed: true }));
            const markerHit = this._markerAt(map, e.point);
            if (markerHit) {
                this.dispatchEvent(
                    new CustomEvent('pm-marker-click', {
                        detail: { key: markerHit.key, lngLat: markerHit.lngLat },
                        bubbles: true,
                        composed: true,
                    }),
                );
                // Балун Яндекс-стиля: клик по маркеру с title — карточка на точке.
                if (markerHit.title !== '') {
                    this._balloonPopup?.remove();
                    this._balloonPopup = new Popup({ closeButton: true, closeOnClick: true, className: 'pm-balloon' })
                        .setLngLat(markerHit.lngLat)
                        .setText(markerHit.title)
                        .addTo(map) as unknown as { remove(): void };
                }
            }
            if (this._clickCardEnabled && feats.length > 0) {
                this._showCard(maplibre, map, [e.lngLat.lng, e.lngLat.lat], feats);
            }
        });
        if (this._hoverEnabled) {
            map.on('mousemove', (e: { lngLat: { lng: number; lat: number }; point: { x: number; y: number } }) => {
                if (this._mode === 'ruler' || this._mode === 'area' || this._mode === 'route') {
                    map.getCanvas().style.cursor = 'crosshair';
                    this._hideHint();
                    return;
                }
                const feats = this._featuresAt(map, e.point);
                const markerHit = this._markerAt(map, e.point);
                if (feats.some((f) => f.layer === 'addresses')) {
                    this._setBuildingHighlight(map, this._buildingAt(map, e.point));
                } else {
                    this._setBuildingHighlight(map, null);
                }
                map.getCanvas().style.cursor = feats.length > 0 || markerHit ? 'pointer' : '';
                let hintText =
                    feats.length > 0
                        ? featureTitle({ layer: feats[0]!.layer, properties: feats[0]!.properties })
                        : '';
                if (feats.length > 0 && hintText === feats[0]!.layer) {
                    const translated = this.t(`layers.${hintText}`);
                    if (translated !== `layers.${hintText}`) hintText = translated;
                }
                hintText = hintText !== '' ? hintText : (markerHit?.title ?? '');
                if (hintText !== '') {
                    if (!this._hintPopup) {
                        this._hintPopup = new Popup({ closeButton: false, closeOnClick: false, className: 'pm-hint' });
                    }
                    const popup = this._hintPopup as { setLngLat(l: unknown): { setText(t: string): { addTo(m: PlatformMap): void } } };
                    popup.setLngLat(e.lngLat).setText(hintText).addTo(map);
                    return;
                }
                this._hideHint();
            });
            map.getCanvas().addEventListener('mouseleave', () => {
                this._hideHint();
                this._setBuildingHighlight(map, null);
            });
        }
    }

    private _hideHint(): void {
        this._hintPopup?.remove();
        this._hintPopup = null;
    }

    /** Клик по кластеру маркеров — expand zoom; true, если кластер был. */
    private _clickCluster(map: PlatformMap, point: { x: number; y: number }): boolean {
        if (!map.getLayer('pm-cluster-circle')) return false;
        type QF = (p: [number, number], o?: { layers?: string[] }) => { properties?: Record<string, unknown> | null; geometry?: { coordinates?: unknown } }[];
        const query = (map as unknown as { queryRenderedFeatures: QF }).queryRenderedFeatures.bind(map);
        const hits = query([point.x, point.y], { layers: ['pm-cluster-circle'] });
        const hit = hits[0];
        if (!hit) return false;
        const coords = hit.geometry?.coordinates as LngLat | undefined;
        const src = map.getSource('pm-markers') as unknown as {
            getClusterExpansionZoom?(id: number): Promise<number>;
            getClusterLeaves?(id: number, limit: number, offset: number): Promise<GeoJSON.Feature[]>;
        };
        const clusterId = Number(hit.properties?.['cluster_id'] ?? -1);
        if (src?.getClusterExpansionZoom && clusterId >= 0 && coords) {
            void src
                .getClusterExpansionZoom(clusterId)
                .then((zoom) => {
                    const capped = Math.min(zoom + 0.2, map.getMaxZoom());
                    if (capped - map.getZoom() < 0.5 && src.getClusterLeaves) {
                        this._clusterListPopup(map, src, clusterId, coords);
                        return;
                    }
                    map.easeTo({ center: coords, zoom: capped, duration: 450 });
                })
                .catch(() => {
                    map.easeTo({ center: coords, zoom: map.getZoom() + 2, duration: 450 });
                });
        }
        return true;
    }

    /** Кластер на макс-зуме: popup со списком маркеров вместо бессмысленного zoom. */
    private _clusterListPopup(
        map: PlatformMap,
        src: { getClusterLeaves?(id: number, limit: number, offset: number): Promise<GeoJSON.Feature[]> },
        clusterId: number,
        coords: LngLat,
    ): void {
        const maplibre = this._maplibre;
        if (!maplibre || !src.getClusterLeaves) return;
        void src
            .getClusterLeaves(clusterId, 20, 0)
            .then((leaves) => {
                const items = leaves
                    .map((f) => {
                        const p = (f.properties ?? {}) as Record<string, unknown>;
                        const key = String(p['key'] ?? '');
                        const label = String(p['title'] ?? key ?? '•');
                        return `<button type="button" class="pm-cluster-item" data-marker-key="${key}">${label.replace(/</g, '&lt;')}</button>`;
                    })
                    .join('');
                const popup = new maplibre.Popup({ closeButton: true, className: 'pm-cluster-popup', maxWidth: '260px' })
                    .setLngLat(coords)
                    .setHTML(`<div class="pm-cluster-list">${items}</div>`)
                    .addTo(map);
                popup
                    .getElement()
                    ?.querySelectorAll<HTMLButtonElement>('.pm-cluster-item')
                    .forEach((btn: HTMLButtonElement) => {
                        btn.addEventListener('click', () => {
                            const key = btn.dataset['markerKey'] ?? '';
                            const marker = (this.config.markers ?? []).find((m) => m.key === key);
                            if (marker) {
                                popup.remove();
                                map.easeTo({ center: marker.lngLat, duration: 300 });
                                this.dispatchEvent(
                                    new CustomEvent('pm-marker-click', {
                                        detail: { key: marker.key, lngLat: marker.lngLat, title: marker.title },
                                        bubbles: true,
                                        composed: true,
                                    }),
                                );
                            }
                        });
                    });
            })
            .catch(() => {
                map.easeTo({ center: coords, zoom: map.getZoom() + 1, duration: 350 });
            });
    }

    private _featuresAt(map: PlatformMap, point: { x: number; y: number }): { layer: string; properties: Record<string, unknown> }[] {
        const layerIds = this._featureLayerIds();
        if (layerIds.length === 0) return [];
        type QueryFn = (p: [number, number], o?: { layers?: string[] }) => { properties?: Record<string, unknown> | null }[];
        const query = (map as unknown as { queryRenderedFeatures: QueryFn }).queryRenderedFeatures.bind(map);
        const hits = query([point.x, point.y], { layers: layerIds });
        return hits
            .slice(0, 8)
            .map((h) => ({
                layer: String(h.properties?.['layer'] ?? ''),
                properties: { ...(h.properties ?? {}) },
            }))
            .filter((h) => h.layer !== '');
    }

    /** Контур здания базовой карты под точкой — для подсветки адресных фич. */
    private _buildingAt(map: PlatformMap, point: { x: number; y: number }): GeoJSON.Feature | null {
        if (!map.getLayer('buildings')) return null;
        type QF = (p: [number, number], o?: { layers?: string[] }) => {
            geometry?: GeoJSON.Geometry | null;
            properties?: Record<string, unknown> | null;
        }[];
        const query = (map as unknown as { queryRenderedFeatures: QF }).queryRenderedFeatures.bind(map);
        const hits = query([point.x, point.y], { layers: ['buildings'] });
        const hit = hits.find(
            (h) => h.geometry && (h.geometry.type === 'Polygon' || h.geometry.type === 'MultiPolygon'),
        );
        if (!hit?.geometry) return null;
        return { type: 'Feature', geometry: hit.geometry, properties: { ...(hit.properties ?? {}) } };
    }

    private _setBuildingHighlight(map: PlatformMap, feature: GeoJSON.Feature | null): void {
        const prev = this._hoverBuilding;
        if (
            feature === prev
            || (feature !== null
                && prev !== null
                && JSON.stringify(feature.geometry) === JSON.stringify(prev.geometry))
        ) {
            return;
        }
        this._hoverBuilding = feature;
        const src = map.getSource('pm-building-hl') as { setData(d: GeoJSON.FeatureCollection): void } | undefined;
        if (!src) return;
        src.setData(
            feature
                ? { type: 'FeatureCollection', features: [feature] }
                : ({ type: 'FeatureCollection', features: [] } as GeoJSON.FeatureCollection),
        );
    }

    /** Закреплённое кликом здание «вырастает» в 3D — экструзия с анимацией высоты. */
    private _setBuildingPinned(map: PlatformMap, feature: GeoJSON.Feature | null): void {
        cancelAnimationFrame(this._buildingGrowRaf);
        const src = map.getSource('pm-building-hl-3d') as { setData(d: GeoJSON.FeatureCollection): void } | undefined;
        if (!src) return;
        if (!feature) {
            src.setData({ type: 'FeatureCollection', features: [] });
            return;
        }
        const heightAttr = Number(feature.properties?.['height']);
        const target = Number.isFinite(heightAttr) && heightAttr > 3 ? Math.min(heightAttr, 200) : 16;
        const t0 = performance.now();
        const duration = 340;
        const tick = (now: number): void => {
            const k = Math.min(1, (now - t0) / duration);
            const eased = 1 - Math.pow(1 - k, 3);
            src.setData({
                type: 'FeatureCollection',
                features: [{ ...feature, properties: { ...feature.properties, h: target * eased } }],
            });
            if (k < 1) this._buildingGrowRaf = requestAnimationFrame(tick);
        };
        this._buildingGrowRaf = requestAnimationFrame(tick);
    }

    private _markerAt(map: PlatformMap, point: { x: number; y: number }): { key: string; lngLat: LngLat; title: string } | null {
        if (!map.getLayer('pm-markers-circle')) return null;
        type QF = (p: [number, number], o?: { layers?: string[] }) => { properties?: Record<string, unknown> | null; geometry?: { coordinates?: unknown } }[];
        const query = (map as unknown as { queryRenderedFeatures: QF }).queryRenderedFeatures.bind(map);
        const hits = query([point.x, point.y], { layers: ['pm-markers-circle'] });
        const hit = hits[0];
        if (!hit) return null;
        const coords = hit.geometry?.coordinates as LngLat | undefined;
        return {
            key: String(hit.properties?.['key'] ?? ''),
            lngLat: coords ?? [0, 0],
            title: String(hit.properties?.['title'] ?? ''),
        };
    }

    private _showCard(
        maplibre: MapLibreModule,
        map: PlatformMap,
        lngLat: LngLat,
        feats: { layer: string; properties: Record<string, unknown> }[],
    ): void {
        const prevPopup = this._cardPopup;
        this._cardPopup = null;
        prevPopup?.remove();
        const t = (k: string, vars?: Record<string, string | number> | null, ns?: string) => this.t(k, vars, ns);
        const colorFor = (name: string): string | null => {
            const info = (this._layersOp?.lastResult?.layers ?? []).find((l) => l.name === name);
            return info ? info.color : null;
        };
        const coords = `${lngLat[1].toFixed(5)}, ${lngLat[0].toFixed(5)}`;
        const cards = feats
            .slice(0, 3)
            .map((f) => {
                const props = { ...f.properties, __coords: coords };
                return renderFeatureCard({ layer: f.layer, properties: props }, t, colorFor(f.layer), {
                    routeTo: this._routeCfg !== null,
                    admin: this.config.featureCards?.admin === true,
                });
            })
            .filter((c) => c !== '')
            .join('');
        if (cards === '') return;
        const popup = new maplibre.Popup({ closeButton: true, className: 'pm-card-popup', maxWidth: '340px' })
            .setLngLat(lngLat)
            .setHTML(cards)
            .addTo(map) as unknown as {
                remove(): void;
                on?(event: string, cb: () => void): void;
                getElement?(): HTMLElement | null;
            };
        this._cardPopup = popup;
        // Закрытие карточки снимает 3D-подсветку здания; replace remove() старого
        // попапа тоже файрит close — игнорируем его (this._cardPopup уже null/новый).
        popup.on?.('close', () => {
            if (this._cardPopup !== popup) return;
            this._cardPopup = null;
            this._pinnedBuilding = null;
            this._setBuildingPinned(map, null);
        });
        // Кнопки действий карточки: «Маршрут» — точка клика в пункт назначения;
        // админ-действия — наружу `pm-feature-admin` (владелец решает op/модалку).
        popup.getElement?.()?.addEventListener('click', (ev: Event) => {
            const btn = (ev.target as HTMLElement).closest<HTMLElement>('[data-pm-action]');
            if (!btn) return;
            ev.preventDefault();
            const action = btn.dataset['pmAction'];
            if (action === 'route-here') {
                this._menuRouteTo(lngLat);
                return;
            }
            if (action === 'feature-suppress' || action === 'edge-close') {
                // Карточки стаканы ≤3: индекс .pm-card в попапе = индекс фичи.
                const popupEl = popup.getElement?.();
                const cardEl = btn.closest('.pm-card');
                const cards = popupEl ? [...popupEl.querySelectorAll('.pm-card')] : [];
                const idx = cardEl ? cards.indexOf(cardEl) : -1;
                const feat = idx >= 0 && idx < feats.length ? feats[idx] : undefined;
                this.dispatchEvent(
                    new CustomEvent('pm-feature-admin', {
                        detail: {
                            action,
                            entity: btn.dataset['entity'] ?? '',
                            osmId: Number(btn.dataset['osmId'] ?? 0),
                            layer: feat?.layer ?? '',
                            properties: feat?.properties ?? {},
                        },
                        bubbles: true,
                        composed: true,
                    }),
                );
            }
        });
    }

    private _applyConfigHiddenLayers(): void {
        if (this._configLayersApplied || !this._mapCtl) return;
        this._configLayersApplied = true;
        for (const name of this.config.layers?.hidden ?? []) {
            if (!this._mapCtl.value.hidden[name]) {
                this._mapCtl.toggle({ name });
            }
        }
        this._applyVisibility();
    }

    private _onMoveEnd = (): void => {
        if (this._refreshTimer !== null) window.clearTimeout(this._refreshTimer);
        this._refreshTimer = window.setTimeout(() => this._refresh(), REFRESH_DEBOUNCE_MS);
    };

    private _refresh(): void {
        const map = this._map;
        const op = this._featuresOp;
        if (!map || !op || this._pendingStyle) return;
        const layers = this._mapLayers;
        const b = map.getBounds();
        void op
            .run({
                south: b.getSouth(),
                west: b.getWest(),
                north: b.getNorth(),
                east: b.getEast(),
                zoom: Math.round(map.getZoom()),
                layers: [],
            })
            .then((res) => {
                if (this._featuresOp !== op || !res || this._pendingStyle || this._mapLayers !== layers) return;
                const perLayer = new Map<string, Feature[]>();
                for (const f of res.features ?? []) {
                    const feature: Feature = {
                        type: 'Feature',
                        geometry: f.geometry as unknown as Geometry,
                        properties: { layer: f.layer, ...f.properties },
                    };
                    const bucket = perLayer.get(f.layer);
                    if (bucket) bucket.push(feature);
                    else perLayer.set(f.layer, [feature]);
                }
                for (const name of this._mapLayers) {
                    if (!perLayer.has(name)) {
                        this._setSourceData(`pm-src-${name}`, _EMPTY_FC);
                    }
                }
                for (const [name, features] of perLayer) {
                    this._ensureLayer(name);
                    this._setSourceData(`pm-src-${name}`, { type: 'FeatureCollection', features });
                }
                this._applyVisibility();
            });
    }

    private _setSourceData(id: string, data: FeatureCollection): void {
        const source = this._map?.getSource(id) as { setData(d: FeatureCollection): Promise<void> } | undefined;
        void source?.setData(data);
    }

    private _syncOverlays(): void {
        const map = this._map;
        if (!map || this._pendingStyle) return;
        const overlays = this.config.overlays ?? [];
        const wanted = new Set(overlays.map((o) => `pm-ov-${o.name}`));
        for (const id of this._overlayIds(map)) {
            if (!wanted.has(id)) {
                const layerId = `${id}-layer`;
                const fillId = `${id}-fill`;
                if (map.getLayer(layerId)) map.removeLayer(layerId);
                if (map.getLayer(fillId)) map.removeLayer(fillId);
                if (map.getSource(id)) map.removeSource(id);
            }
        }
        for (const ov of overlays) {
            const sid = `pm-ov-${ov.name}`;
            const color = ov.color ?? OVERLAY_COLOR;
            const data = ov.data;
            const src = map.getSource(sid) as { setData(d: Feature | FeatureCollection): Promise<void> } | undefined;
            if (src) {
                void src.setData(data);
            } else {
                map.addSource(sid, { type: 'geojson', data });
                map.addLayer({
                    id: `${sid}-fill`,
                    type: 'fill',
                    source: sid,
                    filter: ['==', ['geometry-type'], 'Polygon'],
                    paint: { 'fill-color': color, 'fill-opacity': ov.opacity ?? 0.15 },
                } as never);
                map.addLayer({
                    id: `${sid}-layer`,
                    type: 'line',
                    source: sid,
                    paint: { 'line-color': color, 'line-width': ov.width ?? 3 },
                } as never);
            }
            if (ov.fit) {
                this._fitOverlay(data, ov.fitPadding ?? 48);
            }
        }
    }

    private _overlayIds(map: PlatformMap): string[] {
        const style = (map as unknown as { getStyle(): { sources?: Record<string, unknown> } }).getStyle();
        return Object.keys(style?.sources ?? {}).filter((k) => k.startsWith('pm-ov-'));
    }

    private _fitOverlay(data: Feature | FeatureCollection, padding: number): void {
        const map = this._map;
        if (!map) return;
        const coords: LngLat[] = [];
        const collect = (g: Geometry | null | undefined): void => {
            if (!g) return;
            if (g.type === 'Polygon') {
                for (const ring of g.coordinates) for (const c of ring) coords.push(c as LngLat);
            } else if (g.type === 'MultiPolygon') {
                for (const poly of g.coordinates) for (const ring of poly) for (const c of ring) coords.push(c as LngLat);
            } else if (g.type === 'LineString') {
                for (const c of g.coordinates) coords.push(c as LngLat);
            } else if (g.type === 'Point') {
                coords.push(g.coordinates as LngLat);
            }
        };
        if (data.type === 'FeatureCollection') {
            for (const f of data.features) collect(f.geometry);
        } else {
            collect(data.geometry);
        }
        if (coords.length === 0) return;
        let w = coords[0]![0];
        let e = w;
        let s = coords[0]![1];
        let n = s;
        for (const [lng, lat] of coords) {
            w = Math.min(w, lng);
            e = Math.max(e, lng);
            s = Math.min(s, lat);
            n = Math.max(n, lat);
        }
        map.fitBounds(
            [
                [w, s],
                [e, n],
            ],
            { padding, duration: 500 },
        );
    }

    private _syncMarkers(): void {
        const map = this._map;
        const maplibre = this._maplibre;
        if (!map) return;
        const src = map.getSource('pm-markers') as { setData(d: FeatureCollection): Promise<void> } | undefined;
        const markers = this.config.markers ?? [];
        // Draggable-маркеры — DOM-элементы с родным drag-жестом MapLibre;
        // остальные рендерятся через geojson-слой (кластеризация работает на нём).
        for (const dm of this._domMarkers) dm.remove();
        this._domMarkers = [];
        const draggable = markers.filter((m) => m.draggable === true);
        if (maplibre) {
            for (const m of draggable) {
                const inst = new maplibre.Marker({ color: m.color ?? MARKER_COLOR, draggable: true })
                    .setLngLat(m.lngLat)
                    .addTo(map) as unknown as {
                    remove(): void;
                    on(evt: string, cb: () => void): void;
                    getLngLat(): { lng: number; lat: number };
                };
                inst.on('dragend', () => {
                    const ll = inst.getLngLat();
                    this.dispatchEvent(
                        new CustomEvent('pm-marker-drag', {
                            detail: { key: m.key ?? '', lngLat: [ll.lng, ll.lat] as LngLat },
                            bubbles: true,
                            composed: true,
                        }),
                    );
                });
                this._domMarkers.push(inst);
            }
        }
        const features = markers
            .filter((m) => m.draggable !== true)
            .map((m) => ({
                type: 'Feature' as const,
                geometry: { type: 'Point' as const, coordinates: m.lngLat },
                properties: { key: m.key ?? '', color: m.color ?? MARKER_COLOR, size: m.size ?? 9, title: m.title ?? '' },
            }));
        void src?.setData({ type: 'FeatureCollection', features });
    }

    private async _initDraw(): Promise<void> {
        const map = this._map;
        const drawCfg = this.config.draw;
        if (!map || !drawCfg) return;
        this._zoneDraw = await createZoneDraw(map);
        const { draw, validate } = this._zoneDraw;
        const emit = (): void => {
            // Adapter teardown is not a user deletion.
            if (!draw.enabled) return;
            const snap = draw.getSnapshot() as DrawFeature[];
            const poly = snap.find((f) => f.geometry.type === 'Polygon' || f.geometry.type === 'MultiPolygon');
            const zone = (poly?.geometry as Polygon | MultiPolygon | undefined) ?? null;
            const valid = poly ? validate(poly as Feature) : true;
            const stats = zone ? { ..._zoneStats(zone), valid } : null;
            this._zoneStats = stats;
            this.dispatchEvent(
                new CustomEvent('pm-draw-change', {
                    detail: {
                        zone,
                        valid,
                        areaM2: stats?.areaM2 ?? 0,
                        perimeterM: stats?.perimeterM ?? 0,
                    },
                    bubbles: true,
                    composed: true,
                }),
            );
        };
        draw.on('finish', () => {
            draw.setMode('select');
            emit();
        });
        draw.on('change', emit);
        const zone = drawCfg.zone ?? null;
        if (zone) {
            draw.addFeatures([
                {
                    type: 'Feature',
                    geometry: zone,
                    properties: { mode: 'polygon' },
                } as never,
            ]);
            emit();
        }
        draw.setMode('select');
    }

    private _onLocate = (): void => {
        const map = this._map;
        const maplibre = this._maplibre;
        if (!map || !maplibre) return;
        const onFix = (pos: { coords: { longitude: number; latitude: number; accuracy?: number } }): void => {
            const lngLat: LngLat = [pos.coords.longitude, pos.coords.latitude];
            map.easeTo({ center: lngLat, zoom: 16, duration: 700 });
            if (this._locateWatchId !== null) {
                this._syncUserDot(lngLat, pos.coords.accuracy ?? 0);
                return;
            }
            this._locateMarker?.remove();
            this._locateMarker = new maplibre.Marker({ color: '#155dfc' }).setLngLat(lngLat).addTo(map) as unknown as {
                remove(): void;
            };
            void this._nearestOp?.run({ lat: lngLat[1], lng: lngLat[0], limit: 3 }).then((res) => {
                this.dispatchEvent(
                    new CustomEvent('pm-locate', {
                        detail: { lngLat, addresses: res?.items ?? [] },
                        bubbles: true,
                        composed: true,
                    }),
                );
            });
        };
        navigator.geolocation.getCurrentPosition(onFix, () => {
            this.dispatchEvent(new CustomEvent('pm-locate', { detail: { error: 'denied' }, bubbles: true, composed: true }));
        });
    };

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        this._panelSize.disconnect();
        if (this._refreshTimer !== null) window.clearTimeout(this._refreshTimer);
        if (this._suggestTimer !== null) window.clearTimeout(this._suggestTimer);
        document.removeEventListener('fullscreenchange', this._onFullscreenChange);
        this._schemeMedia?.removeEventListener('change', this._onSchemeMedia);
        this._schemeMedia = null;
        if (this._lpTimer !== null) window.clearTimeout(this._lpTimer);
        if (this._locateWatchId !== null) navigator.geolocation.clearWatch(this._locateWatchId);
        this._locateWatchId = null;
        this._userLocation = _EMPTY_FC;
        this._removeMiniMap();
        this._balloonPopup = null;
        this._zoneDraw?.draw.stop();
        this._zoneDraw = null;
        for (const dm of this._domMarkers) dm.remove();
        this._domMarkers = [];
        this._map?.remove();
        this._pendingStyle = null;
        this._map = null;
        this._el = null;
        this._hintPopup = null;
        this._cardPopup = null;
        this._locateMarker = null;
        this._rulerPoints = [];
        this._configLayersApplied = false;
        this._mapLayers = new Set();
        cancelAnimationFrame(this._buildingGrowRaf);
        this._pinnedBuilding = null;
        this._hoverBuilding = null;
    }

    static override styles = css`
        :host {
            display: block;
            border-radius: var(--platform-map-radius, var(--radius-lg));
        }
        .pm-wrap {
            --pm-footer-space: var(--space-10);
            --pm-minimap-width: 150px;
            --pm-control-inset: var(--pm-footer-space);
            container-type: inline-size;
            position: relative;
            width: 100%;
            height: 100%;
            overflow: hidden;
            border-radius: inherit;
        }
        .map-canvas {
            position: absolute;
            inset: 0;
        }
        .map-canvas .maplibregl-ctrl-bottom-right {
            right: min(var(--platform-launcher-inline-end-inset, 0px), 25cqi);
        }
        .pm-controls {
            position: absolute;
            top: var(--space-3);
            right: var(--space-3);
            /* Нижняя строка карты отведена под масштаб и ссылки на источники. */
            bottom: var(--pm-control-inset);
            display: flex;
            flex-direction: column;
            gap: var(--space-2);
            align-items: flex-end;
            z-index: 5;
            pointer-events: none;
        }
        @media (max-width: ${MOBILE_MAX_WIDTH_PX}px), (pointer: coarse), (hover: none) {
            .pm-wrap { --platform-button-icon-size: var(--control-min-tap-target); }
        }
        .pm-wrap:has(.pm-route-chip) {
            --pm-control-inset: calc(var(--pm-footer-space) + 64px);
        }
        .pm-controls:has(.pm-ctrl:nth-child(n+3)) {
            overflow-y: auto;
            overscroll-behavior: contain;
            /* Пустые участки между кнопками пропускают нажатия к карте. */
            scrollbar-width: thin;
        }
        .pm-controls > .pm-ctrl { flex-shrink: 0; }
        .pm-controls > :not(platform-popover) {
            pointer-events: auto;
        }
        .pm-ctrl {
            background: color-mix(in srgb, var(--bg-surface) 88%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            border: 1px solid var(--border-default);
            border-radius: var(--radius-lg);
            box-shadow: var(--glass-shadow-subtle);
            overflow: hidden;
        }
        .pm-zoom {
            border: none;
            box-shadow: inset 0 0 0 1px var(--border-default), var(--glass-shadow-subtle);
            display: flex;
            flex-direction: column;
        }
        .pm-zoom button, .pm-icon-btn, .pm-route-modes button, .pm-route-clear {
            width: var(--platform-button-icon-size, 36px);
            height: var(--platform-button-icon-size, 36px);
            flex: none;
            display: grid;
            place-items: center;
            box-sizing: border-box;
            padding: 0;
            transition: var(--motion-transition-interactive);
        }
        .pm-zoom button {
            border: 0;
            background: transparent;
            font-size: var(--icon-size-sm);
            cursor: pointer;
            color: var(--text-primary);
        }
        .pm-zoom button:hover {
            background: var(--bg-secondary);
        }
        .pm-zoom button + button {
            border-top: 1px solid var(--border-default);
        }
        .pm-icon-btn {
            border-radius: var(--radius-full);
            font-size: var(--icon-size-sm);
            cursor: pointer;
            color: var(--text-primary);
        }
        .pm-tools {
            display: grid;
            grid-template-columns: repeat(5, auto);
            gap: var(--space-1);
            padding: var(--space-1);
        }
        .pm-tools .pm-icon-btn {
            border: none;
            box-shadow: none;
            background: transparent;
            backdrop-filter: none;
            -webkit-backdrop-filter: none;
        }
        .pm-icon-btn:hover {
            background: var(--bg-secondary);
        }
        .pm-icon-btn.active, .pm-icon-btn[aria-expanded="true"] {
            background: var(--accent-subtle);
            color: var(--accent);
        }
        .pm-wrap.ruler .map-canvas {
            cursor: crosshair;
        }
        .pm-layers-toggle { display: none; }
        @container (max-width: 420px) {
            .pm-layers-toggle { display: grid; place-items: center; }
            .pm-layers-toggle[aria-expanded="false"] + .pm-layers { display: none; }
        }
        .pm-controls > .pm-layers {
            display: flex;
            flex-direction: column;
            padding: 4px;
            max-height: 240px;
            overflow-y: auto;
            flex-shrink: 1;
            min-height: var(--control-height);
        }
        .pm-layers button {
            display: flex;
            align-items: center;
            gap: 7px;
            padding: 6px 9px;
            border: 0;
            border-radius: var(--radius-sm);
            background: transparent;
            font-size: var(--text-xs);
            cursor: pointer;
            color: var(--text-secondary);
            white-space: nowrap;
        }
        .pm-layers button.active {
            color: var(--text-primary);
            background: var(--bg-secondary);
        }
        .pm-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--swatch, #888);
            opacity: 0.35;
        }
        .pm-layers button.active .pm-dot {
            opacity: 1;
        }
        .pm-count {
            margin-left: auto;
            font-size: 10px;
            color: var(--text-tertiary);
        }
        .pm-stats {
            position: absolute;
            left: var(--space-3);
            bottom: var(--pm-control-inset);
            display: flex;
            gap: 14px;
            padding: 8px 12px;
            background: var(--bg-surface);
            border: 1px solid var(--border-default);
            border-radius: var(--radius-md);
            font-size: var(--text-xs);
            color: var(--text-secondary);
            z-index: 5;
        }
        .pm-stats.pm-stats-raised {
            bottom: 129px;
        }
        .pm-stats b {
            color: var(--text-primary);
        }
        .pm-stats-err {
            color: var(--error);
        }
        .pm-panel {
            position: absolute;
            top: var(--space-3);
            left: var(--space-3);
            bottom: var(--space-3);
            width: 300px;
            z-index: 6;
            display: flex;
        }
        .pm-panel.collapsed { width: 44px; height: fit-content; }
        .pm-panel:not(.collapsed) { bottom: max(76px, var(--pm-control-inset)); }
        .pm-panel:has(~ .pm-minimap):not(.collapsed) { bottom: 134px; }
        .pm-wrap:has(.pm-panel:not(.collapsed)) .pm-stats { left: 324px; bottom: max(78px, var(--pm-control-inset)); }
        @container (min-width: 640px) {
            .pm-wrap:has(.pm-panel:not(.collapsed)) .pm-stats-raised {
                left: calc(var(--pm-minimap-width) + 2 * var(--space-3));
                bottom: max(64px, var(--pm-control-inset));
            }
        }
        .pm-panel platform-zone-address-panel {
            flex: 1;
            min-height: 0;
            border-radius: var(--radius-md);
            box-shadow: var(--glass-shadow-subtle);
            overflow: hidden;
        }
        .pm-hint {
            font-size: var(--text-xs);
        }
        :host .maplibregl-popup-content {
            background: var(--bg-elevated);
            color: var(--text-primary);
        }
        :host .maplibregl-popup-close-button { color: inherit; }
        :host .maplibregl-popup-anchor-bottom .maplibregl-popup-tip { border-top-color: var(--bg-elevated); }
        :host .maplibregl-popup-anchor-top .maplibregl-popup-tip { border-bottom-color: var(--bg-elevated); }
        :host .pm-card-popup .maplibregl-popup-content {
            border-radius: var(--radius-md);
            box-shadow: 0 6px 24px rgba(15, 23, 42, 0.18);
            padding: 0;
        }
        :host .pm-hint .maplibregl-popup-content {
            border-radius: var(--radius-md);
            box-shadow: 0 4px 18px rgba(15, 23, 42, 0.16);
            padding: 7px 11px;
        }
        .pm-card {
            font-family: inherit;
            color: var(--text-primary);
            padding: var(--space-3) 14px 10px;
            min-width: 200px;
            max-width: 320px;
        }
        .pm-card + .pm-card {
            border-top: 1px solid var(--border-default);
            margin-top: 4px;
            padding-top: 10px;
        }
        .pm-card-kind {
            display: flex;
            align-items: center;
            gap: 6px;
            font-size: 10.5px;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: var(--text-secondary);
            margin-bottom: 5px;
        }
        .pm-card-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--chip, var(--accent));
            box-shadow: 0 0 0 2.5px color-mix(in srgb, var(--chip, #155dfc) 22%, transparent);
            flex-shrink: 0;
        }
        .pm-card-title {
            font-size: 14px;
            font-weight: 650;
            line-height: 1.3;
            color: var(--text-primary);
            margin-right: 14px;
        }
        .pm-card-sub {
            font-size: 12.5px;
            color: var(--text-secondary);
            margin-top: 2px;
        }
        .pm-card-rows {
            display: flex;
            flex-direction: column;
            gap: 3px;
            margin-top: 8px;
        }
        .pm-card-row {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: var(--space-3);
            font-size: var(--text-xs);
        }
        .pm-card-row-k {
            color: var(--text-secondary);
        }
        .pm-card-row-v {
            color: var(--text-primary);
            font-weight: var(--font-medium);
            text-align: right;
            overflow-wrap: anywhere;
        }
        .pm-card-tags {
            display: flex;
            gap: 4px;
            margin-top: 8px;
        }
        .pm-card-tag {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-width: 24px;
            height: 22px;
            border-radius: var(--radius-full);
            background: color-mix(in srgb, var(--error) 10%, transparent);
            font-size: var(--text-sm);
            line-height: 1;
        }
        .pm-card-hero {
            display: block;
            width: calc(100% + 28px);
            max-width: none;
            height: 124px;
            margin: -12px -14px 10px;
            object-fit: cover;
            border-radius: var(--radius-md) var(--radius-md) 0 0;
        }
        .pm-card-rating {
            display: flex;
            align-items: center;
            gap: 6px;
            margin-top: 3px;
            font-size: 12.5px;
        }
        .pm-card-stars {
            position: relative;
            display: inline-block;
            font-size: var(--text-sm);
            line-height: 1;
            letter-spacing: 1px;
        }
        .pm-card-stars-bg {
            color: #d4d4d8;
            white-space: nowrap;
        }
        .pm-card-stars-fill {
            position: absolute;
            left: 0;
            top: 0;
            overflow: hidden;
            white-space: nowrap;
            color: #f59e0b;
        }
        .pm-card-rating-v {
            font-weight: 650;
            color: var(--text-primary);
        }
        .pm-card-rating-n {
            color: var(--text-secondary);
            font-size: var(--text-xs);
        }
        .pm-card-actions {
            display: flex;
            gap: var(--space-2);
            margin-top: 10px;
            flex-wrap: wrap;
        }
        .pm-card-act {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            height: 30px;
            padding: 0 14px;
            border-radius: var(--radius-full);
            border: none;
            background: color-mix(in srgb, var(--accent) 10%, transparent);
            color: var(--accent);
            font-size: 12.5px;
            font-weight: var(--font-semibold);
            font-family: inherit;
            text-decoration: none;
            cursor: pointer;
            transition:
                background 0.15s ease,
                transform 0.1s ease;
        }
        .pm-card-act:hover {
            background: color-mix(in srgb, var(--accent) 16%, transparent);
        }
        .pm-card-act:active {
            transform: scale(0.97);
        }
        .pm-card-act-primary {
            background: var(--accent);
            color: var(--text-on-accent);
        }
        .pm-card-act-primary:hover {
            background: color-mix(in srgb, var(--accent) 88%, #000000);
        }
        .pm-card-act-danger {
            background: color-mix(in srgb, var(--error) 10%, transparent);
            color: var(--error);
        }
        .pm-card-act-danger:hover {
            background: color-mix(in srgb, var(--error) 18%, transparent);
        }
        .pm-card-meta {
            margin-top: 8px;
            font-size: 11px;
            color: var(--text-secondary);
        }
        .pm-card-footer {
            margin-top: 9px;
            padding-top: 8px;
            border-top: 1px solid color-mix(in srgb, var(--border-default) 65%, transparent);
        }
        .pm-card-coords {
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: 11px;
            color: var(--text-secondary);
            letter-spacing: 0.01em;
        }
        .pm-card-footer .pm-card-meta {
            margin-top: 0;
        }
        :host .pm-balloon .maplibregl-popup-content,
        :host .pm-cluster-popup .maplibregl-popup-content {
            color: var(--text-primary);
        }
        .pm-hint .maplibregl-popup-content {
            color: var(--text-primary);
            font-weight: var(--font-medium);
        }
        .pm-search {
            position: absolute;
            top: var(--space-3);
            left: var(--space-3);
            width: min(320px, calc(100% - 140px));
            z-index: 6;
        }
        .pm-search.with-panel {
            left: 324px;
            width: min(320px, calc(100% - 464px));
        }
        .pm-search.with-panel:has(~ .pm-panel.collapsed) {
            left: 72px;
            width: min(320px, calc(100% - 150px));
        }
        @container (max-width: 639px) {
            .pm-controls > .pm-layers { max-height: min(40%, 240px); }
            .pm-panel { width: min(300px, calc(100% - 80px)); z-index: 7; }
            .pm-panel:has(~ .pm-minimap):not(.collapsed) { bottom: max(76px, var(--pm-control-inset)); }
            .pm-wrap:has(.pm-panel:not(.collapsed)) .pm-stats { display: none; }
            .pm-search.with-panel:has(~ .pm-panel:not(.collapsed)) { display: none; }
            .pm-wrap .pm-stats {
                box-sizing: border-box;
                max-width: calc(100% - var(--platform-button-icon-size, 36px) - 3 * var(--space-3));
                flex-wrap: wrap;
                padding: var(--space-2);
                gap: var(--space-1) var(--space-2);
            }
        }
        @container (max-width: 480px) {
            .pm-wrap .pm-route-chip:has(.pm-route-modes) {
                flex-direction: column;
                border-radius: var(--radius-xl);
            }
            .pm-wrap:has(.pm-route-modes) > :is(.pm-controls, .pm-stats, .pm-panel) {
                --pm-control-inset: calc(var(--pm-footer-space) + 2 * var(--platform-button-icon-size, 36px) + 24px);
            }
        }
        /* На низких картах инструменты делят верхнюю строку с поиском. */
        .short .pm-controls {
            flex-direction: row;
            align-items: flex-start;
            gap: var(--space-1);
            overflow: visible;
        }
        .short .pm-zoom { flex-direction: row; }
        .short .pm-zoom button + button {
            border-top: 0;
            border-inline-start: 1px solid var(--border-default);
        }
        .short .pm-layers-toggle { display: grid; }
        .short .pm-layers-toggle[aria-expanded="false"] + .pm-layers,
        .short .pm-search.with-panel:has(~ .pm-panel:not(.collapsed)),
        .short:has(.pm-panel:not(.collapsed)) .pm-stats { display: none; }
        .short .pm-controls > .pm-layers {
            position: absolute;
            top: calc(var(--platform-button-icon-size, 36px) + var(--space-2));
            right: 0;
            max-height: calc(100% - var(--platform-button-icon-size, 36px) - var(--space-2));
            box-sizing: border-box;
        }
        .short .pm-status {
            position: absolute;
            right: 0;
            bottom: 0;
            white-space: nowrap;
        }
        .short .pm-controls:has([aria-expanded="true"]) .pm-status { display: none; }
        .short .pm-search { max-width: calc(100% - 5 * var(--platform-button-icon-size, 36px) - 100px); }
        .short .pm-panel:not(.collapsed) { bottom: var(--pm-footer-space); }
        /* Оставить место для счётчика адресов над статистикой и маршрута под ней. */
        .pm-wrap.short .pm-stats { padding-block: var(--space-1); }
        .pm-search-input {
            width: 100%;
            box-sizing: border-box;
            padding: 10px 34px 10px 14px;
            border: 1px solid var(--border-default);
            border-radius: var(--radius-full);
            background: color-mix(in srgb, var(--bg-surface) 92%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            box-shadow: var(--glass-shadow-subtle);
            font-size: var(--text-sm);
            color: var(--text-primary);
            outline: none;
            transition: var(--motion-transition-interactive);
        }
        @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
            /* iOS увеличивает страницу при фокусе на мелком тексте. */
            .pm-search-input { font-size: max(16px, var(--text-sm)); min-height: var(--platform-bottom-nav-tap-target); }
            .pm-search:not(.with-panel) {
                width: min(320px, calc(100% - var(--platform-bottom-nav-tap-target) - 3 * var(--space-3)));
            }
        }
        .pm-search-input:focus {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 18%, transparent), var(--glass-shadow-subtle);
        }
        .pm-search-busy {
            position: absolute;
            right: var(--space-3);
            top: 50%;
            width: 14px;
            height: 14px;
            margin-top: -7px;
            border: 2px solid var(--border-default);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: pm-spin 0.7s linear infinite;
        }
        .pm-suggest {
            margin-top: 6px;
            border: 1px solid var(--border-default);
            border-radius: var(--radius-lg);
            background: color-mix(in srgb, var(--bg-surface) 96%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            box-shadow: 0 8px 28px rgba(15, 23, 42, 0.18);
            overflow: hidden;
        }
        .pm-suggest-item {
            display: flex;
            flex-direction: column;
            gap: 2px;
            width: 100%;
            padding: 9px 14px;
            border: 0;
            background: transparent;
            text-align: left;
            cursor: pointer;
            font-size: var(--text-sm);
            color: var(--text-primary);
            transition: background 0.12s ease;
        }
        .pm-suggest-item:hover,
        .pm-suggest-item:focus-visible {
            background: var(--bg-secondary);
        }
        .pm-suggest-item + .pm-suggest-item {
            border-top: 1px solid color-mix(in srgb, var(--border-default) 60%, transparent);
        }
        .pm-suggest-name {
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .pm-suggest-sub {
            font-size: 11px;
            color: var(--text-secondary);
        }
        .pm-status {
            display: flex;
            gap: 10px;
            align-items: center;
            padding: 5px 10px;
            border-radius: var(--radius-full);
            background: color-mix(in srgb, var(--bg-surface) 85%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            border: 1px solid var(--border-default);
            font-size: 11px;
            font-variant-numeric: tabular-nums;
            color: var(--text-secondary);
            z-index: 5;
        }
        .pm-status-zoom {
            color: var(--text-primary);
            font-weight: var(--font-semibold);
        }
        .pm-minimap {
            position: absolute;
            left: var(--space-3);
            bottom: var(--space-3);
            width: var(--pm-minimap-width);
            height: 105px;
            border-radius: var(--radius-md);
            overflow: hidden;
            border: 1px solid var(--border-default);
            box-shadow: 0 8px 28px rgba(15, 23, 42, 0.2);
            z-index: 6;
            cursor: pointer;
        }
        .pm-minimap .maplibregl-ctrl-attrib {
            display: none;
        }
        .pm-balloon .maplibregl-popup-content {
            font-family: inherit;
            font-size: var(--text-sm);
            font-weight: var(--font-semibold);
            padding: 8px 28px 8px 12px;
        }
        .pm-menu {
            position: absolute;
            min-width: 180px;
            ${menuSurface}
            overflow: hidden;
            z-index: 20;
        }
        .pm-menu button {
            ${menuItem}
            transition: var(--motion-transition-colors);
        }
        .pm-menu button:hover {
            background: var(--glass-tint-medium);
        }
        .pm-route-chip {
            position: absolute;
            left: 50%;
            bottom: var(--pm-footer-space);
            transform: translateX(-50%);
            display: flex;
            align-items: center;
            width: max-content;
            max-width: calc(100% - 2 * var(--space-2));
            box-sizing: border-box;
            gap: var(--space-1);
            padding: var(--space-1);
            border-radius: var(--radius-full);
            border: 1px solid var(--border-default);
            background: var(--glass-solid-strong);
            box-shadow: var(--glass-shadow-medium);
            font-family: var(--font-sans);
            font-size: var(--text-sm);
            color: var(--text-primary);
            z-index: 15;
            white-space: nowrap;
        }
        .pm-route-summary {
            display: flex;
            align-items: center;
            max-width: 100%;
            min-width: 0;
            gap: var(--space-1);
        }
        .pm-route-text, .pm-route-hint {
            padding-inline: var(--space-2);
            white-space: normal;
            overflow-wrap: anywhere;
        }
        .pm-route-modes {
            display: flex;
            flex: none;
            border-radius: var(--radius-full);
            background: var(--bg-secondary);
            overflow: hidden;
        }
        .pm-route-modes button {
            border: 0;
            border-radius: inherit;
            background: transparent;
            font-size: 14px;
            cursor: pointer;
            color: var(--text-primary);
            transition: var(--motion-transition-interactive);
        }
        .pm-route-modes button:focus-visible {
            outline: var(--focus-outline);
            outline-offset: -2px;
        }
        .pm-route-modes button:hover {
            background: var(--glass-tint-medium);
        }
        .pm-route-modes button.active {
            color: var(--text-on-accent);
            background: var(--accent);
        }
        .pm-route-text {
            font-weight: var(--font-semibold);
        }
        .pm-route-hint {
            color: var(--text-secondary);
        }
        .pm-route-busy {
            width: 16px;
            height: 16px;
            border: 2px solid var(--border-default);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: pm-spin 0.8s linear infinite;
        }
        .pm-route-clear {
            border: 0;
            background: transparent;
            font-size: 17px;
            line-height: 1;
            color: var(--text-secondary);
            cursor: pointer;
            border-radius: var(--radius-full);
        }
        .pm-route-clear:hover {
            background: var(--bg-secondary);
            color: var(--text-primary);
        }
        .pm-route-legs {
            position: absolute;
            left: 50%;
            bottom: calc(100% + var(--space-2));
            transform: translateX(-50%);
            display: flex;
            flex-direction: column;
            gap: 2px;
            padding: 8px 10px;
            border-radius: var(--radius-lg);
            border: 1px solid var(--border-default);
            background: color-mix(in srgb, var(--bg-surface) 92%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            box-shadow: 0 4px 18px rgba(15, 23, 42, 0.14);
            font-size: var(--text-xs);
            color: var(--text-primary);
            z-index: 15;
            min-width: 180px;
        }
        .pm-route-leg {
            display: flex;
            justify-content: space-between;
            gap: 14px;
            padding: 3px 4px;
            border-radius: var(--radius-inset);
        }
        .pm-route-leg-pts {
            font-weight: var(--font-semibold);
        }
        .pm-route-leg-m {
            color: var(--text-secondary);
        }
        .pm-toast {
            position: absolute;
            left: 50%;
            bottom: 56px;
            transform: translateX(-50%);
            padding: 8px 16px;
            border-radius: var(--radius-full);
            background: rgba(15, 23, 42, 0.88);
            color: #f8fafc;
            font-size: 12.5px;
            font-weight: var(--font-medium);
            box-shadow: 0 6px 20px rgba(15, 23, 42, 0.3);
            z-index: 25;
            pointer-events: none;
            animation: pm-toast-in 0.18s ease;
        }
        @keyframes pm-toast-in {
            from {
                opacity: 0;
                transform: translateX(-50%) translateY(6px);
            }
            to {
                opacity: 1;
                transform: translateX(-50%) translateY(0);
            }
        }
        .pm-cluster-list {
            display: flex;
            flex-direction: column;
            gap: 1px;
            max-height: 220px;
            overflow-y: auto;
            min-width: 160px;
        }
        .pm-cluster-item {
            border: 0;
            background: transparent;
            text-align: left;
            padding: 7px 10px;
            font-size: 12.5px;
            font-family: inherit;
            color: var(--text-primary);
            cursor: pointer;
            border-radius: var(--radius-sm);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .pm-cluster-item:hover {
            background: var(--bg-secondary);
        }
        .pm-cluster-popup .maplibregl-popup-content {
            padding: 6px;
            border-radius: var(--radius-md);
        }
        .pm-compass-arrow {
            display: inline-block;
            font-size: var(--text-sm);
            color: var(--error);
            transition: transform 0.15s ease;
        }
        .pm-overlay {
            position: absolute;
            inset: 0;
            display: flex;
            flex-direction: column;
            gap: var(--space-3);
            align-items: center;
            justify-content: center;
            background: color-mix(in srgb, var(--bg-surface) 78%, transparent);
            backdrop-filter: blur(var(--glass-blur-subtle));
            -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
            font-family: inherit;
            font-size: var(--text-sm);
            font-weight: var(--font-medium);
            letter-spacing: var(--tracking-wide, 0.02em);
            color: var(--text-secondary);
            z-index: 8;
        }
        .pm-spinner {
            width: 22px;
            height: 22px;
            border: 3px solid var(--glass-border-subtle);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: pm-spin 0.8s linear infinite;
        }
        .pm-error-title {
            font-size: var(--text-base);
            font-weight: var(--font-semibold);
            color: var(--text-primary);
        }
        .pm-retry {
            padding: 8px 18px;
            border: 0;
            border-radius: var(--radius-full);
            background: var(--accent);
            color: var(--text-on-accent);
            font-family: inherit;
            font-size: var(--text-sm);
            font-weight: var(--font-medium);
            cursor: pointer;
        }
        @keyframes pm-spin {
            to {
                transform: rotate(360deg);
            }
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        'platform-map': PlatformMapEl;
    }
}

if (!customElements.get('platform-map')) {
    customElements.define('platform-map', PlatformMapEl);
}
