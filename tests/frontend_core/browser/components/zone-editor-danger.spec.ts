/**
 * Опасный цвет карты и редактора зоны — общий --error.
 * «Очистить» и предупреждение о лишних точках читаются этим цветом.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import geoRu from '../../../../core/i18n/translations/ru/geo.json' with { type: 'json' };
import {
    geoAddressSuggestOp,
    geoAddressNearestOp,
} from '@platform/lib/events/resources/geo-addresses.resource.js';
import {
    geoLayersOp,
    geoLayerFeaturesOp,
    geoMapSlice,
} from '@platform/lib/events/resources/geo-layers.resource.js';
import '@platform/lib/components/platform-map.js';
import '@platform/lib/modals/platform-zone-editor-modal.js';

const TOOLS_SHOT = '/tmp/zone-editor-danger.png';
const realRequest = platformWs.request;

const zone = {
    type: 'Polygon' as const,
    coordinates: [[
        [37.6, 55.75],
        [37.61, 55.75],
        [37.61, 55.76],
        [37.6, 55.76],
        [37.6, 55.75],
    ]],
};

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

function isZoneModal(el: HTMLElement): el is HTMLElement & {
    _drawing: boolean;
    _locating: boolean;
    updateComplete: Promise<boolean>;
} {
    return '_drawing' in el
        && typeof el._drawing === 'boolean'
        && '_locating' in el
        && typeof el._locating === 'boolean'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function declaredColor(root: HTMLElement, selector: string): string {
    for (const sheet of shadow(root).adoptedStyleSheets) {
        for (const rule of sheet.cssRules) {
            if (rule instanceof CSSStyleRule && rule.selectorText === selector) {
                const color = rule.style.color;
                if (color === '') throw new Error(`${selector} color required`);
                return color;
            }
        }
    }
    throw new Error(`rule ${selector} required`);
}

describe('zone danger color', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({
            factories: [
                geoAddressSuggestOp,
                geoAddressNearestOp,
                geoLayersOp,
                geoLayerFeaturesOp,
                geoMapSlice,
            ],
        });
        setDefaultI18nNamespace('geo');
        seedGeo();
        platformWs.request = (opts) => {
            if (opts.type === 'geo/layers/list_requested') {
                return Promise.resolve({ layers: [] });
            }
            if (opts.type === 'geo/layers/features_requested') {
                return Promise.resolve({ type: 'FeatureCollection', features: [] });
            }
            if (opts.type === 'geo/addresses/suggest_requested' || opts.type === 'geo/addresses/nearest_requested') {
                return Promise.resolve({ items: [] });
            }
            throw new Error(`unexpected geo request ${opts.type}`);
        };
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 800 });
        document.documentElement.setAttribute('data-theme', 'light');
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('компас и опасные действия карты объявлены общим цветом ошибки', async () => {
        await fixture<TestEl>(html`
            <platform-map .config=${{ layers: { fetch: false }, interactive: false }}></platform-map>
        `);
        const map = document.querySelector('platform-map');
        if (!(map instanceof HTMLElement)) throw new Error('map required');
        await elementUpdated(map);
        expect(declaredColor(map, '.pm-compass-arrow')).to.equal('var(--error)');
        expect(declaredColor(map, '.pm-stats-err')).to.equal('var(--error)');
        expect(declaredColor(map, '.pm-card-act-danger')).to.equal('var(--error)');
    });

    it('очистка зоны и предупреждение о точках красятся общим цветом ошибки', async () => {
        await fixture<TestEl>(html`
            <span id="bad" style="display:none;color:var(--error);"></span>
            <span id="accent" style="display:none;background:var(--accent);color:var(--text-on-accent);"></span>
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <span id="quiet" style="display:none;color:var(--text-secondary);"></span>
            <span id="gap" style="display:none;margin-left:var(--space-2);"></span>
            <span id="gap-wide" style="display:none;margin-left:var(--space-4);"></span>
            <platform-zone-editor-modal
                open
                .zone=${zone}
                .address=${'Невский проспект'}
                .maxPoints=${3}
                .addressesPanel=${false}
            ></platform-zone-editor-modal>
        `);
        const probe = document.querySelector('#bad');
        if (!(probe instanceof HTMLElement)) throw new Error('danger probe required');
        const modal = document.querySelector('platform-zone-editor-modal');
        if (!(modal instanceof HTMLElement)) throw new Error('zone editor required');
        await elementUpdated(modal);
        seedGeo();
        await waitUntil(() => {
            const text = shadow(modal).textContent;
            return text !== null && text.includes('Очистить') && text.includes('Слишком много точек');
        }, 'zone tools', { timeout: 4000 });
        const clear = shadow(modal).querySelector('.ztool.danger');
        const warn = shadow(modal).querySelector('.zwarn');
        const tools = shadow(modal).querySelector('.ztools');
        const stats = shadow(modal).querySelector('.zstats');
        if (!(clear instanceof HTMLElement) || !(warn instanceof HTMLElement)
            || !(tools instanceof HTMLElement) || !(stats instanceof HTMLElement)) {
            throw new Error('zone danger chrome required');
        }
        const errorColor = getComputedStyle(probe).color;
        expect(getComputedStyle(clear).color).to.equal(errorColor);
        expect(getComputedStyle(warn).color).to.equal(errorColor);
        expect(clear.textContent !== null && clear.textContent.includes('Очистить')).to.equal(true);

        const accent = document.querySelector('#accent');
        const muted = document.querySelector('#muted');
        const quiet = document.querySelector('#quiet');
        const gap = document.querySelector('#gap');
        const gapWide = document.querySelector('#gap-wide');
        if (!(accent instanceof HTMLElement) || !(muted instanceof HTMLElement) || !(quiet instanceof HTMLElement)
            || !(gap instanceof HTMLElement) || !(gapWide instanceof HTMLElement)) {
            throw new Error('zone token probes required');
        }
        if (!isZoneModal(modal)) throw new Error('zone editor state required');
        modal._locating = true;
        await modal.updateComplete;
        await waitUntil(() => {
            const locate = shadow(modal).querySelector('.ztool:disabled');
            const text = shadow(modal).textContent;
            return locate instanceof HTMLButtonElement
                && locate.disabled
                && text !== null
                && text.includes('К адресу');
        }, 'locate disabled', { timeout: 3000 });
        const locate = shadow(modal).querySelector('.ztool:disabled');
        if (!(locate instanceof HTMLButtonElement)) throw new Error('locate button required');
        expect(getComputedStyle(locate).opacity).to.equal(getComputedStyle(muted).opacity);
        expect(getComputedStyle(locate).cursor).to.equal('not-allowed');
        locate.click();
        expect(modal._locating).to.equal(true);
        let armedBackground = '';
        let armedColor = '';
        for (const sheet of shadow(modal).adoptedStyleSheets) {
            for (const rule of sheet.cssRules) {
                if (!(rule instanceof CSSStyleRule) || rule.selectorText !== '.ztool.on') continue;
                armedBackground = rule.style.background;
                armedColor = rule.style.color;
            }
        }
        expect(armedBackground).to.equal('var(--accent)');
        expect(armedColor).to.equal('var(--text-on-accent)');
        expect(getComputedStyle(stats).color).to.equal(getComputedStyle(quiet).color);
        const toolsNow = shadow(modal).querySelector('.ztools');
        const statsNow = shadow(modal).querySelector('.zstats');
        if (!(toolsNow instanceof HTMLElement) || !(statsNow instanceof HTMLElement)) {
            throw new Error('zone tools frame required');
        }
        expect(getComputedStyle(toolsNow).gap).to.equal(getComputedStyle(gap).marginLeft);
        expect(getComputedStyle(statsNow).gap).to.equal(getComputedStyle(gapWide).marginLeft);
        const toolsBox = toolsNow.getBoundingClientRect();
        const statsBox = statsNow.getBoundingClientRect();
        const x = Math.max(0, Math.min(toolsBox.x, statsBox.x) - 12);
        const y = Math.max(0, toolsBox.y - 8);
        const right = Math.min(window.innerWidth - 4, Math.max(toolsBox.right, statsBox.right) + 12);
        const bottom = Math.min(window.innerHeight - 4, statsBox.bottom + 10);
        const width = right - x;
        const height = bottom - y;
        if (width < 200 || height < 40 || y < 0) {
            throw new Error(`zone tools clip ${x},${y} ${width}x${height}`);
        }
        await executeServerCommand('review-screenshot', {
            path: TOOLS_SHOT,
            x,
            y,
            width,
            height,
        });
    });
});
