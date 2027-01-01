import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { progressStyles, renderMeter, renderProgress } from '@platform/lib/components/progress.js';
import '@platform/lib/components/platform-metric-card.js';

describe('Core progress and metrics', () => {
    beforeEach(async () => { await ensureTokensLoaded(); });

    it('keeps a constant track and fill layout while clamping the visual percentage', async () => {
        const root = await fixture<TestEl>(html`
            <div style="width:200px">
                <style>${progressStyles.cssText}</style>
                ${renderProgress('Импорт', 25)}
                ${renderProgress('Лимит', 130, 'error')}
                ${renderProgress('Подготовка', null)}
            </div>
        `);
        const tracks = root.querySelectorAll<HTMLElement>('[role=progressbar]');
        expect(tracks.length).to.equal(3);
        const [start, limit, pending] = tracks;
        if (!start || !limit || !pending) throw new Error('Expected three progress bars');
        const fill = qs(start, 'span');
        expect(start.getAttribute('aria-valuenow')).to.equal('25');
        expect(fill.offsetWidth).to.equal(200);
        expect(fill.getBoundingClientRect().right - start.getBoundingClientRect().left).to.equal(50);
        expect(fill.getBoundingClientRect().width).to.equal(start.getBoundingClientRect().width);
        expect(['transform', 'none']).to.include(getComputedStyle(fill).transitionProperty);
        expect(limit.getAttribute('aria-valuenow')).to.equal('100');
        expect(pending.hasAttribute('aria-valuenow')).to.equal(false);
        expect(pending.getAttribute('aria-label')).to.equal('Подготовка');
        expect(() => renderProgress('Лимит', Number.NaN)).to.throw();
    });

    it('renders the final amount on the first update and preserves fractional precision', async () => {
        const number = await fixture<TestEl>(html`
            <platform-animated-number .value=${12.25} .maximumFractionDigits=${2}></platform-animated-number>
        `);
        const text = () => qs(shadow(number), '.value').textContent;
        expect(text()).to.equal('12.25');
        number.value = 42.5;
        expect(await number.updateComplete).to.equal(true);
        expect(text()).to.equal('42.5');
    });

    it('reuses one metric card for formatted amounts and numeric totals', async () => {
        const card = await fixture<TestEl>(html`
            <platform-metric-card label="Баланс" display-value="125 ₽" .value=${55}>
                ${renderMeter('Лимит', 25)}
            </platform-metric-card>
        `);
        expect(qs(shadow(card), '.value').textContent?.trim()).to.equal('125 ₽');
        const meter = qs(card, '[role=meter]');
        expect(meter.assignedSlot).to.exist;
        expect(meter.getAttribute('aria-valuenow')).to.equal('25');
        expect(meter.getAttribute('aria-valuemax')).to.equal('100');
        expect(card.querySelector('[role=progressbar]')).to.equal(null);
        card.displayValue = null;
        await elementUpdated(card);
        expect(qs(shadow(card), 'platform-animated-number').value).to.equal(55);
    });
});
