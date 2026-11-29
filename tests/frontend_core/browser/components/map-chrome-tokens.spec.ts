/**
 * Хром карты берёт текст, поверхность, границу и акцент из общих токенов.
 * Пока слои грузятся, видны поиск и вуаль загрузки.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import geoRu from '../../../../core/i18n/translations/ru/geo.json' with { type: 'json' };
import { geoAddressSuggestOp } from '@platform/lib/events/resources/geo-addresses.resource.js';
import '@platform/lib/components/platform-map.js';

const SHOT = '/tmp/map-chrome-loading.png';
const STATUS_SHOT = '/tmp/map-status-chip.png';
const VEIL_SHOT = '/tmp/map-overlay-loading.png';
const realRequest = platformWs.request;

function seedGeo(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, geo: geoRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'geo' },
        { source: 'system' },
    );
}

function isMapEl(el: HTMLElement): el is HTMLElement & {
    _error: 'style' | 'init' | null;
    updateComplete: Promise<boolean>;
} {
    return '_error' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function declared(root: HTMLElement, selector: string, prop: 'fontWeight' | 'fontSize'): string {
    for (const sheet of shadow(root).adoptedStyleSheets) {
        for (const rule of sheet.cssRules) {
            if (rule instanceof CSSStyleRule && rule.selectorText === selector && rule.style[prop] !== '') {
                return rule.style[prop];
            }
        }
    }
    throw new Error(`${prop} rule ${selector} required`);
}

function sheetText(root: HTMLElement): string {
    let text = '';
    for (const sheet of shadow(root).adoptedStyleSheets) {
        for (const rule of sheet.cssRules) text += rule.cssText;
    }
    if (text === '') throw new Error('map styles required');
    return text;
}

describe('map chrome tokens', function () {
    this.timeout(60_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [geoAddressSuggestOp] });
        setDefaultI18nNamespace('geo');
        seedGeo();
        platformWs.request = (opts) => {
            if (opts.type === 'geo/addresses/suggest_requested') {
                return Promise.resolve({ items: [] });
            }
            throw new Error(`unexpected geo request ${opts.type}`);
        };
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 760 });
        document.documentElement.setAttribute('data-theme', 'light');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('поиск и вуаль загрузки красятся общими токенами', async () => {
        await fixture<TestEl>(html`
            <span id="ink" style="display:none;color:var(--text-primary);"></span>
            <span id="muted" style="display:none;color:var(--text-secondary);"></span>
            <span id="line" style="display:none;border-top:1px solid var(--border-default);"></span>
            <span id="accent" style="display:none;color:var(--accent);"></span>
            <span id="radius" style="display:none;border-radius:var(--radius-md);"></span>
            <span id="type" style="display:none;font-size:var(--text-sm);"></span>
            <span id="shadow" style="display:none;box-shadow:var(--glass-shadow-subtle);"></span>
            <span id="inset" style="display:none;margin-top:var(--space-3);"></span>
            <span id="ctrl" style="display:none;width:var(--platform-button-icon-size, 36px);height:var(--platform-button-icon-size, 36px);"></span>
            <span id="chip" style="display:none;border-radius:var(--radius-sm);"></span>
            <span id="semi" style="display:none;font-weight:var(--font-semibold);"></span>
            <span id="med" style="display:none;font-weight:var(--font-medium);"></span>
            <span id="base" style="display:none;font-size:var(--text-base);"></span>
            <span id="blur" style="display:none;backdrop-filter:blur(var(--glass-blur-subtle));"></span>
            <div style="width:720px;height:420px;padding:24px;">
                <platform-map
                    style="display:block;width:100%;height:100%;"
                    .config=${{
                        layers: { fetch: false },
                        interactive: true,
                        statusBar: true,
                        controls: { search: true },
                    }}
                ></platform-map>
            </div>
        `);
        const ink = document.querySelector('#ink');
        const muted = document.querySelector('#muted');
        const line = document.querySelector('#line');
        const accent = document.querySelector('#accent');
        const radius = document.querySelector('#radius');
        const type = document.querySelector('#type');
        const shade = document.querySelector('#shadow');
        const inset = document.querySelector('#inset');
        const ctrl = document.querySelector('#ctrl');
        const frost = document.querySelector('#blur');
        const chip = document.querySelector('#chip');
        const semi = document.querySelector('#semi');
        const med = document.querySelector('#med');
        const base = document.querySelector('#base');
        if (!(ink instanceof HTMLElement) || !(muted instanceof HTMLElement)
            || !(line instanceof HTMLElement) || !(accent instanceof HTMLElement)
            || !(radius instanceof HTMLElement) || !(type instanceof HTMLElement)
            || !(shade instanceof HTMLElement) || !(inset instanceof HTMLElement)
            || !(ctrl instanceof HTMLElement) || !(frost instanceof HTMLElement)
            || !(chip instanceof HTMLElement) || !(semi instanceof HTMLElement)
            || !(med instanceof HTMLElement) || !(base instanceof HTMLElement)) {
            throw new Error('map probes required');
        }
        const map = document.querySelector('platform-map');
        if (!(map instanceof HTMLElement)) throw new Error('map required');
        await elementUpdated(map);
        seedGeo();
        await waitUntil(() => {
            const field = shadow(map).querySelector('.pm-search-input');
            const zoomButton = shadow(map).querySelector('.pm-zoom button');
            const status = shadow(map).querySelector('.pm-status');
            return field instanceof HTMLInputElement
                && field.placeholder === 'Поиск адреса…'
                && zoomButton instanceof HTMLButtonElement
                && status instanceof HTMLElement
                && status.textContent !== null
                && status.textContent.includes('z');
        }, 'map search', { timeout: 15_000 });

        expect(sheetText(map).includes('--color-')).to.equal(false);
        expect(declared(map, '.pm-card-row-v', 'fontWeight')).to.equal('var(--font-medium)');
        expect(declared(map, '.pm-hint .maplibregl-popup-content', 'fontWeight')).to.equal('var(--font-medium)');
        expect(declared(map, '.pm-toast', 'fontWeight')).to.equal('var(--font-medium)');
        for (const selector of [
            '.pm-layers button',
            '.pm-stats',
            '.pm-hint',
            '.pm-card-row',
            '.pm-card-rating-n',
            '.pm-route-legs',
        ]) {
            expect(declared(map, selector, 'fontSize')).to.equal('var(--text-xs)');
        }
        const input = shadow(map).querySelector('.pm-search-input');
        const overlay = shadow(map).querySelector('.pm-overlay');
        if (!(input instanceof HTMLInputElement)) throw new Error('map search required');
        expect(input.placeholder).to.equal('Поиск адреса…');
        expect(getComputedStyle(input).color).to.equal(getComputedStyle(ink).color);
        expect(getComputedStyle(input).borderTopColor).to.equal(getComputedStyle(line).borderTopColor);
        expect(getComputedStyle(input).borderRadius).to.equal(getComputedStyle(radius).borderRadius);
        expect(getComputedStyle(input).fontSize).to.equal(getComputedStyle(type).fontSize);
        expect(getComputedStyle(input).boxShadow).to.equal(getComputedStyle(shade).boxShadow);
        expect(getComputedStyle(input).backdropFilter).to.equal(getComputedStyle(frost).backdropFilter);
        const search = shadow(map).querySelector('.pm-search');
        if (!(search instanceof HTMLElement)) throw new Error('map search bar required');
        expect(getComputedStyle(search).top).to.equal(getComputedStyle(inset).marginTop);
        const status = shadow(map).querySelector('.pm-status');
        if (!(status instanceof HTMLElement)) throw new Error('map status required');
        expect(getComputedStyle(status).backdropFilter).to.equal(getComputedStyle(frost).backdropFilter);
        expect(getComputedStyle(status).color).to.equal(getComputedStyle(muted).color);
        expect(getComputedStyle(status).borderRadius).to.equal(getComputedStyle(chip).borderRadius);
        const zoomLabel = status.querySelector('.pm-status-zoom');
        if (!(zoomLabel instanceof HTMLElement)) throw new Error('map zoom label required');
        expect(getComputedStyle(zoomLabel).fontWeight).to.equal(getComputedStyle(semi).fontWeight);
        const statusBox = status.getBoundingClientRect();
        if (statusBox.width < 40 || statusBox.height < 16) {
            throw new Error(`map status clip ${statusBox.width}x${statusBox.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: STATUS_SHOT,
            x: Math.max(0, statusBox.x - 8),
            y: Math.max(0, statusBox.y - 8),
            width: statusBox.width + 16,
            height: statusBox.height + 16,
        });
        const zoom = shadow(map).querySelector('.pm-zoom button');
        const spinner = shadow(map).querySelector('.pm-spinner');
        const retry = shadow(map).querySelector('.pm-retry');
        if (overlay instanceof HTMLElement) {
            expect(getComputedStyle(overlay).color).to.equal(getComputedStyle(muted).color);
        }
        if (zoom instanceof HTMLButtonElement) {
            expect(getComputedStyle(zoom).color).to.equal(getComputedStyle(ink).color);
            expect(getComputedStyle(zoom).width).to.equal(getComputedStyle(ctrl).width);
            expect(getComputedStyle(zoom).height).to.equal(getComputedStyle(ctrl).height);
        } else {
            throw new Error('zoom control required');
        }
        if (spinner instanceof HTMLElement) {
            expect(getComputedStyle(spinner).borderTopColor).to.equal(getComputedStyle(accent).color);
        } else if (retry instanceof HTMLElement) {
            expect(getComputedStyle(retry).backgroundColor).to.equal(getComputedStyle(accent).color);
        }
        if (!(zoom instanceof HTMLButtonElement) && !(overlay instanceof HTMLElement)) {
            throw new Error('map chrome required');
        }
        const box = map.getBoundingClientRect();
        if (box.width < 280 || box.height < 200) {
            throw new Error(`map clip ${box.width}x${box.height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
        if (!isMapEl(map)) throw new Error('map error state required');
        map._error = 'style';
        await map.updateComplete;
        await waitUntil(
            () => shadow(map).textContent?.includes('Не удалось загрузить карту') === true,
            'map veil',
            { timeout: 3000 },
        );
        const veil = shadow(map).querySelector('.pm-overlay');
        if (!(veil instanceof HTMLElement)) throw new Error('map veil required');
        expect(getComputedStyle(veil).backdropFilter).to.equal(getComputedStyle(frost).backdropFilter);
        expect(getComputedStyle(veil).color).to.equal(getComputedStyle(muted).color);
        const retryButton = shadow(map).querySelector('.pm-retry');
        if (!(retryButton instanceof HTMLButtonElement)) throw new Error('map retry required');
        expect(getComputedStyle(retryButton).fontWeight).to.equal(getComputedStyle(med).fontWeight);
        const errorTitle = shadow(map).querySelector('.pm-error-title');
        if (!(errorTitle instanceof HTMLElement)) throw new Error('map error title required');
        expect(getComputedStyle(errorTitle).fontSize).to.equal(getComputedStyle(base).fontSize);
        await executeServerCommand('review-screenshot', {
            path: VEIL_SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
