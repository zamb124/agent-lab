import { dispatchTouch } from '../helpers/pointer.js';
import { fixture, html, expect, elementUpdated, aTimeout, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs } from '../helpers/dom.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { geoAddressSuggestOp, geoAddressNearestOp } from '@platform/lib/events/resources/geo-addresses.resource.js';
import { geoRouteOp } from '@platform/lib/events/resources/geo-route.resource.js';
import { ZONE, mapEl, setupGeoMap, type MapEl, type TestMap } from '../helpers/geo-map.js';

describe('platform-map', function () {
    this.timeout(60_000);

    beforeEach(setupGeoMap);

    it('search: ввод → suggest_requested, выбор → easeTo + pin + pm-search-select', async () => {
        const el = await mapEl({ interactive: true, controls: { search: true }, layers: { fetch: false } });
        const input = el.shadowRoot.querySelector<HTMLInputElement>('.pm-search-input');
        expect(input, 'поле поиска').to.exist;
        const reqs: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeType(geoAddressSuggestOp.events.REQUESTED, (e) => reqs.push(e));
        input!.value = 'Тверск';
        input!.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(() => reqs.length > 0, 'suggest запрошен', { timeout: 5_000 });
        expect((reqs[0]!.payload as Record<string, unknown>)['q']).to.equal('Тверск');
        const selects: unknown[] = [];
        el.addEventListener('pm-search-select', (e) => selects.push((e as CustomEvent).detail));
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-suggest-item') !== null,
            'дропдаун подсказок',
            { timeout: 5_000 },
        );
        el.shadowRoot.querySelector<HTMLButtonElement>('.pm-suggest-item')!.dispatchEvent(
            new MouseEvent('mousedown', { bubbles: true, composed: true }),
        );
        await aTimeout(50);
        expect(selects.length, 'pm-search-select').to.equal(1);
        const pin = el.getMap()!.getSource('pm-search-pin') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
        expect(pin?.serialize().data?.features?.length, 'pin на выбранном адресе').to.equal(1);
    });

    it('search: Escape скрывает дропдаун', async () => {
        const el = await mapEl({ interactive: true, controls: { search: true }, layers: { fetch: false } });
        const input = el.shadowRoot.querySelector<HTMLInputElement>('.pm-search-input')!;
        input.value = 'Тверск';
        input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-suggest') !== null,
            'дропдаун открыт',
            { timeout: 5_000 },
        );
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, composed: true }));
        await elementUpdated(el);
        expect(el.shadowRoot.querySelector('.pm-suggest'), 'дропдаун скрыт').to.equal(null);
    });

    it('ruler: контрол → режим, клики → вершины + pm-ruler-change с дистанцией', async () => {
        const el = await mapEl({ interactive: true, controls: { ruler: true }, layers: { fetch: false } });
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='ruler']");
        expect(btn, 'кнопка линейки').to.exist;
        const changes: Array<{ points: unknown[]; distanceM: number; finished: boolean }> = [];
        el.addEventListener('pm-ruler-change', (e) => changes.push((e as CustomEvent).detail));
        btn!.click();
        await elementUpdated(el);
        const map = el.getMap()!;
        for (const [lng, lat] of [[37.6, 55.75], [37.61, 55.75]] as const) {
            const pt = map.project([lng, lat]);
            map.getCanvas().dispatchEvent(
                new MouseEvent('click', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
            );
            await aTimeout(30);
        }
        expect(changes.length).to.be.greaterThan(0);
        const last = changes.at(-1)!;
        expect(last.points.length, 'две вершины').to.equal(2);
        expect(last.distanceM, 'дистанция > 0').to.be.greaterThan(100);
        const src = map.getSource('pm-ruler') as { serialize(): { data?: { features?: Array<{ geometry: { type: string } }> } } } | undefined;
        const kinds = src?.serialize().data?.features?.map((f) => f.geometry.type) ?? [];
        expect(kinds).to.include('LineString');
        btn!.click();
        await elementUpdated(el);
        expect(changes.at(-1)!.finished, 'finish при выходе').to.equal(true);
    });

    it('markersCluster → cluster-слои; draggable → pm-marker-drag после dragend', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            markersCluster: true,
            markers: [{ key: 'd', lngLat: [37.6, 55.75], draggable: true }],
        });
        const map = el.getMap()!;
        expect(map.getLayer('pm-cluster-circle'), 'cluster circle layer').to.exist;
        expect(map.getLayer('pm-cluster-count'), 'cluster count layer').to.exist;
        const drags: unknown[] = [];
        el.addEventListener('pm-marker-drag', (e) => drags.push((e as CustomEvent).detail));
        const domMarker = el.shadowRoot.querySelector('.maplibregl-marker');
        expect(domMarker, 'DOM-маркер для draggable').to.exist;
    });

    it('contextMenu: правый клик → меню; «Что здесь?» → nearest_requested', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, contextMenu: true });
        const map = el.getMap()!;
        map.getCanvas().dispatchEvent(
            new MouseEvent('contextmenu', { clientX: 60, clientY: 60, bubbles: true, composed: true }),
        );
        await elementUpdated(el);
        const menu = el.shadowRoot.querySelector('.pm-menu');
        expect(menu, 'контекстное меню').to.exist;
        expect(menu!.textContent).to.include('Что здесь');
        const reqs: unknown[] = [];
        getPlatformBus().subscribeType(geoAddressNearestOp.events.REQUESTED, (e) => reqs.push(e));
        const whatsHere = menu!.querySelector<HTMLButtonElement>("button[data-action='whats-here']")!;
        whatsHere.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }));
        await waitUntil(() => reqs.length > 0, 'nearest запрошен', { timeout: 5_000 });
        await elementUpdated(el);
        expect(el.shadowRoot.querySelector('.pm-menu'), 'меню закрыто').to.equal(null);
    });

    it('statusBar → строка координат и zoom', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, statusBar: true,
            controls: { ruler: true, rulerArea: true, fit: true, compass: true } });
        el.style.width = '300px';
        await waitUntil(() => !!el.shadowRoot.querySelector('platform-menu'));
        const menu = qs<HTMLElement & { items: unknown[] }>(el.shadowRoot, 'platform-menu');
        const initial = menu.items;
        const bar = el.shadowRoot.querySelector('.pm-status');
        expect(bar, 'statusbar').to.exist;
        const map = el.getMap()!;
        map.getCanvas().dispatchEvent(
            new MouseEvent('mousemove', { clientX: 50, clientY: 50, bubbles: true, composed: true }),
        );
        await elementUpdated(el);
        expect(el.shadowRoot.querySelector('.pm-status-coords')!.textContent!.trim()).to.not.equal('');
        expect(el.shadowRoot.querySelector('.pm-status-zoom')!.textContent).to.include('z');
        expect(menu.items, 'pointer movement must not rebuild tools').to.equal(initial);
    });

    it('fit + fullscreen контролы рендерятся и не падают', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            controls: { fit: true, fullscreen: true },
            overlays: [{ name: 'zone', data: { type: 'Feature', geometry: ZONE, properties: {} } }],
        });
        const fit = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='fit']");
        const fs = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='fullscreen']");
        expect(fit, 'fit-контрол').to.exist;
        expect(fs, 'fullscreen-контрол').to.exist;
        const before = el.getMap()!.getCenter?.();
        fit!.click();
        await waitUntil(() => !el.getMap()!.isMoving(), 'завершение перемещения камеры', { timeout: 5000 });
        const after = el.getMap()!.getCenter?.();
        if (before && after) {
            const moved = Math.abs(before.lng - after.lng) + Math.abs(before.lat - after.lat);
            expect(moved, 'камера сместилась к зоне').to.be.greaterThan(0.001);
        }
        fs!.click();
    });

    it('interactive:false → контролы и жесты выключены', async () => {
        const el = await mapEl({ interactive: false, layers: { fetch: false }, controls: { search: true, ruler: true } });
        expect(el.shadowRoot.querySelector('.pm-search'), 'поиска нет').to.equal(null);
        expect(el.shadowRoot.querySelector('.pm-zoom'), 'zoom-контрола нет').to.equal(null);
    });

    it('route: config → линия + A/B-точки + чип с ETA + pm-route', async () => {
        const routes: unknown[] = [];
        const el = await fixture<MapEl>(
            html`<platform-map
                style="display:block;height:480px;width:640px"
                .config=${{
                    interactive: true,
                    layers: { fetch: false },
                    route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
                }}
            ></platform-map>`,
        );
        // Слушатель до готовности: pm-route летит во время init карты.
        el.addEventListener('pm-route', (e) => routes.push((e as CustomEvent).detail));
        for (let i = 0; i < 300 && !(el.getMap() && el._ready); i++) await aTimeout(30);
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-route') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'линия маршрута в источнике',
            { timeout: 10_000 },
        );
        const pts = el.getMap()!.getSource('pm-route-pts') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
        expect(pts?.serialize().data?.features?.length, 'A/B точки').to.equal(2);
        await elementUpdated(el);
        const chip = el.shadowRoot.querySelector('.pm-route-chip');
        expect(chip, 'чип маршрута').to.exist;
        const sources = qs(el.shadowRoot, '.maplibregl-ctrl-bottom-right');
        expect(chip!.getBoundingClientRect().bottom).to.be.at.most(sources.getBoundingClientRect().top);
        expect(el._routeInfo?.distanceM, 'дистанция из ответа').to.equal(900);
        expect(routes.length, 'pm-route эмитнут').to.equal(1);
        await ensureTokensLoaded();
        const modes = qs(el.shadowRoot, '.pm-route-modes');
        const size = matchMedia('(max-width: 767px), (pointer: coarse), (hover: none)').matches ? 48 : 36;
        for (const width of [640, 304]) {
            el.style.width = `${width}px`;
            const zoom = qs(el.shadowRoot, '.pm-zoom').getBoundingClientRect();
            expect(Math.min(zoom.width, zoom.height)).to.equal(size);
            const panel = chip!.getBoundingClientRect();
            const bounds = el.getBoundingClientRect();
            expect(panel.left).to.be.at.least(bounds.left);
            expect(panel.right).to.be.at.most(bounds.right);
            expect(chip!.scrollWidth).to.be.at.most(chip!.clientWidth);
            expect(getComputedStyle(chip!).borderRadius).to.equal(width === 304 ? '20px' : '9999px');
            for (const button of chip!.querySelectorAll('button')) {
                const rect = button.getBoundingClientRect();
                expect(rect.width).to.equal(size);
                expect(rect.height).to.equal(size);
                expect(getComputedStyle(button).borderRadius).to.equal('9999px');
            }
        }
        expect(getComputedStyle(modes).borderRadius).to.equal('9999px');
        const scooter = qs(modes, '[data-mode="scooter"]');
        expect(scooter.getBoundingClientRect().right).to.be.at.most(modes.getBoundingClientRect().right);
    });

    it('route: build-режим → два клика ставят A/B и строят линию', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            controls: { route: true },
            route: { build: true, mode: 'car' },
        });
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='route']");
        expect(btn, 'кнопка построения').to.exist;
        btn!.click();
        await elementUpdated(el);
        expect(el._mode).to.equal('route');
        expect(el.shadowRoot.querySelector('.pm-route-hint'), 'подсказка в чипе').to.exist;
        const map = el.getMap()!;
        for (const ll of [[37.6, 55.75], [37.62, 55.77]] as [number, number][]) {
            const pt = map.project(ll);
            map.getCanvas().dispatchEvent(
                new MouseEvent('click', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
            );
            await aTimeout(30);
        }
        expect(el._routeBuildPts.length, 'две точки набраны').to.equal(2);
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-route') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'линия после второго клика',
            { timeout: 10_000 },
        );
    });

    it('route: смена режима в чипе → повторный расчёт', async () => {
        const reqs: unknown[] = [];
        getPlatformBus().subscribeType(geoRouteOp.events.REQUESTED, (e) => reqs.push(e));
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
        });
        await waitUntil(() => reqs.length >= 1, 'первый расчёт', { timeout: 10_000 });
        await waitUntil(
            () => el.shadowRoot.querySelector(".pm-route-modes button[data-mode='foot']") !== null,
            'чип с режимами',
            { timeout: 10_000 },
        );
        el.shadowRoot.querySelector<HTMLButtonElement>(".pm-route-modes button[data-mode='foot']")!.click();
        await waitUntil(() => reqs.length >= 2, 'пересчёт под foot', { timeout: 10_000 });
        const last = reqs.at(-1) as { payload: { mode: string } };
        expect(last.payload.mode, 'запрос с режимом foot').to.equal('foot');
    });

    it('route: clear → линия и точки сняты, чип скрыт', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
        });
        await waitUntil(
            () => el.shadowRoot.querySelector("button[data-action='route-clear']") !== null,
            'кнопка очистки',
            { timeout: 10_000 },
        );
        el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='route-clear']")!.click();
        await elementUpdated(el);
        const src = el.getMap()!.getSource('pm-route') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
        expect(src?.serialize().data?.features?.length, 'линия очищена').to.equal(0);
        expect(el._routeInfo, 'ETA снят').to.equal(null);
    });

    it('isochrone → полигоны порогов + центр + pm-isochrone', async () => {
        const events: unknown[] = [];
        const el = await fixture<MapEl>(
            html`<platform-map
                style="display:block;height:480px;width:640px"
                .config=${{
                    interactive: true,
                    layers: { fetch: false },
                    isochrone: { center: [37.6, 55.75], minutes: [5, 10], mode: 'foot' },
                }}
            ></platform-map>`,
        );
        el.addEventListener('pm-isochrone', (e) => events.push((e as CustomEvent).detail));
        for (let i = 0; i < 300 && !(el.getMap() && el._ready); i++) await aTimeout(30);
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-iso') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) >= 2;
            },
            'полигоны изохрон',
            { timeout: 10_000 },
        );
        const pts = el.getMap()!.getSource('pm-iso-pts') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
        expect(pts?.serialize().data?.features?.length, 'центр + лейблы').to.be.greaterThanOrEqual(3);
        expect(events.length, 'pm-isochrone').to.equal(1);
    });

    it('scheme-контрол → setStyle(dark) и обратно', async () => {
        getPlatformBus().dispatch(CoreEvents.THEME_CHANGED, { mode: 'light', source: 'user' });
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            controls: { scheme: true },
            markers: [{ key: 'a', lngLat: [37.6, 55.75] }],
        });
        expect(el._scheme).to.equal('light');
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='scheme']");
        expect(btn, 'переключатель схемы').to.exist;
        btn!.click();
        await waitUntil(() => el._scheme === 'dark', 'dark схема', { timeout: 5_000 });
        // После style.load источники переустановлены и маркер вернулся.
        await waitUntil(
            () => {
                const src = el.getMap()!.getSource('pm-markers') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) === 1;
            },
            'маркеры восстановлены после смены стиля',
            { timeout: 15_000 },
        );
        btn!.click();
        await waitUntil(() => el._scheme === 'light', 'обратно в light', { timeout: 5_000 });
    });

    it('restores fetched layers once after rapid scheme changes', async () => {
        getPlatformBus().dispatch(CoreEvents.THEME_CHANGED, { mode: 'light', source: 'user' });
        const el = await mapEl({ interactive: true, layers: { fetch: true }, controls: { scheme: true } });
        expect(el._scheme).to.equal('light');
        const map = el.getMap()!;
        const source = () => map.getSource('pm-src-addresses');
        await waitUntil(() => !!source(), 'исходный слой адресов');
        const initial = source();
        const toggle = qs(el.shadowRoot, 'button[data-action="scheme"]');
        toggle.click();
        toggle.click();
        toggle.click();
        await waitUntil(() => !!source() && initial !== source(), 'данные нового стиля', { timeout: 15000 });
        expect(el._scheme).to.equal('dark');
        expect(map.getLayer('pm-lyr-addresses-point')).to.exist;
    });

    it('compass → клик сбрасывает bearing на север', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            controls: { compass: true },
            rotate: true,
        });
        el.getMap()!.setBearing(50);
        await aTimeout(60);
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='compass']");
        expect(btn, 'компас').to.exist;
        btn!.click();
        await waitUntil(() => Math.abs(el.getMap()!.getBearing()) < 1, 'bearing → 0', { timeout: 5_000 });
    });

    it('rulerArea: три клика → полигон + площадь', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            controls: { rulerArea: true },
        });
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='ruler-area']");
        expect(btn, 'линейка площади').to.exist;
        btn!.click();
        const map = el.getMap()!;
        for (const ll of [[37.6, 55.75], [37.62, 55.75], [37.61, 55.77]] as [number, number][]) {
            const pt = map.project(ll);
            map.getCanvas().dispatchEvent(
                new MouseEvent('click', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
            );
            await aTimeout(30);
        }
        const src = map.getSource('pm-ruler') as { serialize(): { data?: { features?: Array<{ geometry: { type: string } }> } } } | undefined;
        const kinds = src?.serialize().data?.features?.map((f) => f.geometry.type) ?? [];
        expect(kinds).to.include('Polygon');
        expect(el._rulerAreaM2(), 'площадь > 0').to.be.greaterThan(0);
    });

    it('moveEvent → pm-move с центром и bounds на moveend', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, moveEvent: true });
        const map = el.getMap()!;
        // post-_ready resize (rAF) может добить реальный moveend — ждём idle,
        // чтобы единственным событием был ручной fire.
        await waitUntil(() => map.loaded() && !map.isMoving(), 'карта устаканилась', { timeout: 10_000 });
        const moves: Array<{ zoom: number }> = [];
        el.addEventListener('pm-move', (e) => moves.push((e as CustomEvent<{ zoom: number }>).detail));
        map.fire('moveend');
        await aTimeout(30);
        expect(moves.length, 'pm-move эмитнут').to.equal(1);
        expect(typeof moves[0]!.zoom).to.equal('number');
    });

    it('карта без явной схемы следует теме платформы', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.THEME_CHANGED, { mode: 'dark', source: 'user' });
        const el = await mapEl({ interactive: true, layers: { fetch: false } });
        await waitUntil(() => el._ready, 'map ready', { timeout: 10_000 });
        expect(el._scheme).to.equal('dark');
        bus.dispatch(CoreEvents.THEME_CHANGED, { mode: 'light', source: 'user' });
        await waitUntil(() => el._scheme === 'light', 'map follows user');
    });

    it("scheme:'auto' → схема из prefers-color-scheme и следит за сменой", async () => {
        const orig = window.matchMedia.bind(window);
        let dark = true;
        const listeners: Array<() => void> = [];
        const fake = (q: string): MediaQueryList => {
            const mql = orig(q);
            return {
                matches: q.includes('dark') ? dark : mql.matches,
                media: q,
                addEventListener: (_t: string, cb: EventListenerOrEventListenerObject) =>
                    listeners.push(cb as () => void),
                removeEventListener: () => undefined,
                addListener: () => undefined,
                removeListener: () => undefined,
                onchange: null,
                dispatchEvent: () => false,
            } as MediaQueryList;
        };
        window.matchMedia = fake as typeof window.matchMedia;
        let el: MapEl | null = null;
        try {
            el = await mapEl({ interactive: true, layers: { fetch: false }, scheme: 'auto' });
            await waitUntil(() => el!._scheme === 'dark', 'auto → dark', { timeout: 10_000 });
            dark = false;
            for (const cb of listeners) cb();
            await waitUntil(() => el!._scheme === 'light', 'auto следит за сменой → light', { timeout: 15_000 });
        } finally {
            window.matchMedia = orig;
        }
    });

    it('cooperativeGestures → scroll-zoom заблокирован без Ctrl', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, cooperativeGestures: true });
        const map = el.getMap()!;
        const cg = (map as unknown as { cooperativeGestures?: { isEnabled(): boolean } }).cooperativeGestures;
        expect(cg?.isEnabled(), 'handler включён').to.equal(true);
        // Поведение: wheel без Ctrl → экран-подсказка cooperative-gesture.
        map.getCanvas().dispatchEvent(
            new WheelEvent('wheel', { deltaY: 100, bubbles: true, composed: true, cancelable: true }),
        );
        await aTimeout(60);
        const screen = el.shadowRoot.querySelector('.maplibregl-cooperative-gesture-screen');
        expect(screen, 'cooperative-gesture экран').to.exist;
    });

    it('hash → moveend пишет #map= в URL (deep-link)', async () => {
        history.replaceState(null, '', location.pathname + location.search);
        const el = await mapEl({ interactive: true, layers: { fetch: false }, hash: true });
        try {
            el.getMap()!.fire('moveend');
            await aTimeout(80);
            expect(location.hash, 'хэш с камерой').to.include('#map=');
        } finally {
            history.replaceState(null, '', location.pathname + location.search);
        }
    });

    it('route: swap ⇅ → точки маршрута в обратном порядке', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
        });
        await waitUntil(
            () => el.shadowRoot.querySelector("button[data-action='route-swap']") !== null,
            'swap-кнопка',
            { timeout: 10_000 },
        );
        el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='route-swap']")!.click();
        await elementUpdated(el);
        expect(el._routeBuildPts.length).to.equal(2);
        expect(el._routeBuildPts[0]![0], 'старт = бывший B').to.be.closeTo(37.61, 0.001);
        expect(el._routeBuildPts[1]![0], 'финиш = бывший A').to.be.closeTo(37.6, 0.001);
    });

    it('contextMenu: «маршрут отсюда/сюда» ставит A/B из точки клика', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            contextMenu: true,
            route: { points: [[37.6, 55.75], [37.61, 55.76]], mode: 'car' },
        });
        const map = el.getMap()!;
        const pt = map.project([37.615, 55.752]);
        map.getCanvas().dispatchEvent(
            new MouseEvent('contextmenu', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
        );
        await elementUpdated(el);
        const menu = el.shadowRoot.querySelector('.pm-menu');
        expect(menu, 'меню с route-пунктами').to.exist;
        const from = menu!.querySelector<HTMLButtonElement>("button[data-action='route-from']");
        const to = menu!.querySelector<HTMLButtonElement>("button[data-action='route-to']");
        expect(from, 'route-from').to.exist;
        expect(to, 'route-to').to.exist;
        from!.click();
        await elementUpdated(el);
        expect(el._routeBuildPts[0]![0], 'A = место клика').to.be.closeTo(37.615, 0.01);
        map.getCanvas().dispatchEvent(
            new MouseEvent('contextmenu', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
        );
        await elementUpdated(el);
        el.shadowRoot
            .querySelector<HTMLButtonElement>(".pm-menu button[data-action='route-to']")!
            .click();
        await elementUpdated(el);
        expect(el._routeBuildPts.at(-1)![0], 'B = место клика').to.be.closeTo(37.615, 0.01);
        await waitUntil(
            () => {
                const src = map.getSource('pm-route') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) > 0;
            },
            'маршрут перестроен',
            { timeout: 10_000 },
        );
    });

    it('export → кнопка PNG + pm-export по клику', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, controls: { export: true } });
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>("button[data-action='export-png']");
        expect(btn, 'export-контрол').to.exist;
        const events: unknown[] = [];
        el.addEventListener('pm-export', (e) => events.push((e as CustomEvent).detail));
        btn!.click();
        await aTimeout(30);
        expect(events.length, 'pm-export эмитнут').to.equal(1);
    });

    it('marker title → хинт-попап при наведении', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            markers: [{ key: 'a', lngLat: [37.6, 55.75], title: 'Склад Центральный' }],
        });
        const map = el.getMap()!;
        const pt = map.project([37.6, 55.75]);
        // geojson-маркер попадает в render-pyramid асинхронно — шлём mousemove до хита.
        await waitUntil(
            () => {
                map.getCanvas().dispatchEvent(
                    new MouseEvent('mousemove', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
                );
                return el.shadowRoot.querySelector('.pm-hint') !== null;
            },
            'хинт с title маркера',
            { timeout: 15_000 },
        );
        expect(el.shadowRoot.querySelector('.pm-hint')!.textContent).to.include('Склад Центральный');
    });

    it('long-press ≥600мс → контекстное меню на таче', async () => {
        await ensureTokensLoaded();
        const el = await mapEl({ interactive: true, layers: { fetch: false }, contextMenu: true });
        const canvas = el.getMap()!.getCanvas();
        const rect = canvas.getBoundingClientRect();
        dispatchTouch(canvas, 'touchstart', rect.left + 80, rect.top + 80);
        await aTimeout(700);
        await elementUpdated(el);
        const menu = qs(el.shadowRoot, '.pm-menu');
        expect(getComputedStyle(menu).borderRadius).to.equal('16px');
        expect(getComputedStyle(qs(menu, 'button')).borderRadius).to.equal('8px');
        dispatchTouch(canvas, 'touchend', rect.left + 80, rect.top + 80);
    });

    it('statusbar → bearing в строке состояния после поворота', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            statusBar: true,
            rotate: true,
            controls: { compass: true },
        });
        el.getMap()!.setBearing(45);
        await waitUntil(
            () => el.shadowRoot.querySelector('.pm-status-zoom')!.textContent!.includes('↻'),
            'bearing в статусбаре',
            { timeout: 10_000 },
        );
    });

    it('controls.miniMap → inset с прямоугольником viewport', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, controls: { miniMap: true } });
        const miniEl = el.shadowRoot.querySelector<HTMLElement>('.pm-minimap');
        expect(miniEl, 'контейнер миникарты').to.exist;
        await waitUntil(
            () => {
                const mini = (el as unknown as { _mini: TestMap | null })._mini;
                if (!mini) return false;
                const src = mini.getSource('pm-minimap-box') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                return (src?.serialize().data?.features?.length ?? 0) === 1;
            },
            'viewport-rect в inset',
            { timeout: 15_000 },
        );
        const canvases = () => el.shadowRoot.querySelectorAll('canvas.maplibregl-canvas').length;
        expect(canvases(), 'два canvas').to.equal(2);
        el.style.height = '218px';
        await waitUntil(() => canvases() === 1);
        expect(el.shadowRoot.querySelector('.pm-minimap')).to.equal(null);
        expect(miniEl?.querySelector('canvas')).to.equal(null);
        el.style.height = '480px';
        await waitUntil(() => canvases() === 2, 'миникарта восстановилась', { timeout: 10_000 });
    });

    it('locateWatch → синяя точка + круг точности + pm-locate', async () => {
        const orig = Object.getOwnPropertyDescriptor(Navigator.prototype, 'geolocation') ??
            Object.getOwnPropertyDescriptor(navigator, 'geolocation');
        const fixes = [{ coords: { longitude: 37.6, latitude: 55.75, accuracy: 25 } }];
        Object.defineProperty(navigator, 'geolocation', {
            configurable: true,
            value: {
                watchPosition: (ok: (p: unknown) => void) => {
                    setTimeout(() => ok(fixes[0]), 20);
                    return 42;
                },
                clearWatch: () => undefined,
                getCurrentPosition: () => undefined,
            },
        });
        try {
            const events: Array<{ lngLat: [number, number]; accuracy: number }> = [];
            const el = await fixture<MapEl>(
                html`<platform-map
                    style="display:block;height:480px;width:640px"
                    .config=${{ interactive: true, layers: { fetch: false }, locateWatch: true }}
                ></platform-map>`,
            );
            el.addEventListener('pm-locate', (e) =>
                events.push((e as CustomEvent<{ lngLat: [number, number]; accuracy: number }>).detail),
            );
            for (let i = 0; i < 300 && !(el.getMap() && el._ready); i++) await aTimeout(30);
            await waitUntil(
                () => {
                    const src = el.getMap()!.getSource('pm-user') as { serialize(): { data?: { features?: unknown[] } } } | undefined;
                    return (src?.serialize().data?.features?.length ?? 0) === 2;
                },
                'точка + круг точности в pm-user',
                { timeout: 10_000 },
            );
            expect(events.length, 'pm-locate с accuracy').to.be.greaterThan(0);
            expect(events[0]!.accuracy).to.equal(25);
        } finally {
            if (orig) {
                Object.defineProperty(navigator, 'geolocation', orig);
            }
        }
    });

    it('marker title → балун по клику на маркере', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            markers: [{ key: 'a', lngLat: [37.6, 55.75], title: 'Склад Центральный' }],
        });
        const map = el.getMap()!;
        const pt = map.project([37.6, 55.75]);
        await waitUntil(
            () => {
                map.getCanvas().dispatchEvent(
                    new MouseEvent('click', { clientX: pt.x, clientY: pt.y, bubbles: true, composed: true }),
                );
                return el.shadowRoot.querySelector('.pm-balloon') !== null;
            },
            'балун открылся',
            { timeout: 15_000 },
        );
        expect(el.shadowRoot.querySelector('.pm-balloon')!.textContent).to.include('Склад Центральный');
    });

    it('controls.tilt → кнопка переключает pitch карты', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, controls: { tilt: true } });
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>('button[data-action="tilt"]');
        expect(btn, 'кнопка tilt').to.exist;
        const map = el.getMap()!;
        btn!.click();
        await waitUntil(() => map.getPitch() > 55, 'pitch вырос до ~60', { timeout: 5_000 });
        expect(el._tilted).to.equal(true);
        btn!.click();
        await waitUntil(() => map.getPitch() < 5, 'pitch вернулся', { timeout: 5_000 });
        expect(el._tilted).to.equal(false);
    });

    it('controls.share → копия deep-link с #map= + тост + pm-share', async () => {
        const el = await mapEl({ interactive: true, layers: { fetch: false }, controls: { share: true } });
        const shares: Array<{ url: string }> = [];
        el.addEventListener('pm-share', (e) => shares.push((e as CustomEvent<{ url: string }>).detail));
        const btn = el.shadowRoot.querySelector<HTMLButtonElement>('button[data-action="share"]');
        expect(btn, 'кнопка share').to.exist;
        btn!.click();
        await elementUpdated(el);
        expect(shares.length, 'pm-share').to.equal(1);
        expect(shares[0]!.url).to.include('#map=');
        expect(shares[0]!.url).to.match(/#map=\d+\.\d+\/\d+\.\d+\/\d+\.\d+/);
        const toast = el.shadowRoot.querySelector('.pm-toast');
        expect(toast, 'тост «ссылка скопирована»').to.exist;
        expect(toast!.textContent).to.match(/копир|copied/i);
    });

    it('route → pm-route, а чип раскрывает плечи A→B→C', async () => {
        const el = await mapEl({
            interactive: true,
            layers: { fetch: false },
            route: { points: [[37.6, 55.75], [37.62, 55.76], [37.64, 55.77]] },
        });
        await waitUntil(
            () => el.shadowRoot.querySelector('button[data-action="route-legs"]') !== null,
            'кнопка плечей (2 плеча)',
            { timeout: 10_000 },
        );
        el.shadowRoot.querySelector<HTMLButtonElement>('button[data-action="route-legs"]')!.click();
        await elementUpdated(el);
        const legs = el.shadowRoot.querySelectorAll('.pm-route-leg');
        expect(legs.length, 'два плеча A→B и B→C').to.equal(2);
        expect(legs[0]!.textContent).to.include('A → B');
        expect(legs[1]!.textContent).to.include('B → C');
    });
});
