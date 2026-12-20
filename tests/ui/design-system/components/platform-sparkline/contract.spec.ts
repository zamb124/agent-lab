import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/platform-sparkline.js';

it('distinguishes an isolated zero from missing samples and preserves gaps in the accessible series', async () => {
    await ensureTokensLoaded();
    const chart = await fixture<TestEl>(html`
        <platform-sparkline .points=${[{ label:'A', value:0 }]} .emptyLabel=${'Нет данных'}></platform-sparkline>`);
    const root = shadow(chart);
    expect(qs(root, 'circle').getBoundingClientRect().width).to.be.greaterThan(0);
    expect(qs(root, 'svg').getAttribute('aria-label')).to.equal('A: 0');
    chart.points = [0, 3, null, 7, 7].map(value => ({ value }));
    await elementUpdated(chart);
    expect(root.querySelectorAll('path[fill="none"]')).to.have.length(2);
    expect(qs(root, 'svg').getAttribute('aria-label')).to.equal('0 · 3 · — · 7 · 7');
    chart.points = [{value:null}];
    await elementUpdated(chart);
    expect(root.querySelector('svg')).to.equal(null);
    expect(qs(root, '.empty').textContent).to.equal('Нет данных');
});
