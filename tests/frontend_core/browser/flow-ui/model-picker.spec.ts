/** Searchable picker модели композера: strict catalog, поиск, клавиатура и геометria меню. */

import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { chatModelOptions } from '@platform/lib/components/llm/model-registry.js';
import { aTimeout, elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, q, qs, shadow } from '../helpers/dom.js';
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

    it('Кнопка показывает источник выбора и открывает меню со всеми опциями', async () => {
        const el = await pickerFixture();
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        expect(trigger.textContent).to.contain('По настройкам агента');
        trigger.click();
        await elementUpdated(el);
        expect(input(el).getAttribute('placeholder')).to.equal('Найти модель…');
        expect(options(el)).to.have.length(4);
        expect(options(el)[0]?.textContent).to.contain('Агент выбирает модель для каждого шага');
        expect(options(el).map((option) => option.textContent).join('\n')).to.contain('Claude Sonnet 4.5');
    });

    it('previews the company rate before switching and never changes the model on hover', async function () {
        this.timeout(12_000);
        await ensureTokensLoaded();
        const initial = { width: innerWidth, height: innerHeight };
        const background = document.body.style.background;
        document.body.style.background = 'var(--bg-primary)';
        try {
            await setViewport({ width: 390, height: 720 });
            document.documentElement.dataset.theme = 'light';
            const el = await pickerFixture();
            el.style.cssText = 'position:fixed;left:20px;bottom:40px;font-family:var(--font-sans)';
            el.companyId = 'a';
            el.userId = 'x';
            el.selected = { provider: 'linnex_llm', model: 'free' };
            el.options = chatModelOptions({ items: [
                { provider: { value: 'linnex_llm', label: 'Linnex' }, models: ['free', { value: 'qwen:chat', label: 'Qwen Chat' }] },
                { provider: { value: 'openrouter', label: 'OpenRouter' }, models: [{ value: 'nova', label: 'Nova' }] },
                { provider: { value: 'custom:team', label: 'Team' }, models: ['Nova'] },
            ] });
            const reads: string[] = [];
            el.client = { canSelectChatModel: true, modelPrices: async (company, user) => {
                reads.push(company + '/' + user);
                return { company: 'Альфа', input: '0.012345', output: '0.077', usd: '100',
                    conversion: {rate_date: '2026-01-19', rub_per_usd: '80', multiplier: '1.25'} };
            } };
            const sent: unknown[] = [];
            el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
            await elementUpdated(el);
            const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
            expect(trigger.getAttribute('data-route')).to.equal('free');
            expect(trigger.textContent).to.include('Бесплатно');
            trigger.click();
            await elementUpdated(el);
            await waitUntil(() => shadow(el).querySelector('.estimate')?.textContent?.includes('Модели по тарифу · Альфа') === true);
            expect(qs(shadow(el), '.estimate').textContent).to.include('0,012345');
            await aTimeout(220);
            const menu = qs(shadow(el), '.menu');
            expect(menu.scrollWidth).to.equal(menu.clientWidth);
            expect(qs(menu, '.estimate').scrollWidth).to.equal(qs(menu, '.estimate').clientWidth);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/company-model-pricing-mobile.png', x: 0, y: 0, width: 390, height: 720,
            });
            await setViewport({ width: 492, height: 720 });
            document.documentElement.dataset.theme = 'dark';
            const rows = options(el);
            expect(qs(rows[2]!, '[data-payment=free]').textContent).to.equal('Бесплатно');
            expect(qs(rows[3]!, '[data-payment=managed]').textContent).to.equal('По тарифу');
            rows[3]!.dispatchEvent(new MouseEvent('mouseenter'));
            await elementUpdated(el);
            const preview = qs(shadow(el), '.estimate');
            expect(preview.getAttribute('role')).to.equal('status');
            for (const text of ['могут стать платными', '0,012345', '0,077', '1 000 токенов', '100,00', 'Курс ЦБ на 19.01.2026', '80,00', '× 1,25']) {
                expect(preview.textContent).to.include(text);
            }
            expect(rows[1]!.getAttribute('aria-selected')).to.equal('true');
            expect(reads).to.deep.equal(['a/x']);
            await aTimeout(220);
            await executeServerCommand('review-screenshot', {
                path: '/tmp/company-model-pricing.png', x: 0, y: 0, width: 492, height: 720,
            });
            press(input(el), 'ArrowDown');
            await elementUpdated(el);
            const own = qs(shadow(el), '.estimate[data-route=byok]');
            expect(own.textContent).to.include('поставщик');
            expect(own.textContent).not.to.include('0,077');
            expect(sent).to.be.empty;
            press(input(el), 'Enter');
            const selection = { provider: 'custom:team', model: 'Nova' };
            expect(sent).to.deep.equal([{ selection }]);
            el.selected = selection;
            await elementUpdated(el);
            expect(trigger.getAttribute('data-route')).to.equal('byok');
            expect(trigger.textContent).to.include('Свой ключ');
        } finally {
            document.body.style.background = background;
            delete document.documentElement.dataset.theme;
            await setViewport(initial);
        }
    });

    it('shows an explicit failure, then accepts a confirmed zero on reopening', async () => {
        const el = await pickerFixture();
        el.selected = { provider: 'openai', model: 'gpt-5.2' };
        el.companyId = 'a';
        el.userId = 'reader';
        let reads = 0;
        el.client = { canSelectChatModel: true, modelPrices: async () => {
            if (++reads === 1) throw new Error('offline');
            return { company: 'Альфа', input: '0', output: '0.10', usd: null, conversion: null };
        } };
        await elementUpdated(el);
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        trigger.click();
        await waitUntil(() => !!shadow(el).querySelector('.estimate')?.textContent?.includes('Цена недоступна'));
        expect(qs(shadow(el), '.estimate').textContent).not.to.include('₽');
        expect(trigger.textContent).not.to.include('Бесплатно');
        press(input(el), 'Escape');
        await elementUpdated(el);
        trigger.click();
        await waitUntil(() => !!shadow(el).querySelector('.estimate')?.textContent?.includes('Альфа'));
        expect(qs(shadow(el), '.amounts b').textContent).to.match(/^0\s*₽$/);
        expect(qs(shadow(el), '.estimate').textContent).to.include('0,10');
        expect(qs(shadow(el), '.conversion').textContent).to.include('Цена недоступна');
        expect(reads).to.equal(2);
    });

    it('discards late quotes, clears the previous tenant on switch and cancels work on close', async () => {
        const el = await pickerFixture();
        el.selected = { provider: 'openai', model: 'gpt-5.2' };
        el.companyId = 'a';
        el.userId = 'reader';
        const requests: {signal: AbortSignal; finish: () => void}[] = [];
        el.client = { canSelectChatModel: true, modelPrices: (company, user, signal) =>
            new Promise(resolve => requests.push({ signal, finish: () => resolve({
                company: company + '/' + user, input: '3', output: null, usd: null, conversion: null,
            }) })) };
        await elementUpdated(el);
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        el.companyId = 'b';
        await elementUpdated(el);
        expect(requests[0]!.signal.aborted).to.equal(true);
        requests[1]!.finish();
        const preview = () => qs(shadow(el), '.estimate').textContent;
        await waitUntil(() => !!preview()?.includes('b/reader'));
        requests[0]!.finish();
        await aTimeout(0);
        expect(preview()).to.include('b/reader');
        expect(preview()).not.to.include('a/reader');
        el.userId = 'another';
        await elementUpdated(el);
        expect(preview()).not.to.include('b/reader');
        expect(preview()).not.to.include('3,00');
        press(input(el), 'Escape');
        await elementUpdated(el);
        expect(requests[2]!.signal.aborted).to.equal(true);
        expect(shadow(el).querySelector('.estimate')).to.equal(null);
    });

    it('requires a new decision after a broken preference, even on Enter', async () => {
        const el = await pickerFixture();
        el.selected = 'invalid';
        await elementUpdated(el);
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        expect(trigger.textContent).to.contain('Выберите другую модель');
        const sent: unknown[] = [];
        el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
        trigger.click();
        await elementUpdated(el);
        expect(options(el).every(row => row.getAttribute('aria-selected') === 'false')).to.equal(true);
        press(input(el), 'Enter');
        expect(sent).to.be.empty;
        options(el)[0]?.click();
        expect(sent).to.deep.equal([{ selection: null }]);
    });

    it('opens the current connection separately and refreshes once when the user returns', async () => {
        const el = await pickerFixture();
        el.platformUiOrigin = 'https://acme.example.org';
        el.selected = { provider: 'custom:team', model: 'instruct' };
        qs(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const link = qs<HTMLAnchorElement>(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
        expect(link.href).to.equal('https://acme.example.org/ai-router/providers?provider=team');
        expect(link.target).to.equal('_blank');
        expect(link.relList.contains('noopener')).to.equal(true);
        let refreshes = 0;
        el.addEventListener('model-catalog-refresh', () => refreshes++);
        link.addEventListener('click', event => event.preventDefault(), { once: true });
        link.click();
        qs(shadow(el), '.trigger').click();
        await elementUpdated(el);
        expect(link.isConnected).to.equal(false);
        expect(refreshes).to.equal(0);
        window.dispatchEvent(new Event('focus'));
        window.dispatchEvent(new Event('focus'));
        expect(refreshes).to.equal(1);
        expect(el.selected.model).to.equal('instruct');
    });

    it('refreshes once when returning within an active window and releases listeners on disconnect', async () => {
        const el = await pickerFixture();
        qs(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const link = qs<HTMLAnchorElement>(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
        link.addEventListener('click', event => event.preventDefault());
        let refreshes = 0;
        el.addEventListener('model-catalog-refresh', () => refreshes++);
        link.focus();
        link.click();
        input(el).dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true }));
        expect(refreshes).to.equal(1);
        window.dispatchEvent(new Event('focus'));
        expect(refreshes).to.equal(1);
        link.click();
        el.remove();
        window.dispatchEvent(new Event('focus'));
        expect(refreshes).to.equal(1);
    });

    it('selects the enabled provider when two providers share the same model id', async () => {
        const el = await pickerFixture();
        el.options = chatModelOptions({ items: ['locked', 'active'].map(value => ({
            provider: { value, label: value, unavailable_reason: value === 'locked' ? 'no_models' : null },
            models: [{ value: 'shared', label: 'Shared' }],
        })) });
        const sent: unknown[] = [];
        el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
        await elementUpdated(el);
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const rows = options(el).filter(row => row.dataset.model === 'shared');
        expect(rows.map(row => [row.dataset.provider, row.disabled])).to.deep.equal([['active', false], ['locked', true]]);
        rows[1]?.click();
        expect(sent).to.deep.equal([]);
        rows[0]?.click();
        expect(sent).to.deep.equal([{ selection: { provider: 'active', model: 'shared' } }]);
    });

    it('distinguishes Free from inheritance and keeps the selected profile locked when the pool empties', async () => {
        const el = await pickerFixture();
        const catalog = (empty: boolean) => chatModelOptions({ items: [{
            provider: { value: 'linnex_llm', label: 'Linnex' },
            models: [{ value: 'free', label: 'Free', unavailable_reason: empty ? 'no_models' : null }],
        }] });
        el.options = catalog(false);
        const sent: unknown[] = [];
        el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        trigger.click();
        await elementUpdated(el);
        expect(options(el)).to.have.length(2);
        expect(options(el)[1]?.textContent).to.contain('без платного резерва');
        options(el)[1]?.click();
        const selection = { provider: 'linnex_llm', model: 'free' };
        expect(sent).to.deep.equal([{ selection }]);
        el.selected = selection;
        el.options = catalog(true);
        await elementUpdated(el);
        expect(trigger.textContent).to.contain('Авто · Бесплатно');
        trigger.click();
        await elementUpdated(el);
        const issue = qs<HTMLElement>(shadow(el), '.selection-issue');
        expect(qs(issue, '.reason').textContent).to.equal(
            'Бесплатные модели сейчас недоступны. Повторите позже или выберите другую модель вручную.',
        );
        expect(options(el)).to.have.length(1);
        issue.click();
        press(input(el), 'Enter');
        expect(sent).to.have.length(1);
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
        expect(rows[0]?.querySelector('.label')?.textContent?.trim()).to.equal('corp · beta');
        expect(rows[0]?.textContent?.match(/corp · beta/g)).to.have.length(1);
        expect(rows[0]?.querySelector('[data-payment=managed]')?.textContent).to.equal('По тарифу');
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

        el.options = chatModelOptions({ items: [
            { provider: { value: 'anthropic', label: 'Anthropic', unavailable_reason: 'not_connected' }, models: [] },
            { provider: { value: 'openai', label: 'OpenAI' }, models: ['GPT-5.2'] },
        ] });
        const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
        trigger.click();
        await elementUpdated(el);
        const filter = qs<HTMLButtonElement>(shadow(el), '.filters button');
        filter.focus();
        press(filter, 'Escape');
        await elementUpdated(el);
        expect(shadow(el).activeElement).to.equal(trigger);
        await elementUpdated(el);
        expect(q(shadow(el), '.menu')).to.equal(null);
        expect(selected).to.have.length(1);
    });

    it('does not clear a missing pin on Enter or commit a different row after a refresh', async () => {
        const el = await pickerFixture();
        el.selected = { provider: 'custom:lab', model: 'missing' };
        qs<HTMLButtonElement>(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const sent: unknown[] = [];
        el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
        const search = input(el);
        expect(search.hasAttribute('aria-activedescendant')).to.equal(false);
        press(search, 'Enter');
        press(search, 'End');
        await elementUpdated(el);
        el.options = [...OPTIONS].reverse();
        await elementUpdated(el);
        press(search, 'Enter');
        expect(sent).to.have.length(0);
        press(search, 'Home');
        press(search, 'Enter');
        expect(sent).to.deep.equal([{ selection: null }]);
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
        expect(qs(shadow(el), '.empty [role="status"]').textContent).to.equal('Модели не найдены');
        expect(shadow(el).querySelector('.reveal')).to.equal(null);
        const clear = qs<HTMLButtonElement>(shadow(el), '.clear-query');
        expect(clear.getAttribute('aria-label')).to.equal('Очистить поиск');
        expect(clear.offsetHeight).to.equal(search.offsetHeight);
        clear.click();
        await elementUpdated(el);
        expect(search.value).to.equal('');
        expect(shadow(el).activeElement).to.equal(search);
        expect(search.hasAttribute('aria-activedescendant')).to.equal(false);
        expect(options(el)).to.have.length(4);
    });

    for (const [width, locale, theme] of [[390, 'ru', 'light'], [320, 'en', 'dark'], [960, 'ru', 'dark']] as const) {
        it(`keeps locked models visible and skips them in search at ${width}px`, async function () {
            this.timeout(20_000);
            const initial = { width: innerWidth, height: innerHeight };
            await ensureTokensLoaded();
            const background = document.body.style.background;
            document.body.style.background = 'var(--bg-primary)';
            try {
                await setViewport({ width, height: 640 });
                document.documentElement.dataset.theme = theme;
                if (width === 320) document.documentElement.style.fontSize = '125%';
                const el = await pickerFixture();
                el.style.cssText = 'position:fixed;left:24px;bottom:42px;font-family:var(--font-sans)';
                el.locale = locale;
                el.options = chatModelOptions({ items: [
                    { provider: { value: 'linnex_llm', label: 'Linnex' }, models: ['free'] },
                    { provider: { value: 'custom:team', label: 'Linnex Lab' }, models: [
                        { value: 'team-chat', label: 'Team Chat' },
                        { value: 'archive-chat', label: 'Archive Chat', unavailable_reason: 'disabled' },
                    ] },
                    { provider: { value: 'openai', label: 'OpenAI' }, models: ['GPT-5.2'] },
                    { provider: { value: 'anthropic', label: 'Anthropic', unavailable_reason: 'not_connected' }, models: [] },
                ] });
                const sent: unknown[] = [];
                el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
                const trigger = qs<HTMLButtonElement>(shadow(el), '.trigger');
                trigger.click();
                await elementUpdated(el);
                const link = qs(shadow(qs(shadow(el), '.menu > provider-settings-link')), 'a');
                const shortcut = qs<HTMLAnchorElement>(shadow(qs(shadow(el), '.locked-row provider-settings-link')), 'a');
                expect(shortcut.getAttribute('href')).to.equal('/ai-router/providers?provider=team');
                const locked = shadow(el).querySelectorAll('.locked-row provider-settings-link');
                expect(locked).to.have.length(2);
                expect(qs(shadow(locked[1]!), 'a').getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat&builtin=anthropic');
                expect(shortcut.getAttribute('aria-label')).to.contain('Linnex Lab');
                expect(shadow(el).querySelector('[role=listbox] provider-settings-link')).to.equal(null);
                shortcut.focus();
                expect(shortcut.matches(':focus')).to.equal(true);
                shortcut.addEventListener('click', e => e.preventDefault());
                shortcut.click();
                expect(sent).to.have.length(0);
                expect(link.getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat');
                const rows = options(el);
                expect(rows.map(row => row.disabled)).to.deep.equal([false, false, false, false, true, true]);
                expect(rows[1]!.textContent).to.include(locale === 'ru' ? 'Авто · Бесплатно' : 'Auto · Free');
                const hint = qs<HTMLElement>(rows[1]!, '.meta');
                expect(hint.scrollWidth).to.be.at.most(hint.clientWidth);
                expect(rows[4]!.getAttribute('aria-disabled')).to.equal('true');
                expect(rows[4]!.querySelector('[data-payment]')).to.equal(null);
                expect(rows[5]!.textContent).to.include(locale === 'ru' ? 'не подключён' : 'not connected');
                rows[4]!.click();
                const search = input(el);
                press(search, 'End');
                await elementUpdated(el);
                expect(search.getAttribute('aria-activedescendant')).to.equal(rows[3]!.id);
                press(search, 'ArrowDown');
                await elementUpdated(el);
                expect(search.getAttribute('aria-activedescendant')).to.equal(rows[0]!.id);
                await aTimeout(250);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/lr8-chat-${width}.png`, x: 0, y: 0, width, height: 640,
                });
                search.value = 'archive';
                search.dispatchEvent(new InputEvent('input', { bubbles: true }));
                await elementUpdated(el);
                expect(options(el)).to.have.length(1);
                const connection = qs(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
                expect(shadow(el).querySelectorAll('provider-settings-link')).to.have.length(1);
                expect(connection.getAttribute('href')).to.equal('/ai-router/providers?provider=team');
                const filters = shadow(el).querySelectorAll<HTMLButtonElement>('.filters button');
                filters[1]!.click();
                await elementUpdated(el);
                expect(options(el)).to.have.length(0);
                expect(search.value).to.equal('archive');
                expect(shadow(el).activeElement).to.equal(search);
                press(search, 'Enter');
                expect(sent).to.have.length(0);
                const reveal = qs<HTMLButtonElement>(shadow(el), '.reveal');
                expect(reveal.offsetHeight).to.equal(search.offsetHeight);
                expect(reveal.textContent.trim()).to.equal(locale === 'ru' ? 'Показать причины' : 'Show why');
                await aTimeout(180);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/lr10-filter-${width}.png`, x: 0, y: 0, width, height: 640,
                });
                reveal.click();
                await elementUpdated(el);
                expect(search.value).to.equal('archive');
                expect(shadow(el).activeElement).to.equal(search);
                expect(filters[0]!.getAttribute('aria-pressed')).to.equal('true');
                await elementUpdated(el);
                expect(options(el)[0]?.disabled).to.equal(true);
                expect(search.hasAttribute('aria-activedescendant')).to.equal(false);
                for (const key of ['Enter', 'ArrowDown', 'End', 'ArrowUp', 'Home', 'Enter']) press(search, key);
                expect(sent).to.have.length(0);
                search.value = 'lab chat';
                search.dispatchEvent(new InputEvent('input', { bubbles: true }));
                press(search, 'Enter');
                expect(sent).to.deep.equal([{ selection: { provider: 'custom:team', model: 'team-chat' } }]);
                el.selected = { provider: 'custom:team', model: 'archive-chat' };
                trigger.click();
                await elementUpdated(el);
                const issue = qs(shadow(el), '.selection-issue');
                expect(issue.textContent).to.include('Linnex Lab · Archive Chat');
                expect(issue.textContent).to.include(locale === 'ru' ? 'Модель отключена' : 'Model disabled');
                const fix = qs<HTMLAnchorElement>(shadow(qs(issue, 'provider-settings-link')), 'a');
                expect(fix.getAttribute('href')).to.equal('/ai-router/providers?provider=team');
                expect(options(el).some(item => item.textContent.includes('Archive Chat'))).to.equal(false);
                expect(issue.scrollWidth).to.equal(issue.clientWidth);
                expect(fix.getBoundingClientRect().bottom).to.be.at.most(qs(shadow(el), '.list').getBoundingClientRect().bottom);
                press(input(el), 'Enter');
                expect(sent).to.have.length(1);
                await aTimeout(180);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/lr11-locked-${width}.png`, x: 0, y: 0, width, height: 640,
                });
                el.options = [...OPTIONS];
                await elementUpdated(el);
                expect(qs(shadow(el), '.selection-issue').textContent).to.include('archive-chat');
                el.options = [...OPTIONS, { selection: el.selected, label: 'Archive Chat' }];
                await elementUpdated(el);
                expect(shadow(el).querySelector('.selection-issue')).to.equal(null);
                press(input(el), 'Enter');
                expect(sent).to.have.length(1);
            } finally {
                document.body.style.background = background;
                delete document.documentElement.dataset.theme;
                document.documentElement.style.removeProperty('font-size');
                await setViewport(initial);
            }
        });
    }

    it('прокручивает длинный каталог независимо от узкой кнопки и сохраняет полный URI при выборе', async () => {
        const el = await pickerFixture();
        el.style.cssText = 'position:fixed;left:48px;bottom:18px;max-width:132px';
        el.platformUiOrigin = 'https://team.example.org';
        const folder = 'gpt://folder-shared-by-all-models/';
        const models = Array.from({ length: 60 }, (_, i) => folder + 'yandexgpt/' + i);
        el.options = chatModelOptions({ items: [
            { provider: { value: 'yandex', label: 'Yandex LLM' }, models },
            { provider: { value: 'openai', label: 'OpenAI', unavailable_reason: 'not_connected' }, models: [] },
        ] });
        const sent: unknown[] = [];
        el.addEventListener('model-select', e => sent.push((e as CustomEvent).detail));
        qs(shadow(el), '.trigger').click();
        await elementUpdated(el);
        const menu = qs<HTMLElement>(shadow(el), '.menu');
        const list = qs<HTMLElement>(menu, '.list');
        const search = input(el);
        const settings = qs<HTMLElement>(menu, '.menu > provider-settings-link');
        const connection = qs<HTMLAnchorElement>(shadow(qs(menu, '.locked-row provider-settings-link')), 'a');
        expect(connection.href).to.equal('https://team.example.org/ai-router/providers?capability=llm_chat&builtin=openai');
        expect(qs<HTMLAnchorElement>(shadow(settings), 'a').href).to.equal('https://team.example.org/ai-router/providers?capability=llm_chat');
        expect(menu.offsetWidth).to.be.at.least(Math.min(400, innerWidth - 32));
        expect(list.scrollHeight).to.be.greaterThan(list.clientHeight * 2);
        expect(qs(menu, '[data-model] .label').textContent).to.equal('yandexgpt/0');
        const rows = options(el);
        expect(qs(rows[2]!, '.label').textContent).to.equal('yandexgpt/1');
        const top = search.offsetTop;
        const bottom = settings.offsetTop;
        list.scrollTop = list.scrollHeight;
        expect(list.scrollTop).to.be.greaterThan(500);
        expect(search.offsetTop).to.equal(top);
        expect(settings.offsetTop).to.equal(bottom);
        press(search, 'Home');
        await elementUpdated(el);
        expect(list.scrollTop).to.be.lessThan(10);
        press(search, 'End');
        await elementUpdated(el);
        expect(list.scrollTop).to.be.greaterThan(500);
        search.value = folder + 'yandexgpt/59';
        search.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await elementUpdated(el);
        expect(options(el)).to.have.length(1);
        expect(list.scrollTop).to.equal(0);
        press(search, 'Enter');
        expect(sent).to.deep.equal([{ selection: { provider: 'yandex', model: models[59] } }]);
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
