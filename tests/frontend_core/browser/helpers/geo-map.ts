/** Real MapLibre with the WTR style and deterministic Geo event responses. */
import { fixture, html, expect, elementUpdated, waitUntil } from './render.js';
import { resetPlatformState, bootstrapTestBus } from './reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { geoLayersOp, geoLayerFeaturesOp, geoMapSlice } from '@platform/lib/events/resources/geo-layers.resource.js';
import { geoAddressSuggestOp, geoAddressNearestOp, geoAddressesInZoneOp } from '@platform/lib/events/resources/geo-addresses.resource.js';
import { geoRouteOp, geoIsochroneOp } from '@platform/lib/events/resources/geo-route.resource.js';
import type { GeoAddressListResponse } from '@platform/lib/events/wire/geo.gen.js';
import type { PlatformMapConfig } from '@platform/lib/components/platform-map.js';
import '@platform/lib/components/platform-map.js';

const ADDRESS_OPS = [geoAddressSuggestOp, geoAddressNearestOp, geoAddressesInZoneOp];
const FACTORIES = [
    geoLayersOp,
    geoLayerFeaturesOp,
    geoMapSlice,
    ...ADDRESS_OPS,
    geoRouteOp,
    geoIsochroneOp,
];

export const ZONE = {
    type: 'Polygon' as const,
    coordinates: [
        [
            [37.5, 55.7],
            [37.7, 55.7],
            [37.7, 55.8],
            [37.5, 55.8],
            [37.5, 55.7],
        ],
    ],
};

type StoreFeature = {
    geometry: { type: string; coordinates: number[][][] };
    properties?: Record<string, unknown>;
};

export type TestMap = {
    isStyleLoaded(): boolean;
    loaded(): boolean;
    isMoving(): boolean;
    getCanvas(): HTMLCanvasElement;
    project(lngLat: [number, number]): { x: number; y: number };
    getCenter?(): { lng: number; lat: number };
    getSource(id: string): { setData(d: unknown): void; _data?: { geojson?: { features?: unknown[] } } } | undefined;
    getLayer(id: string): unknown;
    addSource(id: string, def: unknown): void;
    addLayer(def: unknown, beforeId?: string): void;
    queryRenderedFeatures(
        pointOrBox: unknown,
        opts?: { layers?: string[] },
    ): Array<{ geometry: { type: string }; sourceLayer?: string; properties?: Record<string, unknown> }>;
    setBearing(b: number): void;
    getBearing(): number;
    fire(name: string): void;
    setStyle(url: string): void;
    getStyle(): { layers: Array<{ id: string; type: string }>; sources: Record<string, unknown> };
    getPaintProperty(layer: string, prop: string): string;
    getPitch(): number;
};

type TestDraw = {
    getMode(): string;
    getSnapshot(): StoreFeature[];
};

export type MapEl = HTMLElement & {
    shadowRoot: ShadowRoot;
    config: PlatformMapConfig;
    _ready: boolean;
    _mode: string;
    _scheme: string;
    _routeInfo: { distanceM: number; durationS: number } | null;
    _routeBuildPts: [number, number][];
    _tilted: boolean;
    _rulerAreaM2(): number;
    getMap(): TestMap | null;
    getDraw(): { draw: TestDraw } | null;
};

const LAYERS_RESULT = {
    layers: [
        { name: 'roads', count: 100, color: '#3b82f6' },
        { name: 'addresses', count: 50, color: '#f59e0b' },
    ],
};

let geoBundle: Record<string, unknown> | undefined;

async function seedI18n() {
    const bus = getPlatformBus();
    await waitUntil(
        () => {
            const i18n = bus.getState().i18n;
            if (i18n.loading) return false;
            const bundle = i18n.translations[i18n.locale];
            return Boolean(bundle && typeof bundle === 'object' && 'platform' in bundle);
        },
        'i18n bootstrap settled',
        { timeout: 15_000 },
    );
    if (!geoBundle) {
        const response = await fetch('/core/i18n/generated/ru.json');
        if (!response.ok) throw new Error(`seedI18n: ${response.status}`);
        const bundle = (await response.json()) as { geo: Record<string, unknown> };
        geoBundle = bundle.geo;
    }
    const prev = bus.getState().i18n.translations.ru;
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
        locale: 'ru',
        bundle: { ...prev, geo: structuredClone(geoBundle) },
    });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru' });
}

const ADDRESS_RESULT: GeoAddressListResponse = {
    total: 1,
    items: [
        {
            geo_address_id: 1,
            osm_type: 'node',
            osm_id: 1001,
            display_name: 'Москва, Тверская улица, 1',
            city: 'Москва',
            street: 'Тверская улица',
            housenumber: '1',
            lat: 55.7501,
            lng: 37.6173,
        },
    ],
};

/** Ответить на geo запросы боевым контрактом (async, как WS). */
function answerGeo(): void {
    const bus = getPlatformBus();
    bus.subscribeType(geoLayersOp.events.REQUESTED, (event) => {
        queueMicrotask(() => {
            bus.dispatch(geoLayersOp.events.SUCCEEDED, { result: LAYERS_RESULT }, { causation_id: event.id, source: 'http' });
        });
    });
    for (const { events } of ADDRESS_OPS) {
        bus.subscribeType(events.REQUESTED, (event) => {
            queueMicrotask(() => {
                bus.dispatch(events.SUCCEEDED, { result: ADDRESS_RESULT }, { causation_id: event.id, source: 'http' });
            });
        });
    }
    bus.subscribeType(geoLayerFeaturesOp.events.REQUESTED, (event) => {
        queueMicrotask(() => {
            bus.dispatch(
                geoLayerFeaturesOp.events.SUCCEEDED,
                {
                    result: {
                        features: [
                            {
                                layer: 'addresses',
                                geometry: { type: 'Point', coordinates: [37.6, 55.75] },
                                properties: { display_name: 'Москва, Тверская, 1' },
                            },
                            {
                                layer: 'addresses',
                                geometry: { type: 'Point', coordinates: [37.62, 55.755] },
                                properties: {
                                    display_name: 'Кофейня «Зерно»',
                                    photo_url: '/core/frontend/static/assets/icons/circle.svg',
                                    rating: 4.6,
                                    reviews_count: 128,
                                    open_until: 'Открыто до 22:00',
                                    website: 'https://zerno.example.com/menu',
                                    phone: '+7 495 123-45-67',
                                },
                            },
                        ],
                    },
                },
                { causation_id: event.id, source: 'http' },
            );
        });
    });
    bus.subscribeType(geoRouteOp.events.REQUESTED, (event) => {
        queueMicrotask(() => {
            const p = event.payload as { from_point: { lng: number; lat: number }; to_point: { lng: number; lat: number } };
            bus.dispatch(
                geoRouteOp.events.SUCCEEDED,
                {
                    result: {
                        distance_m: 900,
                        duration_s: 120,
                        geometry: {
                            type: 'LineString',
                            coordinates: [
                                [p.from_point.lng, p.from_point.lat],
                                [p.to_point.lng, p.to_point.lat],
                            ],
                        },
                        legs: [],
                    },
                },
                { causation_id: event.id, source: 'http' },
            );
        });
    });
    bus.subscribeType(geoIsochroneOp.events.REQUESTED, (event) => {
        queueMicrotask(() => {
            const p = event.payload as { center: { lng: number; lat: number }; minutes: number };
            const d = 0.002 * (p.minutes / 5);
            bus.dispatch(
                geoIsochroneOp.events.SUCCEEDED,
                {
                    result: {
                        minutes: p.minutes,
                        polygon: {
                            type: 'Polygon',
                            coordinates: [
                                [
                                    [p.center.lng - d, p.center.lat - d],
                                    [p.center.lng + d, p.center.lat - d],
                                    [p.center.lng + d, p.center.lat + d],
                                    [p.center.lng - d, p.center.lat + d],
                                    [p.center.lng - d, p.center.lat - d],
                                ],
                            ],
                        },
                    },
                },
                { causation_id: event.id, source: 'http' },
            );
        });
    });
}

export async function mapEl(config: PlatformMapConfig): Promise<MapEl> {
    const el = await fixture<MapEl>(
        html`<platform-map style="display:block;height:480px;width:640px" .config=${config}></platform-map>`,
    );
    await waitUntil(() => !!el.getMap() && el._ready, 'MapLibre style ready', { timeout: 9000 });
    expect(el.getMap(), 'MapLibre инициализирован').to.exist;
    expect(el._ready, 'стиль загружен').to.equal(true);
    await elementUpdated(el);
    return el;
}

export async function setupGeoMap(): Promise<void> {
    resetPlatformState();
    setDefaultI18nNamespace('geo');
    bootstrapTestBus({ factories: FACTORIES });
    await seedI18n();
    answerGeo();
}
