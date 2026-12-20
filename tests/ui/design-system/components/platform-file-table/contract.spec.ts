import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { sendKeys } from '@web/test-runner-commands';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import platformRu from '../../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import '@platform/lib/components/platform-file-table.js';
import '@platform/lib/components/platform-file-row.js';

it('sorts with the keyboard and distinguishes partial, full and row selection', async function () {
    this.timeout(10_000);
    resetPlatformState();
    bootstrapTestBus();
    await ensureTokensLoaded();
    const bus = getPlatformBus();
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {locale:'ru', bundle:{platform:platformRu}}, {source:'system'});
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, {locale:'ru', default_namespace:'platform'}, {source:'system'});
    const table = await fixture<TestEl>(html`
        <platform-file-table selectable some-selected style="width:320px" sort-key="title" sort-dir="asc"
            .columns=${[{key:'title', label:'Название', sortable:true}, {label:'Автор', hideMobile:true}]}>
            <platform-file-row selectable file-name="A" item-key="a"></platform-file-row>
        </platform-file-table>`);
    const root = shadow(table);
    const events: unknown[] = [];
    for (const type of ['sort-change','select-all-toggle','select-toggle','open']) {
        table.addEventListener(type, e => events.push((e as CustomEvent).detail));
    }
    const column = qs(root, '[aria-sort=ascending]');
    const sort = qs(column, 'button');
    sort.focus();
    await sendKeys({press:'Enter'});
    expect(events).to.deep.equal([{sortKey:'title', sortDir:'desc'}]);
    table.sortDir = 'desc';
    await elementUpdated(table);
    expect(column.getAttribute('aria-sort')).to.equal('descending');
    expect(root.activeElement).to.equal(sort);
    const all = qs<HTMLInputElement>(root, 'input');
    expect(all.getAttribute('aria-label')).to.equal('Выбрать все файлы');
    expect(all.indeterminate).to.equal(true);
    all.focus();
    await sendKeys({press:'Space'});
    expect(events[1]).to.deep.equal({selected:true});
    table.allSelected = true;
    table.someSelected = false;
    await elementUpdated(table);
    expect(all.checked).to.be.true;
    expect(all.indeterminate).to.be.false;
    const row = qs(table, 'platform-file-row');
    qs(shadow(row), 'label').click();
    expect(events[2]).to.deep.equal({itemKey:'a',selected:true});
    expect(events.length).to.equal(3);
    expect(table.scrollWidth).to.be.at.most(table.clientWidth);
});
