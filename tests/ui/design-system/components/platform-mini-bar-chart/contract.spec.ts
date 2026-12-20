import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/platform-mini-bar-chart.js';

it('preserves proportions for fractional totals and labels zero without allocating a segment', async () => {
    await ensureTokensLoaded();
    const chart = await fixture<TestEl>(html`<platform-mini-bar-chart style="width:192px" .emptyLabel=${'—'}></platform-mini-bar-chart>`);
    const root = shadow(chart);
    const segment = (value: number) => ({label:'АнализЗаявокБезАвтоматизации', color:'red', value});
    chart.segments = [0, 0.1, 0.1].map(segment);
    await elementUpdated(chart);
    const track = qs(root, '.track');
    expect(track.children).to.have.length(2);
    expect(qs(track, '.segment').offsetWidth).to.be.closeTo(track.clientWidth / 2, 1);
    expect(qs(root, '.legend').children).to.have.length(3);
    expect(qs(root, '.legend-item').textContent).to.contain('0');
    expect(chart.scrollWidth).to.be.at.most(chart.clientWidth);
    chart.segments = [segment(0)];
    await elementUpdated(chart);
    expect(root.querySelector('.track')).to.equal(null);
    expect(qs(root, '.empty').textContent).to.equal('—');
});
