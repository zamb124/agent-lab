/**
 * platform-trace-viewer — рендер и событие выбора span.
 */

import { fixture, html, expect, oneEvent } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-trace-viewer.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-trace-viewer', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('оставляет зазор между кнопкой и длинным названием в узком дереве', async () => {
        await ensureTokensLoaded();
        const leaf = { span_id: 'leaf', service_name: 'flows', operation_name: 'Подготовка'.repeat(12) };
        const roots = [{ ...leaf, span_id: 'parent', children: [leaf] }];
        const el = await fixture<TestEl>(html`
            <platform-trace-viewer style="width: 280px" .roots=${roots}></platform-trace-viewer>
        `);
        const root = shadow(el);
        const toggle = qs(root, '.toggle');
        const main = qs(root, '.main');
        expect(toggle.offsetWidth).to.equal(matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 24);
        expect(toggle.offsetHeight).to.equal(toggle.offsetWidth);
        expect(main.getBoundingClientRect().left - toggle.getBoundingClientRect().right).to.be.at.least(8);
        for (const row of root.querySelectorAll('.row')) expect(row.scrollWidth).to.equal(row.clientWidth);
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        toggle.click();
        await el.updateComplete;
        expect(toggle.getAttribute('aria-expanded')).to.equal('false');
    });

    it('эмитит trace-span-select при клике по заголовку', async () => {
        const roots = [
            {
                span_id: 's1',
                trace_id: 't1',
                operation_name: 'op',
                service_name: 'flows',
                start_time: '2025-01-01T10:00:00.000Z',
                end_time: '2025-01-01T10:00:01.000Z',
                duration_ms: 1000,
                status: 'OK',
                attributes: {},
                children: [],
            },
        ];
        const el = await fixture<TestEl>(html`
            <platform-trace-viewer .roots=${roots}></platform-trace-viewer>
        `);
        const title = qs(shadow(el), '.title');
        expect(title).to.exist;
        const p = oneEvent(el, 'trace-span-select');
        (title as TestEl).click();
        const ev = await p;
        expect((ev as CustomEvent).detail.span).to.deep.equal(roots[0]);
    });
});
