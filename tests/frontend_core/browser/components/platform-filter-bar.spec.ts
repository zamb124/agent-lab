import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded } from '../helpers/dom.js';
import '@platform/lib/components/platform-modal-search-field.js';
import { PlatformFilterBar } from '@platform/lib/components/platform-filter-bar.js';

describe('platform-filter-bar', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('aligns the filter toggle with search at every input density', async () => {
        await ensureTokensLoaded();
        const bar = await fixture<PlatformFilterBar>(html`
            <platform-filter-bar style="width:320px">
                <platform-modal-search-field slot="search" layout="fill"></platform-modal-search-field>
                <input>
            </platform-filter-bar>
        `);
        await elementUpdated(bar);
        const toggle = bar.shadowRoot!.querySelector('button')!.getBoundingClientRect();
        const search = bar.querySelector('[slot="search"]')!.getBoundingClientRect();
        expect(toggle.height).to.be.greaterThan(0);
        expect(toggle.height).to.be.closeTo(search.height, 0.5);
        expect(toggle.width).to.be.closeTo(toggle.height, 0.5);
        expect(toggle.y).to.be.closeTo(search.y, 0.5);
    });

    it('keeps pinned filters available without a toggle on a narrow screen', async () => {
        await ensureTokensLoaded();
        const bar = await fixture<PlatformFilterBar>(html`
            <platform-filter-bar pinned style="width: 320px">
                <input slot="search">
                <input value="selected">
            </platform-filter-bar>
        `);
        const toggle = bar.shadowRoot!.querySelector('button')!;
        const field = bar.querySelector<HTMLInputElement>('input:not([slot])')!;
        expect(toggle.offsetWidth).to.equal(0);
        expect(field.offsetWidth).to.be.greaterThan(0);
        expect(bar.scrollWidth).to.equal(bar.clientWidth);
    });

    it('keeps the query visible and preserves filters across collapse and resize', async function () {
        this.timeout(15000);
        await ensureTokensLoaded();
        const bar = await fixture<PlatformFilterBar>(html`
            <platform-filter-bar style="width: 320px" .activeCount=${1}>
                <input slot="search" value="query">
                <input value="draft">
            </platform-filter-bar>
        `);
        expect(bar).to.be.instanceof(PlatformFilterBar);
        const toggle = bar.shadowRoot!.querySelector('button')!;
        const search = bar.querySelector<HTMLInputElement>('[slot="search"]')!;
        const filter = bar.querySelector<HTMLInputElement>('input:not([slot])')!;
        expect(parseFloat(getComputedStyle(toggle).borderRadius)).to.be.at.least(toggle.offsetHeight / 2);
        expect(toggle.innerText.trim()).to.equal('1');
        expect(toggle.getAttribute('aria-label')).to.include('1');
        expect(toggle.offsetWidth).to.be.lessThan(80);
        const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
        expect(toggle.offsetHeight).to.equal(touch ? 48 : 36);
        expect(toggle.getAttribute('aria-expanded')).to.equal('false');
        expect(search.getBoundingClientRect().right).to.be.at.most(toggle.getBoundingClientRect().left);
        expect(search.offsetWidth).to.be.greaterThan(120);
        expect(filter.offsetWidth).to.equal(0);
        toggle.click();
        await elementUpdated(bar);
        expect(filter.offsetWidth).to.be.greaterThan(0);
        filter.value = 'selected';
        toggle.click();
        await elementUpdated(bar);
        expect(filter.offsetWidth).to.equal(0);
        bar.style.width = '900px';
        expect(toggle.offsetWidth).to.equal(0);
        expect(filter.offsetWidth).to.be.greaterThan(0);
        bar.style.width = '390px';
        toggle.click();
        await elementUpdated(bar);
        expect(filter.value).to.equal('selected');
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        expect(bar.scrollWidth).to.equal(bar.clientWidth);
        filter.focus();
        bar.collapse();
        await elementUpdated(bar);
        expect(bar.shadowRoot!.activeElement).to.equal(toggle);
        expect(toggle.getAttribute('aria-expanded')).to.equal('false');
        expect(filter.value).to.equal('selected');
        search.remove();
        await elementUpdated(bar);
        expect(toggle.querySelector<HTMLElement>('.caption')!.offsetWidth).to.be.greaterThan(0);
    });
});
