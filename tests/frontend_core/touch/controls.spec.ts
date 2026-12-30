import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated, waitUntil } from '../browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../browser/helpers/reset.js';
import { ensureTokensLoaded, qs, qsa, settleAnimations, shadow, type TestEl } from '../browser/helpers/dom.js';
import { CoreEvents, getPlatformBus, platformFileCreateOp } from '@platform/lib/events/index.js';
import { worktrackerWorkItemFactories } from '@platform/lib/events/resources/work-items.resource.js';
import { accountDeletionOp } from '@platform/lib/events/resources/account-deletion.resource.js';
import '@platform/lib/components/platform-account-deletion.js';
import { catalogsResource } from '../../../apps/office/ui/events/resources/catalogs.resource.js';
import { documentUploadOp } from '../../../apps/office/ui/events/resources/documents.resource.js';
import documents from '../../../core/i18n/translations/ru/documents.json' with { type: 'json' };
import form_modal from '../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import '../../../apps/office/ui/modals/document-upload-modal.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-work-item-badge.js';
import '@platform/lib/components/platform-file-row.js';
import '@platform/lib/components/platform-file-card.js';
import '../../../apps/office/ui/components/office-file-details-panel.js';
import '../../../apps/office/ui/components/office-file-toolbar.js';
import '@platform/lib/components/layout/platform-sidebar-nav-tree.js';
import '@platform/lib/components/platform-services-launcher.js';
import '@platform/lib/components/platform-mail-calendar-rail.js';
import '@platform/lib/components/platform-picker-card.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/fields/platform-field.js';

async function viewport(width = 320, height = 568): Promise<void> {
    if (innerWidth !== width || innerHeight !== height) await setViewport({ width, height });
}

async function tap(control: HTMLElement): Promise<void> {
    const r = control.getBoundingClientRect();
    await executeServerCommand('tap-control', { x: r.left + r.width / 2, y: r.top + r.height / 2 });
}

function checkTargets(container: HTMLElement, ...targets: HTMLElement[]): void {
    const rects = targets.map(el => el.getBoundingClientRect());
    for (const [index, rect] of rects.entries()) {
        const label = targets[index]?.outerHTML.slice(0, 90);
        expect(rect.width, label).to.be.at.least(48);
        expect(rect.height, label).to.be.at.least(48);
        expect(rect.left, label).to.be.at.least(0);
        expect(rect.right, label).to.be.at.most(innerWidth);
        for (const other of rects.slice(index + 1)) {
            const separated = rect.right <= other.left || other.right <= rect.left
                || rect.bottom <= other.top || other.bottom <= rect.top;
            expect(separated, label).to.be.true;
        }
    }
    expect(container.scrollWidth).to.be.at.most(container.clientWidth);
}

describe('Touch controls', () => {
    beforeEach(async function () {
        // The first WebKit page loads the shared token stylesheet before any gesture.
        this.timeout(15_000);
        resetPlatformState();
        bootstrapTestBus({ factories: [platformFileCreateOp, documentUploadOp, catalogsResource, accountDeletionOp, ...worktrackerWorkItemFactories] });
        await ensureTokensLoaded();
        document.body.style.margin = '0';
        expect(matchMedia('(pointer: coarse)').matches).to.be.true;
    });

    it('opens and collapses the account request on the first tap without submitting it', async () => {
        await viewport();
        const host = await fixture<TestEl>(html`<platform-account-deletion></platform-account-deletion>`);
        const root = shadow(host);
        const details = qs<HTMLDetailsElement>(root, 'details');
        const summary = qs(root, 'summary');
        checkTargets(host, summary);
        await tap(summary);
        await waitUntil(() => details.open);
        expect(qs(root, 'platform-button').disabled).to.be.true;
        checkTargets(host, summary);
        await tap(summary);
        await waitUntil(() => !details.open);
    });

    it('keeps the editable field and its adjacent command aligned at touch size for every density', async () => {
        await viewport();
        const densities = ['default', 'compact', 'dense'];
        const rows = await fixture<TestEl>(html`<div>
            ${densities.map(density => html`
                <div style="display:flex;align-items:center;gap:8px">
                    <platform-field style="flex:1;min-width:0" type="string" mode="edit"
                        aria-label="Вопрос" pill-density=${density}></platform-field>
                    <platform-button density=${density}>Спросить</platform-button>
                </div>`)}
        </div>`);
        const items = qsa(rows, ':scope > div');
        expect(items).to.have.length(densities.length);
        for (const row of items) {
            const shell = qs(shadow(qs(row, 'platform-field')), 'platform-field-shell');
            const field = qs(shadow(shell), 'fieldset');
            const button = qs(shadow(qs(row, 'platform-button')), 'button');
            checkTargets(row, field, button);
            expect(field.getBoundingClientRect().height).to.equal(button.getBoundingClientRect().height);
        }
    });

    it('opens a compact linked task once on the first tap without a hover preview', async () => {
        await viewport();
        const opened: unknown[] = [];
        getPlatformBus().subscribeAny(event => {
            if (event.type === CoreEvents.UI_MODAL_OPEN) opened.push(event.payload);
        });
        const item = { work_item_id: 'review', title: 'Согласовать договор поставки с новым контрагентом', state: 'open' };
        const badge = await fixture<TestEl>(html`
            <platform-work-item-badge size="sm" interactive .item=${item}
                source="flows"></platform-work-item-badge>
        `);
        const root = shadow(badge);
        const button = qs(root, 'button');
        checkTargets(badge, button);
        await tap(button);
        await elementUpdated(badge);
        expect(opened).to.deep.equal([{ kind: 'platform.work_item', props: { workItemId: item.work_item_id, source: 'flows' } }]);
        expect(qs(root, 'platform-work-item-preview').hasAttribute('preview-open')).to.be.false;
    });

    it('keeps embedded date and tag controls tappable at dense spacing', async () => {
        await viewport();
        const row = await fixture<HTMLElement>(html`<div style="display:flex">
            <platform-field type="date" mode="edit" aria-label="Дата" pill-embed required
                pill-density="dense" .value=${'2026-12-24'}></platform-field>
            <platform-field type="array" mode="edit" aria-label="Теги" pill-embed
                pill-density="dense" .value=${[]}></platform-field>
        </div>`);
        const date = shadow(qs(shadow(qs(row, '[type=date]')), 'platform-field-date'));
        const picker = shadow(qs(date, 'platform-date-picker'));
        const trigger = qs(picker, '.trigger');
        const array = shadow(qs(shadow(qs(row, '[type=array]')), 'platform-field-array'));
        const tags = shadow(qs(array, 'tag-input'));
        checkTargets(row, trigger, qs(tags, '.tag-container'));
        expect(parseFloat(getComputedStyle(qs(tags, 'input')).fontSize)).to.be.at.least(16);
        await tap(trigger);
        await waitUntil(() => Boolean(picker.querySelector('.day-btn.selected')));
        expect(picker.querySelectorAll('.footer-actions button').length).to.equal(1);
    });

    it('removes just the tapped tag and leaves the next entry ready at 320px', async function () {
        this.timeout(15000);
        await viewport();
        const field = await fixture<TestEl>(html`<platform-field type="array" label="Теги" mode="edit"
            .value=${['q4-plan', 'Mobile', 'ПроектированиеИнтерфейсовДляМобильныхУстройств']}></platform-field>`);
        const array = qs(shadow(field), 'platform-field-array');
        const root = shadow(qs(shadow(array), 'tag-input'));
        const buttons = qsa(root, '.tag-remove');
        expect(buttons).to.have.length(3);
        checkTargets(field, ...buttons);
        const changes: unknown[] = [];
        field.addEventListener('change', event => changes.push((event as CustomEvent).detail.value));
        await tap(buttons[1]!);
        await elementUpdated(field);
        expect(changes).to.deep.equal([['q4-plan', 'ПроектированиеИнтерфейсовДляМобильныхУстройств']]);
        expect(root.activeElement).to.equal(qs(root, 'input'));
        checkTargets(field, ...qsa(root, '.tag-remove'));
    });

    it('keeps picking, removing and submitting a file separate on a narrow sheet', async function () {
        this.timeout(20000);
        await viewport();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { documents, form_modal } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'documents' });
        const modal = await fixture<TestEl>(html`<office-document-upload-modal open catalogId="team"></office-document-upload-modal>`);
        try {
            const root = shadow(modal);
            const input = qs(root, 'input[type="file"]');
            const trigger = qs(root, '.drop-zone');
            let picks = 0;
            input.addEventListener('click', (event: Event) => {
                event.preventDefault();
                picks++;
                const data = new DataTransfer();
                data.items.add(new File(['abc'], 'Документ с длинным именем.pdf'));
                input.files = data.files;
                input.dispatchEvent(new Event('change'));
            });
            await document.fonts.ready;
            await settleAnimations(qs(root, '.modal'));
            const header = qs(root, '.modal-header');
            const controls = qsa(header, '.header-btn').filter(button => button.getBoundingClientRect().width > 0);
            expect(controls.length).to.be.greaterThan(0);
            checkTargets(header, ...controls);
            await tap(trigger);
            await waitUntil(() => root.querySelector('.remove'), 'selected file');
            const remove = qs(root, '.remove');
            const save = qs(shadow(qs(root, 'platform-button[variant="primary"]')), 'button');
            const cancel = qs(shadow(qs(root, 'platform-button[variant="ghost"]')), 'button');
            await document.fonts.ready;
            await settleAnimations(qs(root, '.modal'));
            checkTargets(qs(root, '.form-grid'), trigger, remove, cancel, save);
            expect(save.disabled).to.be.false;
            expect(save.getBoundingClientRect().bottom).to.be.at.most(innerHeight);
            await tap(remove);
            await waitUntil(() => !root.querySelector('.remove') && save.disabled, 'queue empty');
            expect(picks).to.equal(1);
        } finally {
            modal.remove();
        }
    });

    it('uses separate touch targets for a document, checkbox and menu at the bottom edge', async function () {
        this.timeout(20000);
        await viewport();
        const stage = await fixture<TestEl>(html`
            <section style="display:grid;position:fixed;bottom:0;inset-inline:0;gap:8px">
                <platform-file-card action="browse" selectable file-name="Quarterly report.pdf">
                    <office-entry-actions-menu slot="actions"></office-entry-actions-menu>
                </platform-file-card>
                <platform-file-row action="browse" selectable file-name="Marketing plan.pdf">
                    <office-entry-actions-menu slot="actions"></office-entry-actions-menu>
                </platform-file-row>
            </section>`);
        for (const entry of stage.children) {
            const events: string[] = [];
            for (const type of ['select-toggle', 'open', 'action']) entry.addEventListener(type, () => events.push(type));
            const menu = qs(entry, 'office-entry-actions-menu');
            const trigger = qs(shadow(menu), 'button');
            const label = qs(shadow(entry), 'label');
            const title = qs(shadow(entry), 'button.file-name');
            checkTargets(stage, label, trigger);
            expect(title.getBoundingClientRect().right).to.be.at.most(trigger.getBoundingClientRect().left
                + (entry.localName === 'platform-file-card' ? trigger.offsetWidth : 0));
            await tap(label);
            await tap(trigger);
            await waitUntil(() => !!shadow(menu).querySelector('platform-popover:popover-open'));
            const layer = qs(shadow(menu), 'platform-popover');
            await settleAnimations(qs(shadow(layer), '.surface'));
            const commands = qs(shadow(menu), 'platform-menu');
            const rename = qs(shadow(commands), '[data-menu-item=rename]');
            const actions = Array.from(shadow(commands).querySelectorAll('button'));
            checkTargets(commands, ...actions);
            expect(commands.getBoundingClientRect().bottom).to.be.at.most(innerHeight);
            expect(commands.getBoundingClientRect().top).to.be.at.least(0);
            await tap(rename);
            expect(events).to.deep.equal(['select-toggle', 'action']);
            expect(trigger.getAttribute('aria-expanded')).to.equal('false');
            await tap(title);
            expect(events).to.deep.equal(['select-toggle', 'action', 'open']);
        }
    });

    it('keeps a multiline record title and the same actions through a width change', async function () {
        this.timeout(15_000);
        await viewport(390, 844);
        const host = await fixture<TestEl>(html`
            <page-header style="margin-inline:16px" title="Quarterly target moved to 420 units">
                <platform-button slot="actions" icon="check" aria-label="Save"></platform-button>
                <platform-button slot="actions" icon="close" aria-label="Cancel"></platform-button>
                <platform-button slot="actions" icon="trash" aria-label="Delete"></platform-button>
            </page-header>`);
        const root = shadow(host);
        const title = qs(root, '.title');
        const trigger = qs(root, '.more');
        const save = qs(shadow(qs(host, '[icon="check"]')), 'button');
        const cancel = qs(host, '[icon="close"]');
        await document.fonts.ready;
        for (const width of [390, 320, 390]) {
            await viewport(width, 844);
            await waitUntil(() => trigger.hidden === (width === 390) && cancel.slot === (width === 390 ? 'actions' : 'overflow'));
            expect(title.scrollWidth).to.be.at.most(title.clientWidth + 1);
            expect(title.scrollHeight).to.be.at.most(title.clientHeight + 1);
            expect(title.getBoundingClientRect().right).to.be.at.most(save.getBoundingClientRect().left);
            checkTargets(host, save, trigger.hidden ? qs(shadow(cancel), 'button') : trigger);
        }
    });

    it('keeps both file views tappable and exposes overflow labels at 320px', async function () {
        this.timeout(15000);
        await viewport();
        const toolbar = await fixture<TestEl>(html`<office-file-toolbar page-title="Documents"
            style="width:304px" content-search-available></office-file-toolbar>`);
        const root = shadow(toolbar);
        const header = shadow(qs(root, 'page-header'));
        const more = qs(header, '.more');
        const views = qs(root, '.view-toggle');
        const upload = qs(root, 'platform-button[icon="upload"]');
        const create = qs(root, 'platform-button[icon="plus"]');
        const refresh = qs(root, 'platform-button[icon="refresh"]');
        await waitUntil(() => !more.hidden && upload.slot === 'overflow' && create.slot === 'overflow', 'compact toolbar');
        expect(refresh.slot).to.equal('more');
        expect(views.slot).to.equal('actions');
        const list = qs(shadow(views), 'button[aria-pressed=true]');
        const grid = qs(shadow(views), 'button[aria-pressed=false]');
        checkTargets(toolbar, list, grid, more);
        const events: string[] = [];
        toolbar.addEventListener('view-change', e => events.push((e as CustomEvent).detail.viewMode));
        await tap(grid);
        await tap(more);
        await waitUntil(() => more.getAttribute('aria-expanded') === 'true', 'more actions');
        await settleAnimations(qs(shadow(qs(header, 'platform-popover')), '.surface'));
        const commands = [upload, create, refresh].map(host => qs(shadow(host), 'button'));
        for (const command of commands) {
            const label = qs(command, '.command-label');
            expect(label.textContent?.trim()).to.be.ok;
            expect(label.textContent).to.equal(command.getAttribute('aria-label'));
            expect(label.getBoundingClientRect().width).to.be.greaterThan(0);
        }
        checkTargets(toolbar, ...commands);
        toolbar.addEventListener('upload', () => events.push('upload'));
        await tap(commands[0]!);
        await waitUntil(() => events.includes('upload'), 'upload tap');
        expect(events).to.deep.equal(['grid', 'upload']);
    });

    it('keeps inspector commands independent on a narrow screen', async function () {
        this.timeout(15000);
        await viewport();
        const date = '2026-01-01T00:00:00Z';
        const file = { file_id: 'test', file_category: 'pdf', title: 'Quarterly report.pdf', file_size: 1250,
            created_at: date, updated_at: date, created_by_user_id: 'u1', file_expires_at: null };
        const panel = await fixture<TestEl>(html`<office-file-details-panel style="width:100%;min-width:0;height:100vh"
            .document=${file}></office-file-details-panel>`);
        const root = shadow(panel);
        const more = qs(root, 'office-entry-actions-menu');
        const trigger = qs(shadow(more), 'button');
        const close = qs(root, '.close-btn');
        const star = qs(root, '.favorite');
        checkTargets(panel, close, qs(root, '.btn-primary'), qs(root, '.btn-secondary:not(.favorite)'), star, trigger);
        const actions: string[] = [];
        panel.addEventListener('action', e => actions.push((e as CustomEvent).detail.action));
        await document.fonts.ready;
        await settleAnimations(star);
        await tap(star);
        await waitUntil(() => actions.includes('toggle-starred'), 'favorite tap');
        await tap(trigger);
        await elementUpdated(more);
        const menu = shadow(qs(shadow(more), 'platform-menu'));
        const layer = qs(shadow(more), 'platform-popover');
        await settleAnimations(qs(shadow(layer), '.surface'));
        expect(menu.querySelectorAll('button.item').length).to.equal(2);
        await tap(qs(menu, '[data-menu-item="rename"]'));
        expect(actions).to.deep.equal(['toggle-starred', 'rename']);
    });

    it('keeps tablet sidebar targets separate and activates just the touched route', async function () {
        this.timeout(15000);
        await viewport(820, 1000);
        const picks: string[] = [];
        const nodes = [
            { id: 'tasks', routeKey: 'tasks', icon: 'checklist', label: 'Tasks' },
            { id: 'inbox', routeKey: 'inbox', icon: 'mail', label: 'Inbox' },
        ];
        const tree = await fixture<TestEl>(html`
            <platform-sidebar-nav-tree .nodes=${nodes} active-item-id="tasks"
                @pick=${(e: CustomEvent) => picks.push(e.detail.routeKey)}>
            </platform-sidebar-nav-tree>`);
        for (const collapsed of [true, false]) {
            tree.collapsed = collapsed;
            tree.style.width = collapsed ? '56px' : '240px';
            await elementUpdated(tree);
            const tasks = qs(shadow(tree), '[data-route-key=tasks]');
            const inbox = qs(shadow(tree), '[data-route-key=inbox]');
            checkTargets(tree, tasks, inbox);
            expect(tasks.getAttribute('aria-current')).to.equal('page');
            await tap(collapsed ? inbox : tasks);
        }
        expect(picks).to.deep.equal(['inbox', 'tasks']);
    });

    for (const theme of ['light', 'dark']) {
        for (const width of [320, 390]) {
            it(`${theme} / ${width} – service targets stay separate, disabled tiles stay inert`, async function () {
                this.timeout(15000);
                await viewport(width, 844);
                document.documentElement.dataset.theme = theme;
                const picked: string[] = [];
                const stage = await fixture<TestEl>(html`
                    <section style="box-sizing:border-box;padding:12px;background:var(--bg-primary);color:var(--text-primary);font-family:var(--font-sans)">
                        <platform-services-launcher navigate-mode="event-only"
                            .includeServiceIds=${['frontend', 'networkle', 'sync', 'wiki', 'worktracker', 'flows', 'stock']}
                            .disabledById=${{ stock: true }}
                            @service-launch=${(e: CustomEvent) => picked.push(e.detail.serviceId)}>
                        </platform-services-launcher>
                        <platform-mail-calendar-rail inline show-settings></platform-mail-calendar-rail>
                    </section>`);
                const services = shadow(qs(stage, 'platform-services-launcher'));
                const rail = shadow(qs(stage, 'platform-mail-calendar-rail'));
                const tiles = Array.from(services.querySelectorAll('button'));
                const actions = Array.from(rail.querySelectorAll('button'));
                expect(tiles).to.have.length(7);
                expect(actions).to.have.length(3);
                await Promise.all(Array.from(services.querySelectorAll('img'), img => img.decode()));
                await document.fonts.ready;
                checkTargets(stage, ...tiles, ...actions);
                for (const tile of tiles) {
                    const icon = qs(tile, '.icon-wrap').getBoundingClientRect();
                    expect(icon.width).to.be.at.least(48);
                    expect(icon.height).to.be.closeTo(icon.width, 0.5);
                }
                await tap(qs(services, '[data-service-id="stock"]'));
                await tap(qs(services, '[data-service-id="networkle"]'));
                expect(picked).to.deep.equal(['networkle']);
                expect(qs(rail, 'button[aria-current="page"]').getAttribute('aria-label')).to.be.ok;
                await waitUntil(() => !tiles.some(tile => tile.matches(':active')));
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/linnex-services-${theme}-${width}-${devicePixelRatio}.png`,
                    x: 0, y: 0, width, height: Math.ceil(stage.getBoundingClientRect().height),
                });
            });

            it(`${theme} / ${width} – distinct tap targets and one event per gesture`, async function () {
                this.timeout(15_000); // Each tap and the final screenshot cross the Playwright bridge.
                await viewport(width, 844);
                expect(innerWidth).to.equal(width);
                const clicks: string[] = [];
                const changes: (string | number | boolean)[] = [];
                const stage = await fixture<TestEl>(html`
                    <section style="display:grid;gap:8px;padding:12px;background:var(--bg-surface)"
                        @change=${(event: CustomEvent<{value:string | number | boolean}>) => changes.push(event.detail.value)}>
                        <div>
                            <platform-button secondary @click=${() => clicks.push('save')}>Сохранить</platform-button>
                            <platform-button icon-only density="dense" disabled aria-label="Удалить"
                                @click=${() => clicks.push('disabled')}>×</platform-button>
                            <platform-button loading @click=${() => clicks.push('loading')}>Далее</platform-button>
                        </div>
                        <platform-field mode="edit" type="boolean" label="Доступ по ссылке" .value=${false}></platform-field>
                        <platform-segmented-control full-width density="compact" value="a"
                            .items=${[{value:'a', label:'День'}, {value:'b', label:'Неделя', closable:true}, {value:'c', label:'Год', disabled:true}]}
                            @segment-close=${() => clicks.push('close')}></platform-segmented-control>
                        <platform-field label="Лимит" type="number" mode="edit" .value=${2} pill-density="dense"></platform-field>
                        <platform-picker-card row icon="folder" title="Выбрать" @select=${() => clicks.push('pick')}>
                            <platform-button slot="action" icon-only aria-label="Добавить" @click=${() => clicks.push('add')}>+</platform-button>
                        </platform-picker-card>
                    </section>`);
                document.documentElement.dataset.theme = theme;
                await elementUpdated(stage);
                const inner = (parent: Element, selector: string) => qs(shadow(parent), selector);
                const buttons = Array.from(stage.querySelectorAll('platform-button'), el => inner(el, 'button'));
                const bool = qs(stage, '[type=boolean]');
                const toggle = inner(inner(inner(bool, 'platform-field-boolean'), 'platform-switch'), 'button');
                const group = qs(stage, 'platform-segmented-control');
                const segments = Array.from(shadow(group).querySelectorAll('button'));
                const number = inner(qs(stage, '[type=number]'), 'platform-field-number');
                const down = inner(number, '.field-pill-number-spin-btn-down');
                const up = inner(number, '.field-pill-number-spin-btn-up');
                const card = inner(qs(stage, 'platform-picker-card'), 'button');
                checkTargets(stage, ...buttons, toggle, ...segments, down, up, card);
                for (const button of buttons) await tap(button);
                await tap(card);
                await tap(inner(bool, '.bool-label'));
                await tap(toggle);
                for (const segment of segments) await tap(segment);
                await tap(up);
                await tap(down);
                expect(clicks).to.deep.equal(['save', 'add', 'pick', 'close']);
                expect(changes).to.deep.equal([true, false, 'b', 2.1, 2]);
                expect(inner(group, '[aria-pressed=true]').textContent?.trim()).to.equal('Неделя');
                await elementUpdated(stage);
                await waitUntil(() => ![toggle, ...segments, up, down, card].some(el => el.matches(':active')),
                    'tap state released');
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                const targets = [...buttons, toggle, ...segments, up, down, card];
                const transitions = targets.flatMap(el => el.getAnimations({subtree: true}))
                    .filter(animation => animation.effect?.getTiming().iterations !== Infinity);
                await Promise.allSettled(transitions.map(animation => animation.finished));
                await document.fonts.ready;
                const selected = inner(group, '[aria-pressed=true]');
                const first = inner(group, 'button');
                expect(getComputedStyle(first).backgroundColor).not.to.equal(getComputedStyle(selected).backgroundColor);
                expect(selected.clientWidth - qs(selected, '.segment-label').offsetWidth).to.be.at.least(12);
                const { x, y, width: w, height } = stage.getBoundingClientRect();
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/linnex-touch-${theme}-${width}-${devicePixelRatio}.png`, x, y, width: w, height,
                });
            });
        }
    }
});
