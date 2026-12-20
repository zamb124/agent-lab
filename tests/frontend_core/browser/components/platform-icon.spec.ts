/**
 * platform-icon: загрузка через события icon/ui_asset/load_requested.
 */

import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-button.js';

import '@platform/lib/components/platform-icon.js';
import type { PlatformIcon } from '@platform/lib/components/platform-icon.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { ICON_EVENTS } from '@platform/lib/events/reducers/icon.js';
import { shadow, type TestEl } from '../helpers/dom.js';

describe('platform-icon', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('диспатчит UI_LOAD_REQUESTED при появлении name', async () => {
        const events: { type: string; payload: unknown }[] = [];
        getPlatformBus().subscribeAny((e) => events.push(e));
        await fixture<TestEl>(html`<platform-icon name="plus"></platform-icon>`);
        const requests = events.filter(e => e.type === ICON_EVENTS.UI_LOAD_REQUESTED);
        expect(requests).to.have.length(1);
        expect(requests[0]).to.have.nested.property('payload.name', 'plus');
    });

    it('объединяет запросы одинаковых значков и пропускает рендер при загрузке чужого', async () => {
        const bus = getPlatformBus();
        let requests = 0;
        bus.subscribeAny(event => {
            if (event.type === ICON_EVENTS.UI_LOAD_REQUESTED) requests++;
        });
        const row = await fixture<HTMLElement>(html`<div>
            <platform-icon name="plus"></platform-icon><platform-icon name="plus"></platform-icon>
        </div>`);
        const icons = Array.from(row.querySelectorAll<PlatformIcon>('platform-icon'));
        await Promise.all(icons.map(icon => elementUpdated(icon)));
        expect(requests).to.equal(1);
        const first = icons[0]!;
        const render = first.render.bind(first);
        let renders = 0;
        first.render = () => { renders++; return render(); };
        bus.dispatch(ICON_EVENTS.UI_LOADED, { name: 'minus', svg: '<svg id="minus"></svg>' });
        await elementUpdated(first);
        expect(renders).to.equal(0);
        bus.dispatch(ICON_EVENTS.UI_LOADED, { name: 'plus', svg: '<svg id="plus"></svg>' });
        await Promise.all(icons.map(icon => elementUpdated(icon)));
        expect(renders).to.equal(1);
        for (const icon of icons) expect(icon.shadowRoot?.querySelector('#plus')).to.exist;
    });

    it('renders an uploaded logo at the requested size without an icon request', async () => {
        const requests: string[] = [];
        getPlatformBus().subscribeAny(event => requests.push(event.type));
        const el = await fixture<TestEl>(html`<platform-icon image-url="/frontend/api/v1/files/download/logo" size="32"></platform-icon>`);
        const img = shadow(el).querySelector('img');
        if (!img) throw new Error('Missing logo');
        expect(new URL(img.src).searchParams.get('v')).to.equal('sm!sq');
        expect(img.alt).to.equal('');
        expect(img.getBoundingClientRect().width).to.equal(32);
        expect(requests).not.to.include(ICON_EVENTS.UI_LOAD_REQUESTED);
    });

    it('загрузка декоративного SVG не меняет имя и размеры кнопки', async () => {
        const el = await fixture<TestEl>(html`
            <platform-button icon-only icon="plus" aria-label="Добавить"></platform-button>
        `);
        const button = shadow(el).querySelector('button');
        const icon = button?.querySelector<PlatformIcon>('platform-icon');
        if (!button || !icon) throw new Error('Missing icon action');
        await elementUpdated(icon);
        const bounds = () => [button.offsetWidth, button.offsetHeight, icon.offsetWidth, icon.offsetHeight];
        const before = bounds();
        expect(before.slice(2)).to.deep.equal([18, 18]);
        getPlatformBus().dispatch(ICON_EVENTS.UI_LOADED, {
            name: 'plus', svg: '<svg width="200" height="200"><title>Plus</title></svg>',
        });
        await elementUpdated(icon);
        expect(shadow(icon).querySelector('svg')).to.exist;
        expect(icon.getAttribute('aria-hidden')).to.equal('true');
        expect(button.getAttribute('aria-label')).to.equal('Добавить');
        expect(bounds()).to.deep.equal(before);
    });

    it('после UI_LOADED отображает svg', async () => {
        const el = await fixture<TestEl>(html`<platform-icon name="plus"></platform-icon>`);
        getPlatformBus().dispatch(ICON_EVENTS.UI_LOADED, { name: 'plus', svg: '<svg id="x"></svg>' });
        await elementUpdated(el);
        expect(shadow(el).innerHTML).to.contain('id="x"');
    });

    it('переключение name на уже кешированную иконку отображает новый svg', async () => {
        const bus = getPlatformBus();
        bus.dispatch(ICON_EVENTS.UI_LOADED, { name: 'plus', svg: '<svg id="plus"></svg>' });
        bus.dispatch(ICON_EVENTS.UI_LOADED, { name: 'minus', svg: '<svg id="minus"></svg>' });
        const el = await fixture<TestEl>(html`<platform-icon name="plus"></platform-icon>`);
        await elementUpdated(el);
        expect(shadow(el).innerHTML).to.contain('id="plus"');
        el.name = 'minus';
        await elementUpdated(el);
        expect(shadow(el).innerHTML).to.contain('id="minus"');
        expect(shadow(el).innerHTML).to.not.contain('id="plus"');
    });

    it('size меняет CSS-переменную', async () => {
        const el = await fixture<TestEl>(html`<platform-icon name="plus" size="32"></platform-icon>`);
        await elementUpdated(el);
        expect(el.style.getPropertyValue('--icon-size')).to.equal('32px');
    });
});
