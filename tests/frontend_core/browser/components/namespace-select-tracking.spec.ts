import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { sendKeys, setViewport } from '@web/test-runner-commands';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { workspaceOptions } from '@platform/lib/components/layout/platform-sidebar-namespace-select.js';
import { ensureTokensLoaded, q, qs, qsa, searchControl, shadow, type TestEl } from '../helpers/dom.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

const options = workspaceOptions([
    { name: 'native-ui', title: 'НАТИВНОСТЬ UI' },
    { name: 'design', title: 'Дизайн' },
    { name: 'ops', title: 'Операции' },
    { name: 'docs', title: 'Документы' },
], 'team');

async function mount(inline = false) {
    const el = await fixture<TestEl>(html`
        <platform-sidebar-namespace-select style="max-width: 240px" label="Пространство"
            company-id="team" value="native-ui" .options=${options} ?inline=${inline}
            all-label="Все пространства" edit-title="Изменить пространство" add-title="Создать пространство"
        ></platform-sidebar-namespace-select>
    `);
    await elementUpdated(el);
    return el;
}

function trigger(el: TestEl) { return qs<HTMLButtonElement>(shadow(el), '.trigger'); }
function search(el: TestEl) {
    const input = searchControl(q(shadow(el), 'platform-modal-search-field'));
    if (!input) throw new Error('Workspace search input missing');
    return input;
}
function menu(el: TestEl) { return shadow(qs(shadow(el), 'platform-menu')); }
function pick(el: TestEl, name: string) { return qs(menu(el), `[data-menu-item="${name}"]`); }
async function open(el: TestEl) {
    trigger(el).click();
    await waitUntil(() => q(shadow(el), 'platform-popover')?.matches(':popover-open')
        && searchControl(q(shadow(el), 'platform-modal-search-field')), 'picker open', { timeout: 5000 });
    await elementUpdated(el);
}
async function typeQuery(el: TestEl, value: string) {
    const input = search(el);
    input.value = value;
    input.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }));
    await elementUpdated(el);
}
function changes(el: TestEl) {
    const values: string[] = [];
    el.addEventListener('change', event => values.push((event as CustomEvent).detail.value));
    return values;
}

describe('workspace switcher', function () {
    this.timeout(25000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale: 'ru', bundle: { ...platformRu, platform: platformRu },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'platform' }, { source: 'system' });
        await setViewport({ width: 390, height: 720 });
        document.documentElement.dataset.theme = 'light';
        document.body.style.cssText = 'margin:0;padding:10px;background:var(--bg-primary);color:var(--text-primary);font-family:var(--font-sans)';
    });
    afterEach(() => {
        fixtureCleanup();
        delete document.documentElement.dataset.theme;
        document.body.removeAttribute('style');
    });

    it('keeps only a transparent title and chevron, then offers immediate selection with equal action targets', async () => {
        const el = await mount();
        const values = changes(el);
        const button = trigger(el);
        expect(button.textContent?.trim()).to.equal('НАТИВНОСТЬ UI');
        expect(getComputedStyle(button).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        expect(getComputedStyle(button).boxShadow).to.equal('none');
        expect(q(shadow(el), 'platform-field, .label, .commands')).to.equal(null);
        await open(el);
        expect(button.getAttribute('aria-expanded')).to.equal('true');
        expect(pick(el, 'native-ui').getAttribute('aria-checked')).to.equal('true');
        expect(qsa(menu(el), '[role="menuitemradio"]')).to.have.length(5);
        const commands = qsa(shadow(el), '.commands button');
        expect(commands).to.have.length(2);
        for (const command of commands) expect(getComputedStyle(command).borderRadius).to.equal('8px');
        for (const target of [commands, commands.map(command => qs(command, '.command-icon'))]) {
            const boxes = target.map(item => item.getBoundingClientRect());
            expect(boxes[0]!.width).to.be.greaterThan(0);
            expect(boxes[0]!.width).to.equal(boxes[1]!.width);
            expect(boxes[0]!.height).to.equal(boxes[1]!.height);
            expect(boxes[0]!.left).to.equal(boxes[1]!.left);
        }
        const icons = commands.map(command => shadow(qs(command, 'platform-icon')));
        await waitUntil(() => icons.every(icon => q(icon, 'svg path')), 'action glyphs');
        const [edit, plus] = icons.map(icon => qs(icon, 'svg path').getBoundingClientRect());
        expect(edit!.width).to.be.closeTo(plus!.width, 0.5);
        expect(edit!.height).to.be.closeTo(plus!.height, 0.5);
        if (matchMedia('(pointer: coarse)').matches) {
            expect(search(el).matches(':focus')).to.equal(false);
            for (const target of [button, ...commands, pick(el, 'ops')]) {
                expect(target.offsetHeight).to.be.at.least(48);
            }
        }
        pick(el, 'design').click();
        await elementUpdated(el);
        expect(values).to.deep.equal(['design']);
        expect(button.matches(':focus')).to.be.true;
        expect(button.textContent?.trim()).to.equal('НАТИВНОСТЬ UI');
        el.value = 'design';
        await elementUpdated(el);
        expect(button.textContent?.trim()).to.equal('Дизайн');
    });

    it('filters by title and address without committing text on blur, Enter during IME or Escape', async () => {
        const el = await mount();
        const values = changes(el);
        await open(el);
        if (!matchMedia('(pointer: coarse)').matches) await waitUntil(() => search(el).matches(':focus'));
        search(el).focus();
        await typeQuery(el, '  оПеР  ');
        expect(qsa(menu(el), 'button')).to.have.length(1);
        expect(pick(el, 'ops').textContent).to.include('Операции');
        search(el).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, composed: true }));
        expect(values).to.deep.equal([]);
        await typeQuery(el, 'missing');
        expect(qsa(menu(el), 'button')).to.have.length(0);
        await sendKeys({ press: 'Enter' });
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !el.expanded);
        expect(values).to.deep.equal([]);
        expect(trigger(el).matches(':focus')).to.be.true;
        await open(el);
        expect(search(el).value).to.equal('');
        search(el).focus();
        await typeQuery(el, 'OPS');
        await sendKeys({ press: 'Enter' });
        expect(values).to.deep.equal(['ops']);
    });

    it('keeps the current workspace visible and distinguishes identical titles before selection', async () => {
        const el = await mount();
        const values = changes(el);
        el.options = [
            { name: 'sales_west', title: 'Продажи' },
            { name: 'sales', title: 'Продажи' },
            { name: 'native-ui', title: 'НАТИВНОСТЬ UI' },
        ];
        await open(el);
        expect(qsa(menu(el), 'button')[1]).to.equal(pick(el, 'native-ui'));
        expect(qs(pick(el, 'sales_west'), '.description').textContent).to.equal('sales_west');
        pick(el, 'native-ui').click();
        await elementUpdated(el);
        expect(values).to.deep.equal([]);
        await open(el);
        await typeQuery(el, 'sales west');
        expect(qsa(menu(el), 'button')).to.have.length(1);
        await typeQuery(el, 'sales');
        expect(qsa(menu(el), 'button')[0]).to.equal(pick(el, 'sales'));
        search(el).focus();
        await sendKeys({ press: 'Enter' });
        expect(values).to.deep.equal(['sales']);
    });

    it('uses keyboard navigation and rejects a stale row when a workspace is removed', async () => {
        const el = await mount();
        const values = changes(el);
        await open(el);
        const stale = pick(el, 'design');
        el.options = options.filter(item => item.name !== 'design');
        stale.click();
        await elementUpdated(el);
        expect(values).to.deep.equal([]);
        search(el).focus();
        await sendKeys({ press: 'ArrowUp' });
        await waitUntil(() => pick(el, 'docs').matches(':focus'));
        await sendKeys({ press: 'Home' });
        await sendKeys({ press: 'Enter' });
        expect(values).to.deep.equal(['']);
    });

    it('keeps edit and create separate from selection and closes on company changes', async () => {
        const el = await mount();
        const values = changes(el);
        const requests: string[] = [];
        for (const name of ['edit', 'add']) {
            el.addEventListener(`${name}-request`, () => requests.push(name));
            await open(el);
            qs(shadow(el), `[data-command="${name}"]`).click();
            await elementUpdated(el);
            expect(el.expanded).to.be.false;
        }
        expect(requests).to.deep.equal(['edit', 'add']);
        await open(el);
        await typeQuery(el, 'sales');
        el.companyId = 'other';
        await elementUpdated(el);
        expect(el.expanded).to.be.false;
        expect(el.query).to.equal('');
        el.disabled = true;
        await elementUpdated(el);
        trigger(el).click();
        expect(el.expanded).to.be.false;
        expect(values).to.deep.equal([]);
    });

    it('renders the same search inside a sheet and distinguishes failure from empty results', async () => {
        const el = await mount(true);
        el.allLabel = '';
        el.addTitle = '';
        el.editTitle = '';
        await elementUpdated(el);
        expect(q(shadow(el), '.trigger, platform-popover')).to.equal(null);
        expect(qsa(menu(el), 'button')).to.have.length(4);
        const values = changes(el);
        await typeQuery(el, 'диз');
        pick(el, 'design').click();
        expect(values).to.deep.equal(['design']);
        el.failed = true;
        await elementUpdated(el);
        expect(q(shadow(el), 'platform-menu')).to.equal(null);
        let retries = 0;
        el.addEventListener('retry-request', () => retries++);
        qs(shadow(el), '[role="alert"] button').click();
        expect(retries).to.equal(1);
        el.failed = false;
        el.options = [];
        await elementUpdated(el);
        expect(qs(shadow(el), '[role="status"]').textContent?.trim()).to.equal(el.t('workspace_switcher.empty', null, 'platform'));
    });

    it('keeps long names inside the viewport and omits private and technical namespaces', async () => {
        await setViewport({ width: 320, height: 560 });
        const el = await mount();
        el.allLabel = '';
        el.options = workspaceOptions([
            { name: 'native-ui', title: 'Длинноеназвание'.repeat(5) },
            { name: 'private', kind: 'personal' }, { name: 'sys', kind: 'technical' },
            { name: 'foreign', company_id: 'other' },
        ], 'team');
        await elementUpdated(el);
        expect(trigger(el).getBoundingClientRect().width).to.be.at.most(el.clientWidth);
        await open(el);
        expect(qsa(menu(el), 'button')).to.have.length(1);
        const panel = qs(shadow(el), '.panel');
        expect(panel.scrollWidth).to.be.at.most(panel.clientWidth);
        expect(panel.getBoundingClientRect().right).to.be.at.most(innerWidth);
        pick(el, 'native-ui').click();
        await elementUpdated(el);
        expect(el.expanded).to.be.false;
    });
});
