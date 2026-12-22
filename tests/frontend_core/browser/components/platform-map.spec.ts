import {
    fixture,
    html,
    expect,
    elementUpdated,
    aTimeout,
    waitUntil,
    nextFrame,
} from '../helpers/render.js';
import { ensureTokensLoaded, qs } from '../helpers/dom.js';
import { setViewport } from '@web/test-runner-commands';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { geoLayerFeaturesOp } from '@platform/lib/events/resources/geo-layers.resource.js';
import { ZONE, mapEl, setupGeoMap, type MapEl } from '../helpers/geo-map.js';

describe('platform-map', function () {
    this.timeout(60_000);

    beforeEach(setupGeoMap);

    it('на телефоне фокус поиска не требует зума, кнопки карты не перекрывают поле', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await ensureTokensLoaded();
            await setViewport({ width: 390, height: 660 });
            const el = await mapEl({ interactive: true, controls: { search: true, zoom: true } });
            el.style.width = '360px';
            const input = qs<HTMLInputElement>(el.shadowRoot, '.pm-search-input');
            input.focus();
            expect(parseFloat(getComputedStyle(input).fontSize)).to.be.at.least(16);
            const zoom = qs(el.shadowRoot, '.pm-zoom button').getBoundingClientRect();
            expect(input.getBoundingClientRect().right).to.be.lessThan(zoom.left);
            expect(zoom.height).to.be.at.least(48);
        } finally {
            await setViewport(viewport);
        }
    });

    it('keeps map tools reachable on a short phone and returns focus after selection', async () => {
        await ensureTokensLoaded();
        const el = await mapEl({
            interactive: true, layers: { fetch: false },
            controls: { zoom: true, locate: true, ruler: true, rulerArea: true, fit: true,
                compass: true, scheme: true, export: true, tilt: true, share: true, fullscreen: true },
        });
        el.style.width = '304px';
        el.style.height = '320px';
        await waitUntil(() => !!el.shadowRoot.querySelector('[aria-haspopup="menu"]'));
        const controls = qs(el.shadowRoot, '.pm-controls');
        const more = qs<HTMLButtonElement>(controls, '[aria-haspopup="menu"]');
        expect(controls.scrollHeight).to.be.at.most(controls.clientHeight);
        expect(more.getBoundingClientRect().bottom).to.be.at.most(controls.getBoundingClientRect().bottom);
        more.click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true');
        const menu = qs(controls, 'platform-menu');
        if (!menu.shadowRoot) throw new Error('map tool menu required');
        const ruler = qs<HTMLButtonElement>(menu.shadowRoot, '[data-menu-item="ruler"]');
        expect(ruler.getBoundingClientRect().width).to.be.greaterThan(0);
        ruler.click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'false');
        expect(el.shadowRoot.activeElement).to.equal(more);
        expect(el.shadowRoot.querySelector('.pm-wrap.ruler')).to.exist;
        more.click();
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true');
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await waitUntil(() => more.getAttribute('aria-expanded') === 'false');
        expect(el.shadowRoot.activeElement).to.equal(more);
        el.style.width = '780px';
        await waitUntil(() => !!controls.querySelector('.pm-tools'));
        expect(controls.querySelector('[aria-haspopup="menu"]')).to.equal(null);
        expect(qs(controls, '[data-action="ruler"]').getAttribute('aria-pressed')).to.equal('true');
        el.style.height = '160px';
        await waitUntil(() => !!controls.querySelector('[aria-haspopup="menu"]'));
        const menuButton = qs(controls, '[aria-haspopup="menu"]').getBoundingClientRect();
        const zoom = qs(controls, '.pm-zoom').getBoundingClientRect();
        expect(menuButton.top).to.equal(zoom.top);
        expect(menuButton.left).to.be.greaterThan(zoom.right);
        expect(controls.scrollHeight).to.be.at.most(controls.clientHeight);
    });

    it('при недоступном WebGL снимает загрузку и даёт повторить запуск карты', async () => {
        const getContext = HTMLCanvasElement.prototype.getContext;
        let el: MapEl;
        const stages: string[] = [];
        HTMLCanvasElement.prototype.getContext = new Proxy(getContext, {
            apply(target, canvas, args) {
                if (String(args[0]).includes('webgl')) return null;
                return Reflect.apply(target, canvas, args);
            },
        });
        try {
            el = await fixture<MapEl>(html`<platform-map style="display:block;height:420px;width:360px"
                @pm-error=${(e: CustomEvent<{ stage: string }>) => stages.push(e.detail.stage)}></platform-map>`);
            await waitUntil(() => !!el.shadowRoot.querySelector('.pm-retry'), 'показать повтор', { timeout: 10_000 });
            expect(stages).to.deep.equal(['init']);
            expect(el.shadowRoot.querySelector('.pm-loading')).to.equal(null);
        } finally {
            HTMLCanvasElement.prototype.getContext = getContext;
        }
        qs(el.shadowRoot, '.pm-retry').click();
        await waitUntil(() => el._ready, 'карта восстановилась', { timeout: 10_000 });
        expect(el.shadowRoot.querySelectorAll('.maplibregl-canvas')).to.have.length(1);
    });

    it('базовый config → canvas MapLibre + zoom-контролы', async () => {
        const el = await mapEl({ interactive: true });
        const canvas = el.shadowRoot.querySelector('canvas.maplibregl-canvas');
        expect(canvas, 'canvas карты').to.exist;
        expect(el.shadowRoot.querySelector('.pm-zoom'), 'zoom-контрол').to.exist;
    });

    it('layers.fetch → layer_features_requested по bbox + панель слоёв из реестра', async () => {
        const events: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeType(geoLayerFeaturesOp.events.REQUESTED, (e) => events.push(e));
        const el = await mapEl({
            interactive: true,
            controls: { layers: true },
            layers: { fetch: true },
        });
        await waitUntil(
            () => events.length > 0,
            'layer_features запрошен после load',
            { timeout: 10_000 },
        );
        const req = events[0]!.payload as { layers: string[]; south: number; west: number; zoom: number };
        expect(typeof req.south).to.equal('number');
        expect(typeof req.west).to.equal('number');
        expect(typeof req.zoom).to.equal('number');
        await elementUpdated(el);
        const layerPanel = el.shadowRoot.querySelector('.pm-layers');
        expect(layerPanel, 'панель слоёв').to.exist;
        expect(layerPanel!.textContent).to.include('Дороги');
        el.style.setProperty('--platform-launcher-inline-end-inset', '80px');
        const sources = qs(el.shadowRoot, '.maplibregl-ctrl-bottom-right').getBoundingClientRect();
        expect(sources.right).to.be.at.most(el.getBoundingClientRect().right - 80);
        expect(qs(el.shadowRoot, '.pm-controls').getBoundingClientRect().bottom).to.be.at.most(sources.top);
    });

    for (const width of [540, 740]) {
        it(`низкая карта ${width}px разделяет адреса, статистику зоны и маршрут`, async () => {
            await ensureTokensLoaded();
            const el = await mapEl({
                interactive: true,
                layers: { fetch: false },
                route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
                addressesPanel: { zone: ZONE },
                draw: { zone: ZONE },
            });
            el.style.width = `${width}px`;
            el.style.height = '208px';
            const root = el.shadowRoot;
            const panel = qs(root, 'platform-zone-address-panel');
            await waitUntil(() =>
                panel.shadowRoot?.querySelector('.rail-count')?.textContent === '1'
                && !!root.querySelector('.pm-stats') && !!root.querySelector('.pm-route-chip'),
            );
            const stats = qs(root, '.pm-stats').getBoundingClientRect();
            expect(stats.width).to.be.greaterThan(0);
            expect(stats.top).to.be.at.least(panel.getBoundingClientRect().bottom);
            expect(stats.bottom).to.be.at.most(qs(root, '.pm-route-chip').getBoundingClientRect().top);
            expect(stats.right).to.be.at.most(el.getBoundingClientRect().right);
        });
    }

    it('на узкой карте панель адресов оставляет карту видимой и раскрывается по кнопке', async () => {
        const el = await fixture<MapEl>(
            html`<platform-map style="display:block;height:480px;width:365px"
                .config=${{ interactive: true, addressesPanel: { zone: ZONE }, controls: { search: true } }}
            ></platform-map>`,
        );
        const panel = el.shadowRoot.querySelector('platform-zone-address-panel');
        if (!(panel instanceof HTMLElement)) throw new Error('address panel required');
        await waitUntil(() => !!panel.shadowRoot?.querySelector('[data-action="panel-expand"]'));
        const rail = panel.getBoundingClientRect();
        expect(rail.width).to.be.lessThan(60);
        expect(rail.height).to.be.lessThan(140);
        const search = el.shadowRoot.querySelector('.pm-search');
        const expand = panel.shadowRoot?.querySelector('[data-action="panel-expand"]');
        if (!(expand instanceof HTMLButtonElement) || !search) throw new Error('map controls required');
        expect(search.getBoundingClientRect().left).to.be.greaterThan(rail.right);
        expand.click();
        await waitUntil(() => panel.getBoundingClientRect().width > 200);
        expect(panel.shadowRoot?.querySelector('input[type=search]')).to.exist;
        // На той же стороне порога сохраняем ручной выбор пользователя.
        el.style.width = '390px';
        await nextFrame();
        await nextFrame();
        expect(panel.getBoundingClientRect().width).to.be.greaterThan(200);
        el.style.width = '900px';
        await nextFrame();
        await nextFrame();
        expect(panel.getBoundingClientRect().width).to.be.greaterThan(200);
        el.style.width = '320px';
        await waitUntil(() => panel.getBoundingClientRect().width < 60);
        expect(search.getBoundingClientRect().left).to.be.greaterThan(panel.getBoundingClientRect().right);
    });

    it('toggle слоя → geo/map/toggle + pm-layer-toggle', async () => {
        const el = await mapEl({ interactive: true, controls: { layers: true } });
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-layers button') !== null,
            'кнопки слоёв',
            { timeout: 10_000 },
        );
        el.style.width = '320px';
        const layers = qs(el.shadowRoot, '.pm-layers');
        const toggle = el.shadowRoot.querySelector<HTMLButtonElement>('.pm-layers-toggle')!;
        await waitUntil(() => toggle.clientWidth > 0);
        expect(layers.getBoundingClientRect().width).to.equal(0);
        toggle.click();
        await elementUpdated(el);
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        expect(layers.getBoundingClientRect().width).to.be.greaterThan(0);
        const toggles: string[] = [];
        el.addEventListener('pm-layer-toggle', (e) =>
            toggles.push((e as CustomEvent<{ name: string }>).detail.name),
        );
        const btn = [...el.shadowRoot.querySelectorAll<HTMLButtonElement>('.pm-layers button')][0]!;
        btn.click();
        expect(toggles).to.deep.equal(['roads']);
        toggle.click();
        await elementUpdated(el);
        expect(layers.getBoundingClientRect().width).to.equal(0);
        el.style.width = '900px';
        await waitUntil(() => toggle.clientWidth === 0);
        expect(layers.getBoundingClientRect().width).to.be.greaterThan(0);
    });

    it('markers + overlays из config → geojson-источники на карте', async () => {
        const el = await mapEl({
            interactive: false,
            layers: { fetch: false },
            markers: [{ key: 'a', lngLat: [37.6, 55.75], color: '#22c55e' }],
            overlays: [{ name: 'zone', data: { type: 'Feature', geometry: ZONE, properties: {} } }],
        });
        const map = el.getMap()!;
        const markers = map.getSource('pm-markers') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
        expect(markers?.serialize().data?.features?.length, 'маркер в источнике').to.equal(1);
        expect(map.getLayer('pm-ov-zone-layer'), 'overlay line-слой').to.exist;
    });

    it('pm-click несёт lngLat и features под курсором', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: true } });
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-src-addresses') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'фичи загружены в источник',
            { timeout: 10_000 },
        );
        const clicks: Array<{ lngLat: [number, number]; features: unknown[] }> = [];
        el.addEventListener('pm-click', (e) =>
            clicks.push((e as CustomEvent<{ lngLat: [number, number]; features: unknown[] }>).detail),
        );
        const map = el.getMap()!;
        const pt = map.project([37.6, 55.75]);
        map.getCanvas().dispatchEvent(
            new MouseEvent('click', {
                clientX: pt.x,
                clientY: pt.y,
                bubbles: true,
                composed: true,
            }),
        );
        await aTimeout(50);
        expect(clicks.length, 'pm-click эмитнут').to.be.greaterThan(0);
        expect(clicks[0]!.lngLat[0]).to.be.closeTo(37.6, 0.05);
    });

    it('ховер по адресной фиче → подсветка контура здания pm-building-hl', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: true }, featureCards: { hover: true } });
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-src-addresses') as
                    | { serialize(): { data?: { features?: unknown[] } } }
                    | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'адресные фичи в источнике',
            { timeout: 10_000 },
        );
        const map = el.getMap()!;
        // Базовый 'buildings' в WTR-стиле отсутствует — добавляем боевым способом
        // (queryRenderedFeatures не отличает источник).
        map.addSource('test-buildings', {
            type: 'geojson',
            data: {
                type: 'FeatureCollection',
                features: [
                    {
                        type: 'Feature',
                        geometry: {
                            type: 'Polygon',
                            coordinates: [
                                [
                                    [37.59, 55.745],
                                    [37.61, 55.745],
                                    [37.61, 55.755],
                                    [37.59, 55.755],
                                    [37.59, 55.745],
                                ],
                            ],
                        },
                        properties: {},
                    },
                ],
            },
        } as never);
        map.addLayer({ id: 'buildings', type: 'fill', source: 'test-buildings' } as never);

        // queryRenderedFeatures работает только по уже отрисованным тайлам —
        // ждём фактическую отрисовку адресной точки и полигона здания.
        await waitUntil(
            () => {
                const pt = map.project([37.6, 55.75]);
                const addrHit = (el as unknown as {
                    _featuresAt(m: unknown, p: { x: number; y: number }): { layer: string }[];
                })._featuresAt(map, pt).some((f) => f.layer === 'addresses');
                const bldHit = map
                    .queryRenderedFeatures([pt.x, pt.y], { layers: ['buildings'] })
                    .some((f) => f.geometry.type === 'Polygon');
                return addrHit && bldHit;
            },
            'адресная фича и здание отрисованы',
            { timeout: 10_000 },
        );

        const canvas = map.getCanvas();
        const rect = canvas.getBoundingClientRect();
        const pt = map.project([37.6, 55.75]);
        canvas.dispatchEvent(
            new MouseEvent('mousemove', {
                clientX: rect.left + pt.x,
                clientY: rect.top + pt.y,
                bubbles: true,
                composed: true,
            }),
        );
        await aTimeout(80);
        const src = map.getSource('pm-building-hl') as
            | { serialize(): { data?: { features?: unknown[] } } }
            | undefined;
        const count = src?.serialize().data?.features?.length ?? 0;
        expect(count, 'контур здания в pm-building-hl').to.equal(1);
        expect(map.getLayer('pm-building-hl-fill'), 'fill-слой подсветки').to.exist;
        expect(map.getLayer('pm-building-hl-line'), 'line-слой подсветки').to.exist;

        canvas.dispatchEvent(
            new MouseEvent('mousemove', {
                clientX: rect.left + pt.x,
                clientY: rect.top + pt.y + 60,
                bubbles: true,
                composed: true,
            }),
        );
        await aTimeout(80);
        const countAfter = (map.getSource('pm-building-hl') as
            | { serialize(): { data?: { features?: unknown[] } } }
            | undefined)?.serialize().data?.features?.length;
        expect(countAfter, 'подсветка снята вне адресной фичи').to.equal(0);

        // Клик по адресной фиче — здание «вырастает» в 3D (pm-building-hl-3d).
        canvas.dispatchEvent(
            new MouseEvent('click', {
                clientX: rect.left + pt.x,
                clientY: rect.top + pt.y,
                bubbles: true,
                composed: true,
            }),
        );
        const pinned = () => (map.getSource('pm-building-hl-3d') as
            | { serialize(): { data?: { features?: { properties?: { h?: number } }[] } } }
            | undefined)?.serialize().data?.features?.[0];
        await waitUntil(() => (pinned()?.properties?.h ?? 0) > 10, 'экструзия выросла', { timeout: 5_000 });
        expect(pinned(), 'здание закреплено в pm-building-hl-3d').to.exist;
        expect(map.getLayer('pm-building-hl-3d'), 'fill-extrusion слой').to.exist;
        // Экструзия реально нарисована — фича видна queryRenderedFeatures на слое.
        await waitUntil(
            () =>
                map.queryRenderedFeatures([pt.x, pt.y], { layers: ['pm-building-hl-3d'] }).length > 0,
            '3D-здание отрендерено в вьюпорте',
            { timeout: 5_000 },
        );
    });

    it('адресные фичи — Яндекс-стиль: label-слой номеров домов', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: true } });
        await waitUntil(
            () => el.getMap()?.getLayer('pm-lyr-addresses-label'),
            'label-слой адресов создан',
            { timeout: 10_000 },
        );
        const map = el.getMap()!;
        const lyr = map.getLayer('pm-lyr-addresses-label') as { type?: string } | undefined;
        expect(lyr?.type).to.equal('symbol');
        expect(map.getPaintProperty('pm-lyr-addresses-label', 'text-halo-width'), 'halo').to.be.greaterThan(0);
        // Label только у адресов — остальные слои без подписей.
        expect(map.getLayer('pm-lyr-roads-label')).to.not.exist;
        expect(map.getLayer('pm-lyr-regions-label')).to.not.exist;
    });

    it('клик по фиче → читаемая .pm-card с заголовком и координатами', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: true } });
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-src-addresses') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'фичи загружены в источник',
            { timeout: 10_000 },
        );
        const map = el.getMap()!;
        // featureCards.click включён по умолчанию: клик по фиче адресов.
        // queryRenderedFeatures — поллинг: слой рисуется кадром после setData.
        const pt = map.project([37.6, 55.75]);
        await waitUntil(
            () =>
                (
                    map as unknown as {
                        queryRenderedFeatures(p: [number, number]): unknown[];
                    }
                ).queryRenderedFeatures([pt.x, pt.y]).length > 0,
            'фича отрисована в точке клика',
            { timeout: 10_000 },
        );
        const clicks: Array<{ features: unknown[] }> = [];
        el.addEventListener('pm-click', (e) =>
            clicks.push((e as CustomEvent<{ features: unknown[] }>).detail),
        );
        const rect = map.getCanvas().getBoundingClientRect();
        map.getCanvas().dispatchEvent(
            new MouseEvent('click', {
                clientX: rect.x + pt.x,
                clientY: rect.y + pt.y,
                bubbles: true,
                composed: true,
            }),
        );
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-card-popup .pm-card') !== null,
            'карточка фичи открыта',
            { timeout: 10_000 },
        );
        const card = el.shadowRoot.querySelector<HTMLElement>('.pm-card-popup .pm-card')!;
        expect(card.querySelector('.pm-card-kind')!.textContent).to.include('Адрес');
        expect(card.querySelector('.pm-card-title')!.textContent).to.include('Тверская');
        expect(card.querySelector('.pm-card-coords')!.textContent!.trim()).to.not.equal('');
        await ensureTokensLoaded();
        document.documentElement.dataset.theme = 'light';
        // Регрессия «белый текст на белом»: вычисленный цвет тёмный.
        const rgb = getComputedStyle(card).color.match(/\d+/g)!.map(Number);
        const lum = (0.2126 * rgb[0]! + 0.7152 * rgb[1]! + 0.0722 * rgb[2]!) / 255;
        expect(lum, 'текст карточки тёмный').to.be.lessThan(0.45);
        const popup = qs(el.shadowRoot, '.pm-card-popup .maplibregl-popup-content');
        const lightBackground = getComputedStyle(popup).backgroundColor;
        document.documentElement.dataset.theme = 'dark';
        const darkBackground = getComputedStyle(popup).backgroundColor;
        expect(darkBackground).not.to.equal(lightBackground);
        expect(darkBackground).to.equal('rgb(35, 37, 43)');
        expect(getComputedStyle(card).color).to.equal('rgb(245, 246, 252)');
    });

    it('rich-карточка: фото + рейтинг + часы + действия, «Маршрут» ставит точку B', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: true },
            route: { build: true, mode: 'car' },
        });
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-src-addresses') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) >= 2;
            },
            'фичи загружены в источник',
            { timeout: 10_000 },
        );
        const map = el.getMap()!;
        const pt = map.project([37.62, 55.755]);
        await waitUntil(
            () =>
                (
                    map as unknown as {
                        queryRenderedFeatures(p: [number, number]): unknown[];
                    }
                ).queryRenderedFeatures([pt.x, pt.y]).length > 0,
            'rich-фича отрисована в точке клика',
            { timeout: 10_000 },
        );
        const rect = map.getCanvas().getBoundingClientRect();
        map.getCanvas().dispatchEvent(
            new MouseEvent('click', {
                clientX: rect.x + pt.x,
                clientY: rect.y + pt.y,
                bubbles: true,
                composed: true,
            }),
        );
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-card-popup .pm-card') !== null,
            'карточка открыта',
            { timeout: 10_000 },
        );
        const card = el.shadowRoot.querySelector<HTMLElement>('.pm-card-popup .pm-card')!;
        // Яндекс-стиль: hero-фото, звёзды с рейтингом, статус, действия.
        const hero = card.querySelector<HTMLImageElement>('.pm-card-hero');
        expect(hero, 'hero-фото').to.exist;
        expect(hero!.src).to.include('circle.svg');
        expect(card.querySelector('.pm-card-rating-v')!.textContent).to.equal('4.6');
        expect(card.querySelector<HTMLElement>('.pm-card-stars-fill')!.style.width).to.equal('92%');
        expect(card.querySelector('.pm-card-sub')!.textContent).to.include('Открыто до 22:00');
        const site = card.querySelector<HTMLAnchorElement>('.pm-card-act[href^="https:"]');
        expect(site, 'кнопка сайта').to.exist;
        expect(site!.rel).to.include('noopener');
        const tel = card.querySelector<HTMLAnchorElement>('.pm-card-act[href^="tel:"]');
        expect(tel, 'кнопка звонка').to.exist;
        expect(tel!.href).to.include('+74951234567');
        // «Маршрут» — точка клика становится пунктом назначения маршрута.
        const routeBtn = card.querySelector<HTMLButtonElement>('[data-pm-action="route-here"]');
        expect(routeBtn, 'кнопка «Маршрут»').to.exist;
        routeBtn!.click();
        await waitUntil(
            () =>
                el._routeBuildPts.some(
                    (p) => Math.abs(p[0] - 37.62) < 0.001 && Math.abs(p[1] - 55.755) < 0.001,
                ),
            'точка назначения из карточки в маршруте',
            { timeout: 10_000 },
        );
    });

    it('до готовности — loading-оверлей со спиннером', async () => {
        const el = await fixture<MapEl>(html`<platform-map .config=${{ interactive: true }}></platform-map>`);
        await elementUpdated(el);
        const loading = el.shadowRoot.querySelector('.pm-loading');
        if (el._ready) {
            expect(loading, 'ready → оверлея нет').to.equal(null);
        } else {
            expect(loading, 'loading-оверлей').to.exist;
        }
    });
});
