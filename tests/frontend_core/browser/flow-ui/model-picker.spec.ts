/** Searchable picker модели композера: strict catalog, поиск, клавиатура и геометria меню. */

import { setViewport } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { q, qs, shadow } from '../helpers/dom.js';
import '@platform/lib/flow-ui/components/flow-ui-model-picker.js';
import type { FlowUiModelPicker } from '@platform/lib/flow-ui/components/flow-ui-model-picker.js';

const OPTIONS = [
    { selection: { provider: 'openai', model: 'gpt-5.2' }, label: 'GPT-5.2' },
    { selection: { provider: 'anthropic', model: 'claude-sonnet-4.5' }, label: 'Anthropic · Claude Sonnet 4.5' },
    { selection: { provider: 'google', model: 'gemini-3-pro' }, label: 'Google · Gemini 3 Pro' },
];

async function pickerFixture(selected = null): Promise<FlowUiModelPicker> {
    const el = await fixture<FlowUiModelPicker>(html`<flow-ui-model-picker locale="ru" .options=${OPTIONS} .selected=${selected}></flow-ui-model-picker>`);
    await elementUpdated(el);
    return el;
}

function input(el: FlowUiModelPicker): HTMLInputElement {
    return qs(shadow(el), 'input.search');
}

function options(el: FlowUiModelPicker): HTMLButtonElement[] {
    return Array.from(shadow(el).querySelectorAll<HTMLButtonElement>('.option'));
}

function press(el: HTMLElement, key: string): void {
    el.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
}

describe('flow-ui-model-picker', () => {
    afterEach(() => fixtureCleanup());

    it('Кнопка показывает Авто и открывает меню со всеми опциями', async () => {
        const el = await pickerFixture();
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        expect(trigger.textContent).to.contain('Авто');
        trigger.click();
        await elementUpdated(el);
        expect(input(el).getAttribute('placeholder')).to.equal('Найти модель…');
        expect(options(el)).to.have.length(4);
        expect(options(el)[0]?.textContent).to.contain('Агент выбирает модель для каждого шага');
        expect(options(el).map((option) => option.textContent).join('\n')).to.contain('Claude Sonnet 4.5');
    });

    it('shows the raw provider and model once when they already form the label', async () => {
        const el = await pickerFixture();
        el.options = [{ selection: { provider: 'corp', model: 'beta' }, label: 'corp · beta' }];
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const search = input(el);
        search.value = 'beta';
        search.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(el);
        const rows = options(el);
        expect(rows).to.have.length(1);
        expect(rows[0]?.textContent?.trim()).to.equal('corp · beta');
    });

    it('фильтрует по label, provider и model и не принимает free-form значение', async () => {
        const el = await pickerFixture();
        const selected: unknown[] = [];
        el.addEventListener('model-select', (event) => selected.push((event as CustomEvent).detail));
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const search = input(el);
        search.value = 'gemini-3';
        search.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(el);
        const visible = options(el);
        expect(visible).to.have.length(1);
        expect(visible[0]!.textContent).to.contain('Gemini 3 Pro');
        press(search, 'Enter');
        await elementUpdated(el);
        expect(selected).to.deep.equal([{ selection: { provider: 'google', model: 'gemini-3-pro' } }]);
        expect(q(shadow(el), '.menu')).to.equal(null);
    });

    it('стрелки выбирают активную опцию, Enter подтверждает, Escape закрывает без выбора', async () => {
        const el = await pickerFixture();
        const selected: unknown[] = [];
        el.addEventListener('model-select', (event) => selected.push((event as CustomEvent).detail));
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const search = input(el);
        press(search, 'ArrowDown');
        press(search, 'ArrowDown');
        await elementUpdated(el);
        expect(options(el)[2]!.getAttribute('data-active')).to.equal('true');
        press(search, 'Enter');
        await elementUpdated(el);
        expect(selected).to.deep.equal([{ selection: OPTIONS[1]!.selection }]);

        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        press(input(el), 'Escape');
        await elementUpdated(el);
        expect(q(shadow(el), '.menu')).to.equal(null);
        expect(selected).to.have.length(1);
    });

    it('пустой результат честно показывает empty-state', async () => {
        const el = await pickerFixture();
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const search = input(el);
        search.value = 'нет-такой-модели';
        search.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(el);
        expect(options(el)).to.have.length(0);
        expect(qs(shadow(el), '.empty').textContent).to.equal('Модели не найдены');
    });

    it('keeps the whole picker on screen beside attachment controls and after rotation', async () => {
        const initial = { width: innerWidth, height: innerHeight };
        try {
            await setViewport({ width: 390, height: 740 });
            const el = await pickerFixture();
            el.style.cssText = 'position:fixed;left:112px;bottom:24px;max-width:140px';
            const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
            trigger.click();
            await elementUpdated(el);
            const menu = qs(shadow(el), '.menu');
            for (const [width, height] of [[390, 740], [320, 568], [568, 320]] as const) {
                await setViewport({ width, height });
                await waitUntil(() => {
                    const box = menu.getBoundingClientRect();
                    return box.width > 200 && box.left >= 8 && box.right <= innerWidth - 8
                        && box.top >= 8 && box.bottom <= trigger.getBoundingClientRect().top;
                }, 'model menu outside viewport');
                expect(menu.scrollWidth).to.equal(menu.clientWidth);
                expect(trigger.getAttribute('aria-expanded')).to.equal('true');
            }
        } finally {
            await setViewport(initial);
        }
    });

    it('меню открывается вверх от composer-trigger и остаётся в viewport', async () => {
        const el = await pickerFixture();
        el.style.position = 'fixed';
        el.style.left = '24px';
        el.style.bottom = '24px';
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        await waitUntil(() => input(el).getBoundingClientRect().height > 0, 'menu did not lay out');
        const triggerBox = qs<HTMLButtonElement>(shadow(el), '.trigger').getBoundingClientRect();
        const menuBox = qs(shadow(el), '.menu').getBoundingClientRect();
        expect(menuBox.bottom).to.be.at.most(triggerBox.top + 1);
        expect(menuBox.top).to.be.at.least(0);
        expect(menuBox.height).to.be.greaterThan(40);
    });
});
