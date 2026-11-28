/**
 * Рельса прогресса: трекинг подписей и краевые положения маркера.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '../../../../apps/frontend/ui/components/cosmic/cosmic-rail.js';

const SHOT_MID = '/tmp/cosmic-rail-mid.png';
const SHOT_TOP = '/tmp/cosmic-rail-top.png';
const SHOT_BOTTOM = '/tmp/cosmic-rail-bottom.png';

type Rail = HTMLElement & {
    progress: number;
    chapterIndex: number;
    chapterCount: number;
    chapterLabel: string;
};

function rail(): Rail {
    const el = document.querySelector('cosmic-rail');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('cosmic rail required');
    }
    return el as Rail;
}

function readout(): HTMLElement {
    const el = rail().shadowRoot?.querySelector('.rail-readout');
    if (!(el instanceof HTMLElement)) throw new Error('rail readout required');
    return el;
}

function chapter(): HTMLElement {
    const el = rail().shadowRoot?.querySelector('.rail-chapter');
    if (!(el instanceof HTMLElement)) throw new Error('rail chapter required');
    return el;
}

async function shoot(path: string) {
    const box = rail().getBoundingClientRect();
    if (box.width < 40 || box.height < 200) {
        throw new Error(`rail box ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: Math.min(240, box.width + 180),
        height: box.height,
    });
}

describe('cosmic rail tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 720 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подписи стоят на общем трекинге, маркер проходит край и середину', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="height:640px;">
                <span id="readout-probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <span id="chapter-probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="gap" style="display:block;margin-top:var(--space-1);"></span>
                <cosmic-rail></cosmic-rail>
            </div>
        `);
        const readoutProbe = document.querySelector('#readout-probe');
        const chapterProbe = document.querySelector('#chapter-probe');
        const gap = document.querySelector('#gap');
        if (!(readoutProbe instanceof HTMLElement) || !(chapterProbe instanceof HTMLElement) || !(gap instanceof HTMLElement)) {
            throw new Error('rail probes required');
        }

        const ticks = rail().shadowRoot?.querySelectorAll('.rail-tick') ?? [];
        const major = rail().shadowRoot?.querySelectorAll('.rail-tick--major') ?? [];
        expect(ticks.length).to.equal(25);
        expect(major.length).to.equal(5);

        rail().progress = 0;
        rail().chapterIndex = 0;
        rail().chapterCount = 1;
        rail().chapterLabel = '';
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 000%');
        expect(readout().style.getPropertyValue('--rail-top')).to.equal('0.00%');
        const hostTop = rail().getBoundingClientRect().top;
        expect(readout().getBoundingClientRect().top).to.be.at.least(hostTop);
        const fill = rail().shadowRoot?.querySelector('.rail-fill');
        if (!(fill instanceof HTMLElement)) throw new Error('rail fill required');
        expect(parseFloat(fill.style.height)).to.equal(0);
        expect(chapter().textContent).to.contain('CH 1/1');
        const emptyLabel = chapter().querySelector('.rail-chapter-label');
        if (!(emptyLabel instanceof HTMLElement)) throw new Error('chapter label required');
        expect(emptyLabel.textContent).to.equal('');
        expect(getComputedStyle(readout()).letterSpacing).to.equal(getComputedStyle(readoutProbe).letterSpacing);
        expect(getComputedStyle(readout()).fontSize).to.equal(getComputedStyle(readoutProbe).fontSize);
        expect(getComputedStyle(readout()).fontWeight).to.equal(getComputedStyle(readoutProbe).fontWeight);
        expect(getComputedStyle(chapter()).letterSpacing).to.equal(getComputedStyle(chapterProbe).letterSpacing);
        expect(getComputedStyle(emptyLabel).marginTop).to.equal(getComputedStyle(gap).marginTop);
        await shoot(SHOT_TOP);

        rail().progress = 0.994;
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 099%');
        rail().progress = 0.995;
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 100%');

        rail().progress = 0.42;
        rail().chapterIndex = 1;
        rail().chapterCount = 4;
        rail().chapterLabel = 'Agents';
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 042%');
        expect(readout().style.getPropertyValue('--rail-top')).to.equal('42.00%');
        expect(chapter().textContent).to.contain('CH 2/4');
        expect(emptyLabel.textContent).to.equal('Agents');
        await shoot(SHOT_MID);

        rail().progress = 1;
        rail().chapterIndex = 3;
        rail().chapterCount = 4;
        rail().chapterLabel = 'Очень длинное название главы которое не помещается в рельсу';
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 100%');
        expect(parseFloat(fill.style.height)).to.equal(100);
        expect(readout().getBoundingClientRect().bottom).to.be.at.most(chapter().getBoundingClientRect().top + 1);
        expect(chapter().textContent).to.contain('CH 4/4');
        expect(getComputedStyle(emptyLabel).textOverflow).to.equal('ellipsis');
        expect(emptyLabel.scrollWidth).to.be.greaterThan(emptyLabel.clientWidth);
        await shoot(SHOT_BOTTOM);

        rail().progress = 1.2;
        rail().chapterCount = 0;
        rail().chapterIndex = 0;
        rail().chapterLabel = '';
        await elementUpdated(rail());
        expect(readout().textContent).to.equal('DEPTH 120%');
        expect(readout().style.getPropertyValue('--rail-top')).to.equal('120.00%');
        expect(readout().getBoundingClientRect().bottom).to.be.at.most(chapter().getBoundingClientRect().top + 1);
        expect(chapter().textContent).to.contain('CH 1/0');

        await setViewport({ width: 900, height: 720 });
        expect(getComputedStyle(rail()).display).to.equal('none');
        await setViewport({ width: 901, height: 720 });
        expect(getComputedStyle(rail()).display).to.equal('block');
        void stage;
    });
});
