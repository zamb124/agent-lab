/** Числовые поля на настоящем холсте Flow UI. Ограничения не должны скрывать нужные клавиши. */
import { expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { qs, shadow } from '../helpers/dom.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';

describe('Flow UI number keyboard', () => {
    afterEach(() => fixtureCleanup());

    it('keeps a visible action still on focus and scrolls only as far as needed after resize', async () => {
        const host = new PlatformFlowUI();
        const page = { page_id: 'amount', title: '', blocks: [
            { block_id: 'title', type: 'heading', level: 2, text: 'Проверка заявки' },
            { block_id: 'value', type: 'number_input', field: 'value', label: 'Сумма', min: 1, step: 1, default: 5001, max: 10000, required: false, placeholder: '', error_message: '' },
            { block_id: 'hint', type: 'text', markdown: 'Деньги не списываются.' },
            { block_id: 'check', type: 'button', variant: 'primary', label: 'Проверить сумму', page_id: 'done' },
            { block_id: 'more', type: 'text', markdown: 'Дополнительная информация. '.repeat(25) },
        ] };
        host.store.setDocument({ start_page_id: page.page_id, pages: [page] });
        const view = await fixture<HTMLElement>(html`<flow-ui-page style="width:390px;height:500px"
            .host=${host} .page=${page}></flow-ui-page>`);
        const root = shadow(view);
        expect(root.querySelector('.fu-block-error')?.textContent).to.equal(undefined);
        const scroller = qs<HTMLElement>(root, '.page');
        const field = qs<HTMLInputElement>(root, 'input');
        const action = qs<HTMLButtonElement>(root, 'button[data-variant="primary"]');
        const bottom = (el: HTMLElement) => el.getBoundingClientRect().bottom;
        view.style.height = `${bottom(action) - view.getBoundingClientRect().top + 36}px`;
        expect(scroller.scrollHeight).to.be.greaterThan(scroller.clientHeight);
        expect(bottom(action)).to.be.lessThan(bottom(view));
        field.focus();
        await nextFrame();
        await nextFrame();
        expect(scroller.scrollTop).to.equal(0);
        const initial = bottom(action) - view.getBoundingClientRect().top;
        view.style.height = `${initial - 20}px`;
        await waitUntil(() => bottom(action) <= bottom(view), 'action clipped after resize');
        expect(scroller.scrollTop).to.be.within(20, 33);
        expect(field.getBoundingClientRect().top).to.be.greaterThan(view.getBoundingClientRect().top);
        expect(root.activeElement).to.equal(field);
        expect(field.value).to.equal('5001');
        field.blur();
        scroller.scrollTop = 0;
        view.style.height = `${initial - 40}px`;
        await nextFrame();
        await nextFrame();
        expect(scroller.scrollTop).to.equal(0);
    });

    for (const [min, step, mode] of [
        [1, 1, 'numeric'],
        [0, 10, 'numeric'],
        [0, 0.01, 'decimal'],
        [0.5, 1, 'decimal'],
        [-1, 1, ''],
        [null, 0.1, ''],
    ] as const) {
        it(`preserves the input range for min=${min}, step=${step}`, async () => {
            const block = {
                block_id: 'value', type: 'number_input', field: 'value', label: 'Сумма',
                min, step, default: min, max: 1000, required: true, placeholder: '',
            };
            const doc = { start_page_id: 'main', pages: [{ page_id: 'main', title: '', blocks: [block] }] };
            const host = await fixture<HTMLElement>(html`<platform-flow-ui editing .initialDocument=${doc}></platform-flow-ui>`);
            await waitUntil(() => blockElement(host, 'value') !== null, 'number field missing');
            const item = blockElement(host, 'value');
            if (!item) throw new Error('number field disappeared');
            const input = qs<HTMLInputElement>(item, 'input[type="number"]');
            expect(input.inputMode).to.equal(mode);
            expect(input.min).to.equal(min === null ? '' : String(min));
            expect(input.value).to.equal(input.min);
            expect(input.step).to.equal(String(step));
            expect(input.labels?.[0]?.textContent).to.contain('Сумма');
        });
    }
});
