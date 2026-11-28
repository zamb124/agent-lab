/**
 * Шкала периода графа: общий трекинг подписи, минимум 30 суток,
 * сброс, пустые даты и узкая колонка.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import crmEn from '../../../../core/i18n/translations/en/crm.json' with { type: 'json' };
import { clampTimelinePercents } from '../../../../apps/crm/ui/_helpers/crm-timeline-range.js';
import '../../../../apps/crm/ui/components/graph-timeline.js';

const SHOT_RANGE = '/tmp/crm-timeline-range.png';
const SHOT_MIN = '/tmp/crm-timeline-min-span.png';
const SHOT_EMPTY = '/tmp/crm-timeline-empty.png';
const SHOT_NARROW = '/tmp/crm-timeline-narrow.png';

const MIN_TS = Date.UTC(2020, 0, 1);
const MAX_TS = Date.UTC(2026, 0, 1);
const DAY_MS = 24 * 60 * 60 * 1000;

type Timeline = HTMLElement & {
    minTimestamp: number;
    maxTimestamp: number;
    startPercent: number;
    endPercent: number;
};

function seedCrm() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, crm: crmEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'crm' },
        { source: 'system' },
    );
}

function timeline(): Timeline {
    const el = document.querySelector('crm-graph-timeline');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('graph timeline required');
    }
    return el as Timeline;
}

function slider(kind: 'start' | 'end'): HTMLInputElement {
    const el = timeline().shadowRoot?.querySelector(`.slider.${kind}`);
    if (!(el instanceof HTMLInputElement)) throw new Error(`timeline ${kind} slider required`);
    return el;
}

function setSlider(kind: 'start' | 'end', value: number) {
    const input = slider(kind);
    input.value = String(value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
}

function dates(): HTMLElement[] {
    return [...timeline().shadowRoot!.querySelectorAll('.date-label')]
        .filter((el): el is HTMLElement => el instanceof HTMLElement);
}

function activeTrack(): HTMLElement {
    const el = timeline().shadowRoot?.querySelector('.track-active');
    if (!(el instanceof HTMLElement)) throw new Error('timeline active track required');
    return el;
}

async function shoot(path: string) {
    const box = timeline().getBoundingClientRect();
    if (box.width < 40 || box.height < 80 || box.bottom > window.innerHeight) {
        throw new Error(`timeline clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width + 8,
        height: box.height,
    });
}

describe('crm graph timeline tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        setDefaultI18nNamespace('crm');
        seedCrm();
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подпись на общем трекинге, диапазон не сжимается короче месяца', async () => {
        const changes: Array<{ startPercent?: unknown; endPercent?: unknown }> = [];
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:9px;letter-spacing:var(--tracking-wide);"></span>
                <span id="pad" style="position:absolute;left:-999px;display:flex;padding:var(--space-2) var(--space-1);gap:var(--space-2);"></span>
                <crm-graph-timeline
                    .minTimestamp=${MIN_TS}
                    .maxTimestamp=${MAX_TS}
                    .startPercent=${20}
                    .endPercent=${80}
                    @timeline-change=${(event: CustomEvent<{ startPercent?: unknown; endPercent?: unknown }>) => {
                        changes.push(event.detail);
                    }}
                ></crm-graph-timeline>
            </div>
        `);
        const probe = document.querySelector('#probe');
        const pad = document.querySelector('#pad');
        if (!(probe instanceof HTMLElement) || !(pad instanceof HTMLElement)) {
            throw new Error('timeline probes required');
        }
        seedCrm();
        await elementUpdated(timeline());

        const title = timeline().shadowRoot?.querySelector('.title');
        if (!(title instanceof HTMLElement)) throw new Error('timeline title required');
        expect(title.textContent).to.equal('Period');
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        expect(getComputedStyle(title).fontSize).to.equal('9px');
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        expect(getComputedStyle(timeline()).paddingTop).to.equal(getComputedStyle(pad).paddingTop);
        expect(getComputedStyle(timeline()).paddingLeft).to.equal(getComputedStyle(pad).paddingLeft);
        expect(getComputedStyle(timeline()).gap).to.equal(getComputedStyle(pad).gap);
        expect(getComputedStyle(timeline()).width).to.equal('56px');

        const [topDate, bottomDate] = dates();
        if (topDate === undefined || bottomDate === undefined) throw new Error('timeline dates required');
        expect(topDate.textContent).to.equal(new Date(MAX_TS).toLocaleDateString());
        expect(bottomDate.textContent).to.equal(new Date(MIN_TS).toLocaleDateString());
        expect(parseFloat(activeTrack().style.top)).to.equal(20);
        expect(parseFloat(activeTrack().style.bottom)).to.equal(20);

        await setViewport({ width: 1000, height: 860 });
        const sliders = timeline().shadowRoot?.querySelector('.sliders');
        if (!(sliders instanceof HTMLElement)) throw new Error('timeline sliders required');
        expect(getComputedStyle(sliders).height).to.equal('160px');
        await setViewport({ width: 1400, height: 860 });
        expect(getComputedStyle(sliders).height).to.equal('220px');
        await shoot(SHOT_RANGE);

        const endBefore = timeline().endPercent;
        setSlider('start', 99);
        const pinched = clampTimelinePercents(Math.min(99, endBefore), endBefore, MIN_TS, MAX_TS);
        expect(timeline().startPercent).to.equal(pinched.startPercent);
        expect(timeline().endPercent).to.equal(pinched.endPercent);
        expect(changes.at(-1)).to.deep.equal({
            startPercent: pinched.startPercent,
            endPercent: pinched.endPercent,
        });

        const reset = timeline().shadowRoot?.querySelector('.reset-btn');
        if (!(reset instanceof HTMLButtonElement)) throw new Error('timeline reset required');
        expect(reset.getAttribute('title')).to.equal('Reset timeline');
        reset.click();
        await elementUpdated(timeline());
        expect(timeline().startPercent).to.equal(0);
        expect(timeline().endPercent).to.equal(100);
        expect(changes.at(-1)).to.deep.equal({ startPercent: 0, endPercent: 100 });

        const shortMin = Date.UTC(2026, 0, 1);
        const shortMax = shortMin + 10 * DAY_MS;
        timeline().minTimestamp = shortMin;
        timeline().maxTimestamp = shortMax;
        await elementUpdated(timeline());
        setSlider('end', 30);
        setSlider('start', 80);
        const full = clampTimelinePercents(30, 30, shortMin, shortMax);
        expect(full).to.deep.equal({ startPercent: 0, endPercent: 100 });
        expect(timeline().startPercent).to.equal(0);
        expect(timeline().endPercent).to.equal(100);
        expect(parseFloat(activeTrack().style.top)).to.equal(0);
        expect(parseFloat(activeTrack().style.bottom)).to.equal(0);
        await shoot(SHOT_MIN);

        timeline().minTimestamp = 0;
        timeline().maxTimestamp = 0;
        await elementUpdated(timeline());
        expect(dates()[0]?.textContent).to.equal('');
        expect(dates()[1]?.textContent).to.equal('');
        setSlider('start', 70);
        expect(timeline().startPercent).to.equal(70);
        setSlider('end', 20);
        expect(timeline().endPercent).to.equal(70);
        await shoot(SHOT_EMPTY);
        void stage;
    });

    it('на узком экране колонка уже, подпись не вылезает', async () => {
        await setViewport({ width: 420, height: 860 });
        await fixture<TestEl>(html`
            <div style="padding:var(--space-4);">
                <span id="narrow-pad" style="display:none;padding:var(--space-1);"></span>
                <crm-graph-timeline
                    .minTimestamp=${MIN_TS}
                    .maxTimestamp=${MAX_TS}
                    .startPercent=${0}
                    .endPercent=${100}
                ></crm-graph-timeline>
            </div>
        `);
        seedCrm();
        await elementUpdated(timeline());
        const pad = document.querySelector('#narrow-pad');
        if (!(pad instanceof HTMLElement)) throw new Error('narrow pad required');
        const title = timeline().shadowRoot?.querySelector('.title');
        const sliders = timeline().shadowRoot?.querySelector('.sliders');
        if (!(title instanceof HTMLElement) || !(sliders instanceof HTMLElement)) {
            throw new Error('narrow timeline required');
        }
        expect(getComputedStyle(timeline()).width).to.equal('48px');
        expect(getComputedStyle(timeline()).paddingTop).to.equal(getComputedStyle(pad).paddingTop);
        expect(getComputedStyle(sliders).height).to.equal('100px');
        expect(title.textContent).to.equal('Period');
        expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
        await shoot(SHOT_NARROW);
    });
});
