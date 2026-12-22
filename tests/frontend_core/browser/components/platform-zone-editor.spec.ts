import { fixture, html, expect, elementUpdated, aTimeout, waitUntil } from '../helpers/render.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { geoAddressSuggestOp, geoAddressesInZoneOp } from '@platform/lib/events/resources/geo-addresses.resource.js';
import '@platform/lib/modals/platform-zone-editor-modal.js';
import '@platform/lib/components/platform-modal-stack.js';
import { ZONE, setupGeoMap, type MapEl } from '../helpers/geo-map.js';

type ModalEl = HTMLElement & {
    shadowRoot: ShadowRoot;
    open: boolean;
    zone: unknown;
    address: string;
    onApply: ((zone: unknown) => void) | null;
    _zone: unknown;
    _valid: boolean;
    _drawing: boolean;
    _isFullscreen: boolean;
    close(): void;
};

describe('platform.zone_editor', function () {
    this.timeout(60_000);

    const TAG = 'platform-zone-editor-modal';

    beforeEach(setupGeoMap);

    async function openEditor(props: Record<string, unknown>): Promise<ModalEl> {
        await fixture<HTMLElement>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.zone_editor', props });
        const current = () => [...document.querySelectorAll<ModalEl>(TAG)].at(-1);
        await waitUntil(() => !!current(), 'platform.zone_editor не смонтирован', { timeout: 1500 });
        return current()!;
    }

    function innerMap(modal: ModalEl): MapEl {
        const el = modal.shadowRoot.querySelector<MapEl>('platform-map');
        expect(el, 'platform-map внутри модалки').to.exist;
        return el!;
    }

    async function editorReady(modal: ModalEl): Promise<MapEl> {
        const mapEl = innerMap(modal);
        await waitUntil(() => !!mapEl.getMap() && !!mapEl.getDraw(), 'terra-draw не инициализирован', { timeout: 6000 });
        return mapEl;
    }

    function ztool(modal: ModalEl, text: string): HTMLButtonElement {
        const found = [...modal.shadowRoot.querySelectorAll<HTMLButtonElement>('.ztool')].find((b) =>
            b.textContent!.includes(text),
        );
        expect(found, `кнопка «${text}»`).to.exist;
        return found!;
    }

    function applyBtn(modal: ModalEl): HTMLElement {
        const found = [...modal.shadowRoot.querySelectorAll<HTMLElement>('platform-button')].find((b) =>
            b.textContent!.includes('Применить'),
        );
        expect(found, 'кнопка «Применить»').to.exist;
        return found!;
    }

    async function clickMap(mapEl: MapEl, lng: number, lat: number): Promise<void> {
        const map = mapEl.getMap()!;
        const canvas = map.getCanvas();
        const rect = canvas.getBoundingClientRect();
        const point = map.project([lng, lat]);
        const init = {
            clientX: rect.left + point.x,
            clientY: rect.top + point.y,
            bubbles: true,
            composed: true,
            pointerId: 1,
            isPrimary: true,
            button: 0,
            buttons: 1,
        };
        canvas.dispatchEvent(new PointerEvent('pointerdown', init));
        canvas.dispatchEvent(new PointerEvent('pointerup', { ...init, buttons: 0 }));
        await aTimeout(30);
    }

    async function finishDraw(mapEl: MapEl): Promise<void> {
        mapEl.getMap()!.getCanvas().dispatchEvent(
            new KeyboardEvent('keyup', { key: 'Enter', bubbles: true, composed: true }),
        );
        await aTimeout(80);
    }

    it('смонтированная модалка видима: fixed + open + data-portal (стили PlatformModal)', async () => {
        const modal = await openEditor({ zone: null, address: '', onApply: null });
        await elementUpdated(modal);
        // Регрессия: потерянные PlatformModal.styles превращали модалку в невидимый
        // inline-элемент в конце body — open=true был, а на экране ничего не было.
        expect(modal.open, 'open=true').to.equal(true);
        expect(modal.parentNode, 'портал в body').to.equal(document.body);
        expect(modal.hasAttribute('data-portal'), 'data-portal').to.equal(true);
        const cs = getComputedStyle(modal);
        expect(cs.display, 'display:block').to.equal('block');
        expect(cs.position, 'position:fixed').to.equal('fixed');
    });

    it('открытие без зоны → карта + terra-draw, «Применить» отдаёт null', async () => {
        const applied: unknown[] = [];
        const modal = await openEditor({ zone: null, address: '', onApply: (z: unknown) => applied.push(z) });
        const mapEl = await editorReady(modal);
        await elementUpdated(modal);
        const links = [...mapEl.shadowRoot.querySelectorAll('link[rel="stylesheet"]')].map((l) =>
            (l as HTMLLinkElement).href,
        );
        expect(links.some((h) => h.includes('maplibre-gl.css')), 'maplibre css в shadow root').to.equal(true);
        expect(mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon').length).to.equal(0);
        applyBtn(modal).click();
        await aTimeout(30);
        expect(applied).to.deep.equal([null]);
    });

    it('существующая зона → полигон в terra-draw + метрики', async () => {
        const modal = await openEditor({ zone: ZONE, address: '', onApply: null });
        const mapEl = await editorReady(modal);
        await elementUpdated(modal);
        const polygons = mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon');
        expect(polygons.length, 'полигон в terra-draw').to.equal(1);
        expect(mapEl.getDraw()!.draw.getMode(), 'select-режим').to.equal('select');
        const stats = modal.shadowRoot.querySelector('.zstats');
        expect(stats, 'панель метрик').to.exist;
        expect(stats!.textContent).to.include('км²');
    });

    it('рисование: draw → 3 клика → Enter → полигон → «Применить» отдаёт GeoJSON', async () => {
        const applied: unknown[] = [];
        const modal = await openEditor({ zone: null, address: '', onApply: (z: unknown) => applied.push(z) });
        const mapEl = await editorReady(modal);
        ztool(modal, 'Рисовать зону').click();
        await elementUpdated(modal);
        expect(mapEl.getDraw()!.draw.getMode(), 'polygon-режим').to.equal('polygon');

        await clickMap(mapEl, 37.5, 55.7);
        await clickMap(mapEl, 37.7, 55.7);
        await clickMap(mapEl, 37.6, 55.8);
        await finishDraw(mapEl);

        const polygons = mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon');
        expect(polygons.length, 'полигон создан').to.equal(1);
        expect(mapEl.getDraw()!.draw.getMode(), 'select после finish').to.equal('select');

        applyBtn(modal).click();
        await aTimeout(30);
        expect(applied.length).to.equal(1);
        const zone = applied[0] as { type: string; coordinates: number[][][] };
        expect(zone.type).to.equal('Polygon');
        const ring = zone.coordinates[0]!;
        expect(ring[0]).to.deep.equal(ring[ring.length - 1]);
        expect(ring[0]![0]).to.be.closeTo(37.5, 0.01);
    });

    it('модалка открывается сразу в fullscreen', async () => {
        const modal = await openEditor({ zone: null, address: '', onApply: null });
        await elementUpdated(modal);
        expect(modal._isFullscreen, '_isFullscreen').to.equal(true);
        const inner = modal.shadowRoot.querySelector('.modal');
        expect(inner?.classList.contains('fullscreen'), '.modal.fullscreen').to.equal(true);
    });

    it('«Завершить» посреди рисования коммитит полигон, а не отменяет', async () => {
        // Прод-регрессия: setMode('select') посреди draw стирал зону.
        const modal = await openEditor({ zone: null, address: '', onApply: null });
        const mapEl = await editorReady(modal);
        ztool(modal, 'Рисовать зону').click();
        await elementUpdated(modal);
        await clickMap(mapEl, 37.5, 55.7);
        await clickMap(mapEl, 37.7, 55.7);
        await clickMap(mapEl, 37.6, 55.8);
        ztool(modal, 'Завершить').click();
        await waitUntil(
            () =>
                mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon').length === 1 &&
                mapEl.getDraw()!.draw.getMode() === 'select',
            'полигон закоммичен и режим select',
            { timeout: 10_000 },
        );
        expect(modal._drawing, '_drawing сброшен').to.equal(false);
        const ring = (
            mapEl.getDraw()!.draw.getSnapshot().find((f) => f.geometry.type === 'Polygon')!
                .geometry as { coordinates: number[][][] }
        ).coordinates[0]!;
        expect(ring[0], 'кольцо замкнуто').to.deep.equal(ring[ring.length - 1]);
    });

    it('mid-draw зона → in_zone запрос с замкнутым кольцом', async () => {
        // Прод-регрессия: незамкнутый ring → invalid_delivery_zone → «не удалось загрузить».
        const events: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeType(geoAddressesInZoneOp.events.REQUESTED, (e) => events.push(e));
        const modal = await openEditor({ zone: null, address: '', onApply: null });
        const mapEl = await editorReady(modal);
        ztool(modal, 'Рисовать зону').click();
        await clickMap(mapEl, 37.5, 55.7);
        await clickMap(mapEl, 37.7, 55.7);
        await clickMap(mapEl, 37.6, 55.8);
        // НЕ завершаем — зона в статусе «рисуется», кольцо в snapshot незамкнуто.
        await waitUntil(
            () => events.length > 0,
            'in_zone ушёл на живую mid-draw зону',
            { timeout: 10_000 },
        );
        const zone = (events.at(-1)!.payload as { zone: { type: string; coordinates: number[][][] } }).zone;
        expect(zone.type).to.equal('Polygon');
        const ring = zone.coordinates[0]!;
        expect(ring.length, 'минимум 4 точки').to.be.greaterThanOrEqual(4);
        expect(ring[0], 'кольцо замкнуто для backend').to.deep.equal(ring[ring.length - 1]);
    });

    it('address-hover → адресная точка вырастает на карте (pm-addr-hl)', async () => {
        const modal = await openEditor({ zone: ZONE, address: '', onApply: null });
        const mapEl = await editorReady(modal);
        const panel = mapEl.shadowRoot.querySelector('platform-zone-address-panel')!;
        panel.dispatchEvent(
            new CustomEvent('address-hover', {
                detail: { id: 1, lat: 55.75, lng: 37.6 },
                bubbles: true,
                composed: true,
            }),
        );
        await waitUntil(
            () => {
                const src = mapEl.getMap()!.getSource('pm-addr-hl') as
                    | { serialize(): { data?: { features?: unknown[] } } }
                    | undefined;
                return (src?.serialize().data?.features?.length ?? 0) === 1;
            },
            'подсветка точки адреса на карте',
            { timeout: 10_000 },
        );
        expect(mapEl.getMap()!.getLayer('pm-addr-hl-dot'), 'слой подсветки').to.exist;
        panel.dispatchEvent(
            new CustomEvent('address-hover', {
                detail: { id: null, lat: null, lng: null },
                bubbles: true,
                composed: true,
            }),
        );
        await waitUntil(
            () => {
                const src = mapEl.getMap()!.getSource('pm-addr-hl') as
                    | { serialize(): { data?: { features?: unknown[] } } }
                    | undefined;
                return (src?.serialize().data?.features?.length ?? 0) === 0;
            },
            'подсветка снята после ухода курсора',
            { timeout: 10_000 },
        );
    });

    it('«Очистить» удаляет полигон; «Применить» отдаёт null и закрывает', async () => {
        const applied: unknown[] = [];
        const modal = await openEditor({ zone: ZONE, address: '', onApply: (z: unknown) => applied.push(z) });
        const mapEl = await editorReady(modal);
        await elementUpdated(modal);
        expect(mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon').length).to.equal(1);

        ztool(modal, 'Очистить').click();
        await elementUpdated(modal);
        expect(mapEl.getDraw()!.draw.getSnapshot().filter((f) => f.geometry.type === 'Polygon').length).to.equal(0);

        const closes: unknown[] = [];
        getPlatformBus().subscribeType(CoreEvents.UI_MODAL_CLOSE, (e) => closes.push(e));
        applyBtn(modal).click();
        await aTimeout(30);
        expect(applied).to.deep.equal([null]);
        expect(closes.length, 'модалка закрыта').to.equal(1);
    });

    it('«К адресу» → geo/addresses_suggest с текстом адреса', async () => {
        const modal = await openEditor({ zone: ZONE, address: 'Москва, Тверская 1', onApply: null });
        await editorReady(modal);
        await elementUpdated(modal);
        const events: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeType(geoAddressSuggestOp.events.REQUESTED, (e) => events.push(e));
        ztool(modal, 'К адресу').click();
        await aTimeout(50);
        const req = events.find((e) => e.type === geoAddressSuggestOp.events.REQUESTED);
        expect(req, 'suggest запрошен').to.exist;
        expect((req!.payload as Record<string, unknown>)['q']).to.equal('Москва, Тверская 1');
    });

    it('панель адресов: зона → geo/addresses_in_zone с GeoJSON', async () => {
        const events: Array<{ type: string; payload: unknown }> = [];
        getPlatformBus().subscribeType(geoAddressesInZoneOp.events.REQUESTED, (e) => events.push(e));
        const modal = await openEditor({ zone: ZONE, address: '', onApply: null });
        await editorReady(modal);
        await waitUntil(
            () => events.length > 0,
            'in_zone запрошен для зоны',
            { timeout: 10_000 },
        );
        const req = events[0]!.payload as { zone: { type: string } };
        expect(req.zone.type).to.equal('Polygon');
        const panel = innerMap(modal).shadowRoot.querySelector('platform-zone-address-panel');
        expect(panel, 'панель адресов внутри platform-map').to.exist;
    });

    it('addressesPanel:false → панели нет', async () => {
        const modal = await openEditor({ zone: ZONE, address: '', onApply: null, addressesPanel: false });
        const mapEl = await editorReady(modal);
        await elementUpdated(modal);
        expect(mapEl.shadowRoot.querySelector('platform-zone-address-panel')).to.equal(null);
    });
});
