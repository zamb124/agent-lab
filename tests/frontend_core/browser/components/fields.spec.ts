/** Проверка оболочки, типов данных и поведения с клавиатуры. */
import { fixture, html, expect, oneEvent, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { formatPlatformDate, formatTimeZoneName } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/fields/platform-field-shell.js';
import '@platform/lib/components/fields/platform-field-string.js';
import '@platform/lib/components/fields/platform-field-text.js';
import '@platform/lib/components/fields/platform-field-number.js';
import '@platform/lib/components/fields/platform-field-boolean.js';
import '@platform/lib/components/fields/platform-field-date.js';
import '@platform/lib/components/fields/platform-field-enum.js';
import '@platform/lib/components/fields/platform-field-array.js';
import '@platform/lib/components/fields/platform-field-object.js';
import '@platform/lib/components/fields/platform-field-external-refs.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

const shellRoot = (el: any): ShadowRoot => shadow(qs(shadow(el), 'platform-field-shell'));

describe('platform-field dispatcher', () => {
    it('edit + label: shell, caption и field-pill-input в shadowRoot', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="string"
                mode="edit"
                label="TestLabel"
                value="x"
            ></platform-field>
        `);
        const pill = qs(shellRoot(el), 'fieldset.field-pill');
        expect(pill).to.exist;
        const lab = qs(shellRoot(el), '.field-pill-label');
        expect(lab).to.exist;
        expect(lab.textContent).to.equal('TestLabel');
        expect(qs(shellRoot(el), '.field-pill-control')).to.exist;
        expect(qs(shellRoot(el), '.field-pill-control-main')).to.exist;
        const inner = qs(shadow(el), 'platform-field-string');
        expect(inner).to.exist;
        const inp = qs(shadow(inner), 'input.field-pill-input');
        expect(inp).to.exist;
        expect(inp.getAttribute('type')).to.equal('text');
        expect(inp.getAttribute('aria-label')).to.equal('TestLabel');
    });

    it('передаёт label в aria-label многострочного поля', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="text" mode="edit" label="Сообщение" value=""></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-text');
        const textarea = qs(shadow(inner), 'textarea.field-pill-textarea');
        expect(textarea.getAttribute('aria-label')).to.equal('Сообщение');
    });

    it('pill-density="compact" добавляет field-pill--compact', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" value="" pill-density="compact"></platform-field>
        `);
        const pill = qs(shellRoot(el), '.field-pill');
        expect(pill.classList.contains('field-pill--compact')).to.equal(true);
    });

    it('pill-density="dense" добавляет field-pill--compact и field-pill--dense', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" value="" pill-density="dense"></platform-field>
        `);
        const pill = qs(shellRoot(el), '.field-pill');
        expect(pill.classList.contains('field-pill--compact')).to.equal(true);
        expect(pill.classList.contains('field-pill--dense')).to.equal(true);
    });

    it('pill-embed добавляет field-pill--embed', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" value="" pill-embed label="InCard"></platform-field>
        `);
        const pill = qs(shellRoot(el), '.field-pill');
        expect(pill.classList.contains('field-pill--embed')).to.equal(true);
    });

    it('без label не рендерит field-pill-label, но рисует pill', async () => {
        const el = await fixture<TestEl>(html`<platform-field type="string" mode="edit" value=""></platform-field>`);
        expect(q(shellRoot(el), '.field-pill')).to.exist;
        expect(q(shellRoot(el), '.field-pill-label')).to.be.null;
    });

    it('пробрасывает inputType="email" в подкомпонент', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" input-type="email" mode="edit" value="a@b.c"></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-string');
        const inp = qs(shadow(inner), 'input.field-pill-input');
        expect(inp.getAttribute('type')).to.equal('email');
    });

    it('пробрасывает suggestions в string-подкомпонент как datalist', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="string"
                mode="edit"
                value=""
                .suggestions=${['state.user.name', '', 'state.order.total']}
            ></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-string');
        const inp = qs(shadow(inner), 'input.field-pill-input');
        const listId = inp.getAttribute('list');
        const list = qs(shadow(inner), `datalist#${listId}`);
        const options = Array.from(qsa(list!, 'option')).map((option) => (option as TestEl).value);
        expect(options).to.deep.equal(['state.user.name', 'state.order.total']);
    });

    it('keeps option labels distinct from the submitted value and forwards native constraints', async () => {
        const field = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" required minlength="3" maxlength="63" pattern="[-a-z0-9]+"
                label="Company" error="Unavailable"
                .suggestions=${[{ value: 't-45', label: 'Team' }, 't-46', { value: null }]}
            ></platform-field>
        `);
        const child = shadow(qs(shadow(field), 'platform-field-string'));
        const input = qs(child, 'input');
        expect(input.getAttribute('aria-invalid')).to.equal('true');
        expect(input.hasAttribute('required')).to.equal(true);
        expect(input.getAttribute('minlength')).to.equal('3');
        expect(input.getAttribute('maxlength')).to.equal('63');
        expect(input.getAttribute('pattern')).to.equal('[-a-z0-9]+');
        const options = qsa(child, 'option');
        expect(options.length).to.equal(2);
        expect(options[0]?.getAttribute('label')).to.equal('Team');
        expect(options[0]?.getAttribute('value')).to.equal('t-45');
    });

    it('view-режим рендерит pill + field-pill-readonly-text', async () => {
        const el = await fixture<TestEl>(html`<platform-field type="string" mode="view" label="L" value="visible"></platform-field>`);
        expect(qs(shellRoot(el), '.field-pill')).to.exist;
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal('L');
        const inner = qs(shadow(el), 'platform-field-string');
        expect(qs(shadow(inner), '.field-pill-readonly-text').textContent).to.equal('visible');
    });

    it('hint property рисует <platform-help-hint> рядом с caption', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="string"
                mode="edit"
                .label=${'X'}
                .value=${'v'}
                .hint=${'tooltip text'}
            ></platform-field>
        `);
        const caption = qs(shellRoot(el), '.field-pill-caption');
        expect(qs(caption, '.field-pill-label').textContent).to.equal(el.label);
        const hint = qs(caption, 'platform-help-hint');
        expect(hint).to.exist;
        expect(hint.text).to.equal('tooltip text');
    });

    it('без hint — не рендерит <platform-help-hint>', async () => {
        const el = await fixture<TestEl>(html`<platform-field type="string" mode="edit" label="X" value=""></platform-field>`);
        expect(q(shellRoot(el), 'platform-help-hint')).to.be.null;
    });

    it('slot prefix: элемент с slot=prefix попадает в named slot', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" value="">
                <span slot="prefix" class="prefix-marker">P</span>
            </platform-field>
        `);
        const slotEl = qs(shadow(el), 'slot[name="prefix"]');
        expect(slotEl).to.exist;
        const assigned = slotEl.assignedElements().find((n: any) => n.classList.contains('prefix-marker'));
        expect(assigned).to.exist;
    });

    it('slot suffix: элемент с slot=suffix попадает в named slot', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="view" label="L" value="id1">
                <span slot="suffix" class="suffix-marker">S</span>
            </platform-field>
        `);
        const slotEl = qs(shadow(el), 'slot[name="suffix"]');
        expect(slotEl).to.exist;
        const assigned = slotEl.assignedElements().find((n: any) => n.classList.contains('suffix-marker'));
        expect(assigned).to.exist;
    });

    it('type=array: allowed_values — combobox и change.(detail as TestEl).value', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="array"
                mode="edit"
                .value=${[]}
                .config=${{ allowed_values: ['A', 'B'] }}
                .placeholder=${'Pick'}
            ></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-array');
        const sel = qs(shadow(inner), 'select[data-canon="combobox"]');
        expect(sel).to.exist;
        (sel as TestEl).value = 'A';
        const p = oneEvent(el, 'change');
        sel.dispatchEvent(new Event('change', { bubbles: true }));
        const ev = await p;
        expect((ev as CustomEvent).detail.value).to.deep.equal(['A']);
    });

    it('type=array: preserve_case на tag-input', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="array"
                mode="edit"
                .value=${[]}
                .config=${{ preserve_case: true }}
            ></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-array');
        const ti = qs(shadow(inner), 'tag-input');
        expect(ti.preserveCase).to.equal(true);
    });
});

describe('platform-field-string inputType', () => {
    const ALLOWED = ['text', 'email', 'password', 'url', 'tel', 'search'];

    for (const t of ALLOWED) {
        it(`inputType="${t}" рендерит <input type="${t}">`, async () => {
            const el = await fixture<TestEl>(html`
                <platform-field-string mode="edit" value="" .inputType=${t}></platform-field-string>
            `);
            const inp = qs(shadow(el), 'input.field-pill-input');
            expect(inp.getAttribute('type')).to.equal(t);
        });
    }

    it('inputType вне списка — fails fast в валидаторе', () => {
        const el = (document.createElement('platform-field-string') as TestEl);
        el.inputType = 'date';
        expect(() => el._resolvedInputType()).to.throw(/inputType/);
    });

    it('password в view-режиме маскирует значение', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-string mode="view" value="secret" .inputType=${'password'}></platform-field-string>
        `);
        const text = qs(shadow(el), '.field-pill-readonly-text').textContent;
        expect(text).to.match(/^•+$/);
    });
});

describe('platform-field-string base', () => {
    it('view mode без значения рендерит field-pill-empty', async () => {
        const el = await fixture<TestEl>(html`<platform-field-string mode="view" value=""></platform-field-string>`);
        expect(qs(shadow(el), '.field-pill-empty')).to.exist;
    });

    it('edit mode рендерит input и эмитит change', async () => {
        const el = await fixture<TestEl>(html`<platform-field-string mode="edit" value="x"></platform-field-string>`);
        const inp = qs(shadow(el), 'input.field-pill-input');
        const promise = oneEvent(el, 'change');
        (inp as TestEl).value = 'updated';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        const ev = await promise;
        expect((ev as CustomEvent).detail.value).to.equal('updated');
    });

    it('disabled пробрасывается на input', async () => {
        const el = await fixture<TestEl>(html`<platform-field-string mode="edit" value="x" ?disabled=${true}></platform-field-string>`);
        const inp = qs(shadow(el), 'input.field-pill-input');
        expect(inp.disabled).to.equal(true);
    });

    it('placeholder пробрасывается на input', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-string mode="edit" value="" .placeholder=${'hint here'}></platform-field-string>
        `);
        const inp = qs(shadow(el), 'input.field-pill-input');
        expect(inp.placeholder).to.equal('hint here');
    });

    it('повторный render с тем же value не сбрасывает caret', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-string mode="edit" value="read_f"></platform-field-string>
        `);
        const inp = qs(shadow(el), 'input.field-pill-input') as HTMLInputElement;
        inp.focus();
        inp.setSelectionRange(3, 3);
        el.requestUpdate();
        await elementUpdated(el);
        expect(inp.selectionStart).to.equal(3);
        expect(inp.selectionEnd).to.equal(3);
        expect(document.activeElement === inp || el.contains(document.activeElement)).to.equal(true);
    });
});

describe('platform-field-text', () => {
    it('view-mode рендерит field-pill-readonly-text', async () => {
        const el = await fixture<TestEl>(html`<platform-field-text mode="view" value="multi"></platform-field-text>`);
        expect(qs(shadow(el), '.field-pill-readonly-text').textContent).to.equal('multi');
    });

    it('edit-mode рендерит textarea.field-pill-textarea', async () => {
        const el = await fixture<TestEl>(html`<platform-field-text mode="edit" value=""></platform-field-text>`);
        const ta = qs(shadow(el), 'textarea.field-pill-textarea');
        expect(ta).to.exist;
    });
});

describe('platform-field-number', () => {
    it('рендерится в обоих режимах', async () => {
        const view = await fixture<TestEl>(html`<platform-field-number mode="view" value="42"></platform-field-number>`);
        expect(shadow(view)).to.exist;
        const edit = await fixture<TestEl>(html`<platform-field-number mode="edit" value="42"></platform-field-number>`);
        const inp = qs(shadow(edit), 'input.field-pill-input');
        expect(inp).to.exist;
        expect(inp.getAttribute('type')).to.equal('number');
    });
});

describe('platform-field-enum', () => {
    it('drops a pending click and keyboard focus when the open catalog changes', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum mode="edit" .config=${{ values: ['one', 'two'], allowBlank: false }}></platform-field-enum>
        `);
        const input = qs<HTMLInputElement>(shadow(el), 'input');
        let changed = false;
        el.addEventListener('change', () => { changed = true; });
        input.focus();
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
        await elementUpdated(el);
        const row = qs(shadow(el), '[data-enum-value="two"]');
        expect(input.getAttribute('aria-activedescendant')).to.equal(row.id);
        el.config = { values: ['one', { value: 'two', label: 'Two', disabledReason: 'Offline' }], allowBlank: false };
        row.click();
        await elementUpdated(el);
        expect(changed).to.equal(false);
        expect(input.hasAttribute('aria-activedescendant')).to.equal(false);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(changed).to.equal(false);
    });

    it('view: empty', async () => {
        const el = await fixture<TestEl>(html`<platform-field-enum mode="view" value=""></platform-field-enum>`);
        expect(qs(shadow(el), '.field-pill-empty')).to.exist;
    });

    it('view с массивом строк: chip отображает value', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum mode="view" value="a" .config=${{ values: ['a', 'b'] }}></platform-field-enum>
        `);
        expect(qs(shadow(el), '.enum-chip').textContent).to.equal('a');
    });

    it('view с массивом {value,label}: chip отображает label', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="view"
                value="active"
                .config=${{ values: [{ value: 'active', label: 'Активно' }, { value: 'archived', label: 'В архиве' }] }}
            ></platform-field-enum>
        `);
        expect(qs(shadow(el), '.enum-chip').textContent).to.equal('Активно');
    });

    it('edit: input получает pill-стили (transparent, наследованный шрифт)', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value="x"
                .config=${{ values: [{ value: 'x', label: 'X' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        expect(inp).to.exist;
        const cs = getComputedStyle(inp);
        expect(cs.backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        expect(cs.borderTopWidth).to.equal('0px');
        const chevron = qs(shadow(el), '.field-pill-enum-chevron');
        expect(getComputedStyle(chevron).position).to.equal('absolute');
    });

    it('edit: combobox и список label при фокусе', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value="x"
                .config=${{ values: [{ value: 'x', label: 'X-Label' }, { value: 'y', label: 'Y-Label' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        expect(inp).to.exist;
        inp.focus();
        await elementUpdated(el);
        const rowX = qs(shadow(el), '[data-enum-value="x"]');
        const rowY = qs(shadow(el), '[data-enum-value="y"]');
        expect(rowX).to.exist;
        expect(rowY).to.exist;
        expect(rowX.textContent.trim()).to.equal('X-Label');
        expect(rowY.textContent.trim()).to.equal('Y-Label');
    });

    it('edit: при открытии списка значение выделяется целиком, выбранная опция с галочкой', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value="a"
                .config=${{ values: [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input') as HTMLInputElement;
        inp.focus();
        await elementUpdated(el);
        await new Promise((resolve) => { window.setTimeout(resolve, 0); });
        expect(inp.selectionStart).to.equal(0);
        expect(inp.selectionEnd).to.equal(inp.value.length);
        const selected = qs(shadow(el), '.enum-option--selected');
        expect(selected).to.exist;
        expect(qs(selected, 'platform-icon.enum-option-check')).to.exist;
    });

    it('edit с массивом строк: data-enum-value совпадает с value опции', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum mode="edit" value="a" .config=${{ values: ['a', 'b'] }}></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(el);
        const rows = Array.from(qsa(shadow(el), '[data-enum-value]'));
        expect(rows.length).to.equal(3);
        expect(rows.some((li) => li.getAttribute('data-enum-value') === '')).to.equal(true);
        expect(rows.some((li) => li.getAttribute('data-enum-value') === 'a')).to.equal(true);
        expect(rows.some((li) => li.getAttribute('data-enum-value') === 'b')).to.equal(true);
    });

    it('edit: {value: "", label} без дублирующей синтетической пустой строки', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value=""
                .config=${{ values: [{ value: '', label: 'Default row' }, { value: 'x', label: 'X' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(el);
        const rows = Array.from(qsa(shadow(el), '[data-enum-value]'));
        expect(rows.length).to.equal(2);
        const emptyRow = rows.find((li) => li.getAttribute('data-enum-value') === '');
        expect(emptyRow!.textContent.trim()).to.equal('Default row');
        const xRow = rows.find((li) => li.getAttribute('data-enum-value') === 'x');
        expect(xRow!.textContent.trim()).to.equal('X');
    });

    it('edit: фильтрует опции при вводе', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value="a"
                .config=${{ values: [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(el);
        (inp as TestEl).value = 'Bet';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(el);
        const items = qsa(shadow(el), '[data-enum-value]');
        expect(items.length).to.equal(1);
        expect(items[0]!.getAttribute('data-enum-value')).to.equal('b');
    });

    it('edit: выбор опции испускает change', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum mode="edit" value="a" .config=${{ values: ['a', 'b'] }}></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(el);
        const p = oneEvent(el, 'change');
        const row = qs(shadow(el), '[data-enum-value="b"]');
        expect(row).to.exist;
        (row as TestEl).click();
        const ev = await p;
        expect((ev as CustomEvent).detail.value).to.equal('b');
    });

    it('edit: chevron после выбора открывает полный список без очистки текста', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-enum
                mode="edit"
                value="a"
                .config=${{ values: [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta' }] }}
            ></platform-field-enum>
        `);
        const inp = qs(shadow(el), 'input.field-pill-enum-input');
        inp.focus();
        await elementUpdated(el);
        (inp as TestEl).value = 'Bet';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(el);
        const change = oneEvent(el, 'change');
        qs(shadow(el), '[data-enum-value="b"]').click();
        await change;
        await elementUpdated(el);

        const chevron = qs(shadow(el), '.field-pill-enum-chevron');
        (chevron as TestEl).click();
        await elementUpdated(el);

        const values = Array.from(qsa(shadow(el), '[data-enum-value]'))
            .map((li) => li.getAttribute('data-enum-value'));
        expect(values).to.deep.equal(['', 'a', 'b']);
    });
});

describe('platform-field-boolean / date / array / object: smoke', () => {
    it('длинная подпись переносится без обрезки переключателя и переключает один раз', async () => {
        await ensureTokensLoaded();
        const label = 'Показывать в карточке агента как обязательный параметр для подключения приложения';
        const field = await fixture<TestEl>(html`
            <platform-field type="boolean" mode="edit" style="width:264px" .label=${label} .value=${false}></platform-field>
        `);
        const root = shadow(field);
        const row = qs(root, '.bool-row');
        const caption = qs(root, '.bool-label');
        const control = qs(shadow(qs(root, 'platform-field-boolean')), 'platform-switch');
        const toggle = qs(shadow(control), '[role=switch]');
        expect(toggle.getAttribute('aria-label')).to.equal(label);
        expect(toggle.getBoundingClientRect().width).to.be.greaterThan(0);
        expect(toggle.getBoundingClientRect().right).to.be.at.most(row.getBoundingClientRect().right + 1);
        expect(caption.getBoundingClientRect().right).to.be.at.most(toggle.getBoundingClientRect().left);
        const values: boolean[] = [];
        field.addEventListener('change', event => values.push((event as CustomEvent).detail.value));
        caption.click();
        await elementUpdated(control);
        expect(values).to.deep.equal([true]);
        toggle.click();
        await elementUpdated(control);
        expect(values).to.deep.equal([true, false]);
    });

    it('formats localized zone names in the browser without the IANA path', () => {
        expect(formatTimeZoneName('Europe/Moscow', 'ru')).to.equal('Москва');
        expect(formatTimeZoneName('Europe/Moscow', 'en')).to.include('Moscow');
        expect(formatTimeZoneName('UTC', 'ru')).to.equal('UTC');
    });

    it('keeps a foreign time zone and the local equivalent outside the picker', async () => {
        const zone = Intl.DateTimeFormat().resolvedOptions().timeZone === 'Europe/Moscow'
            ? 'America/New_York' : 'Europe/Moscow';
        const field = await fixture<TestEl>(html`<platform-field type="datetime" mode="edit"
            .config=${{ timezone: zone }} value="2026-12-31T23:30:00Z"></platform-field>`);
        const input = shadow(qs(shadow(field), 'platform-field-date'));
        const context = qs(input, '.clock-zone[title]');
        expect(context.title).to.equal(zone);
        expect(context.textContent).not.to.equal(zone);
        expect(qs(input, '.clock-zone:not([title])').textContent).to.match(/\d+:\d{2}/);
    });

    for (const type of ['date', 'datetime']) {
        it(`${type}: only optional fields offer Clear, including after a change of requirement`, async () => {
            const field = await fixture<TestEl>(html`<platform-field type=${type} mode="edit" required
                .config=${{ timezone: 'Europe/Moscow' }} label="Дата"></platform-field>`);
            const input = qs(shadow(field), 'platform-field-date');
            const picker = qs(shadow(input), 'platform-date-picker');
            const calendar = shadow(picker);
            qs<HTMLButtonElement>(calendar, '.trigger').click();
            await elementUpdated(picker);
            const actions = () => calendar.querySelectorAll('.footer-actions button').length;
            const requiredCount = type === 'date' ? 1 : 2;
            expect(actions()).to.equal(requiredCount);
            field.removeAttribute('required');
            await elementUpdated(field);
            expect(actions()).to.equal(requiredCount + 1);
            const changes: unknown[] = [];
            field.addEventListener('change', event => {
                if (event instanceof CustomEvent) changes.push(event.detail);
            });
            qs<HTMLButtonElement>(calendar, '.footer-actions button:nth-child(2)').click();
            expect(changes).to.deep.equal([{ value: null }]);
        });

        it(`${type}: передаёт форме только одно нормализованное значение при выборе и очистке`, async () => {
            const field = await fixture<TestEl>(html`<platform-field type=${type} .config=${{ timezone: 'Europe/Moscow' }} mode="edit" label="Дата"></platform-field>`);
            const input = qs(shadow(field), 'platform-field-date');
            const picker = qs(shadow(input), 'platform-date-picker');
            const changes: unknown[] = [];
            field.addEventListener('change', event => changes.push((event as CustomEvent).detail));
            const selected = type === 'date' ? '2026-12-13' : '2026-12-13T14:00';
            const expected = type === 'date' ? selected : '2026-12-13T11:00:00Z';
            for (const value of [selected, null]) {
                picker.dispatchEvent(new CustomEvent('change', {
                    detail: { value, mode: type, valueFormat: 'iso' }, bubbles: true, composed: true,
                }));
                await elementUpdated(field);
            }
            expect(changes).to.deep.equal([{ value: expected }, { value: null }]);
        });
    }

    it('boolean рендерится', async () => {
        const el = await fixture<TestEl>(html`<platform-field-boolean mode="view" .value=${true}></platform-field-boolean>`);
        expect(shadow(el)).to.exist;
    });

    it('date рендерится в view', async () => {
        const el = await fixture<TestEl>(html`<platform-field-date mode="view" value="2026-01-01"></platform-field-date>`);
        const locale = (getPlatformBus().getState() as Record<string, any>).i18n.locale;
        const expected = formatPlatformDate('2026-01-01', locale);
        expect(qs(shadow(el), '.field-pill-readonly-text').textContent).to.equal(expected);
    });

    it('array рендерится', async () => {
        const el = await fixture<TestEl>(html`<platform-field-array mode="view" .value=${['x', 'y']}></platform-field-array>`);
        expect(shadow(el)).to.exist;
    });

    it('object рендерится', async () => {
        const el = await fixture<TestEl>(html`<platform-field-object mode="view" .value=${{ a: 1 }}></platform-field-object>`);
        expect(qs(shadow(el), '.view-json')).to.exist;
    });

    it('external_refs view рендерит empty при отсутствии данных', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-external-refs mode="view" .value=${null}></platform-field-external-refs>
        `);
        expect(qs(shadow(el), '.field-pill-empty')).to.exist;
    });
});

describe('platform-field-shell', () => {
    it('caption is visible once above the control, with a named group', async () => {
        const el = await fixture<TestEl>(html`<platform-field-shell label="Name" editable></platform-field-shell>`);
        const caption = qs(shadow(el), '.field-pill-caption');
        expect(caption.textContent.trim()).to.equal('Name');
        expect(caption.nextElementSibling?.getAttribute('aria-label')).to.equal('Name');
    });

    it('an unnamed shell reserves no caption row', async () => {
        const el = await fixture<TestEl>(html`<platform-field-shell editable></platform-field-shell>`);
        expect(shadow(el).querySelector('.field-pill-caption')).to.equal(null);
    });

    it('error: field-pill--error + .field-pill-message[role=alert]', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-shell label="L" error="boom">
                <input type="text" class="field-pill-input" />
            </platform-field-shell>
        `);
        expect(qs(shadow(el), 'fieldset').classList.contains('field-pill--error')).to.equal(true);
        const msg = qs(shadow(el), '.field-pill-message');
        expect(msg).to.exist;
        expect(msg.getAttribute('role')).to.equal('alert');
        expect(msg.textContent).to.equal('boom');
    });

    it('disabled: field-pill--disabled', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-shell label="L" disabled>
                <input type="text" class="field-pill-input" />
            </platform-field-shell>
        `);
        expect(qs(shadow(el), 'fieldset').classList.contains('field-pill--disabled')).to.equal(true);
    });

    it('density вне списка — fails fast', async () => {
        const el = (document.createElement('platform-field-shell') as TestEl);
        el.density = 'huge';
        expect(() => el.willUpdate(new Map([['density', 'huge']]))).to.throw(/density/);
    });

    it('editable: клик по pill фокусирует slotted input', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-shell label="L" editable>
                <input type="text" class="field-pill-input" />
            </platform-field-shell>
        `);
        qs(shadow(el), 'fieldset').dispatchEvent(new MouseEvent('click', { bubbles: true }));
        const inp = qs(el!, 'input');
        expect(document.activeElement === inp || el.contains(document.activeElement)).to.equal(true);
    });

    it('не editable: клик по pill не забирает фокус', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field-shell label="L">
                <input type="text" class="field-pill-input" />
            </platform-field-shell>
        `);
        qs(shadow(el), 'fieldset').dispatchEvent(new MouseEvent('click', { bubbles: true }));
        expect(document.activeElement).to.not.equal(qs(el!, 'input'));
    });
});

describe('platform-field caption', () => {
    it('edit + пустое значение: подпись и пример видимы', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="string"
                mode="edit"
                label="Name"
                placeholder="type here"
                value=""
            ></platform-field>
        `);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
        const inp = qs(shadow(qs(shadow(el), 'platform-field-string')), 'input');
        expect(inp.placeholder).to.equal('type here');
    });

    it('edit + значение: подпись сохраняется, placeholder виден', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="string"
                mode="edit"
                label="Name"
                placeholder="type here"
                value="v"
            ></platform-field>
        `);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
        const inp = qs(shadow(qs(shadow(el), 'platform-field-string')), 'input');
        expect(inp.placeholder).to.equal('type here');
    });

    it('view-режим: подпись сохраняется', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="view" label="Name" value=""></platform-field>
        `);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal('Name');
    });

    it('enum: value="" с явной опцией — выбор по умолчанию', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="enum"
                mode="edit"
                label="Профиль"
                .value=${''}
                .config=${{ values: [{ value: '', label: 'Наследовать' }, { value: 'x', label: 'X' }] }}
            ></platform-field>
        `);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
        const inner = qs(shadow(el), 'platform-field-enum');
        const inp = qs(shadow(inner), 'input.field-pill-enum-input') as HTMLInputElement;
        expect(inp.value).to.equal('Наследовать');
    });

    it('enum: value="" с синтетической пустой опцией — «—» тоже текст', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field
                type="enum"
                mode="edit"
                label="Профиль"
                .value=${''}
                .config=${{ values: ['a', 'b'] }}
            ></platform-field>
        `);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
    });

    it('ввод текста без родительского ребиндинга .value: подпись сохраняется', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" label="Name" value=""></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-string');
        const inp = qs(shadow(inner), 'input');
        inp.value = 'typed';
        inp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        await elementUpdated(el);
        expect(el.value).to.equal('typed');
        await elementUpdated(el);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
    });

    it('blur после ввода: подпись остаётся видимой', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" label="Name" value=""></platform-field>
        `);
        const inner = qs(shadow(el), 'platform-field-string');
        const inp = qs(shadow(inner), 'input');
        inp.dispatchEvent(new FocusEvent('focusin', { bubbles: true, composed: true }));
        inp.value = 'typed';
        inp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
        inp.dispatchEvent(new FocusEvent('focusout', { bubbles: true, composed: true }));
        await elementUpdated(el);
        await new Promise((r) => setTimeout(r, 20));
        await elementUpdated(el);
        expect(qs(shellRoot(el), '.field-pill-label').textContent).to.equal(el.label);
    });

    it('number rejects fractional integer and preserves the draft', async () => {
        const el = await fixture<TestEl>(html`<platform-field type="integer" mode="edit" label="Count"></platform-field>`);
        const input = qs(shadow(qs(shadow(el), 'platform-field-number')), 'input');
        input.value = '1.7';
        input.dispatchEvent(new InputEvent('input'));
        await elementUpdated(el);
        expect(el.value).to.equal(null);
        expect(input.value).to.equal('1.7');
        input.value = '0';
        input.dispatchEvent(new InputEvent('input'));
        await elementUpdated(el);
        expect(el.value).to.equal(0);
    });

    it('enum separates keyboard highlight, cancel and commit', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="enum" mode="edit" label="Status" .value=${'a'}
                .config=${{ values: ['a', 'b'] }}></platform-field>`);
        const field = qs(shadow(el), 'platform-field-enum');
        const input = qs(shadow(field), 'input');
        const key = async (value: string) => {
            input.dispatchEvent(new KeyboardEvent('keydown', { key: value, bubbles: true }));
            await elementUpdated(field);
        };
        input.focus();
        await key('End');
        expect(input.getAttribute('aria-activedescendant')).to.equal(qs(shadow(field), '[data-active]').id);
        expect(el.value).to.equal('a');
        await key('Escape');
        expect(shadow(field).activeElement).to.equal(input);
        await key('ArrowDown');
        await key('End');
        await key('Enter');
        expect(el.value).to.equal('b');
    });

    it('error property: field-pill--error + сообщение под полем', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" label="Name" value="" .error=${'required'}></platform-field>
        `);
        const fs = qs(shellRoot(el), 'fieldset');
        expect(fs.classList.contains('field-pill--error')).to.equal(true);
        const msg = qs(shellRoot(el), '.field-pill-message');
        expect(msg).to.exist;
        expect(msg.textContent).to.equal('required');
    });

    it('editable: клик по pill прокидывает фокус во вложенный input', async () => {
        const el = await fixture<TestEl>(html`
            <platform-field type="string" mode="edit" label="Name" value=""></platform-field>
        `);
        qs(shellRoot(el), 'fieldset').dispatchEvent(new MouseEvent('click', { bubbles: true }));
        const inp = qs(shadow(qs(shadow(el), 'platform-field-string')), 'input');
        expect(document.activeElement === inp || el.contains(document.activeElement)).to.equal(true);
    });
});
