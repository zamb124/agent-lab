/**
 * SelectController: Lit ReactiveController, подписка на срез state, requestUpdate
 * при изменении.
 */

import { LitElement, html as litHtml } from 'lit';
import { fixture, html, expect, elementUpdated } from './helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from './helpers/reset.js';
import { SelectController } from '@platform/lib/events/select-controller.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { qs, shadow, type TestEl } from './helpers/dom.js';

class CounterEl extends LitElement {
    constructor() {
        super();
        (this as TestEl)._sidebar = new SelectController(this, (s) => s.ui.sidebar.collapsed);
    }
    override render() { return litHtml`<div class="v">${String((this as TestEl)._sidebar.value)}</div>`; }
}
customElements.define('frontend-core-counter-el', CounterEl);

describe('SelectController', () => {
    beforeEach(() => { resetPlatformState(); bootstrapTestBus(); });

    it('требует функцию-селектор', () => {
        expect(() => new SelectController({ addController() {}, requestUpdate() {} }, null!)).to.throw(/selector/);
    });

    it('value доступен сразу после connect', async () => {
        const el = await fixture<TestEl>(html`<frontend-core-counter-el></frontend-core-counter-el>`);
        expect(qs(shadow(el), '.v').textContent).to.equal('false');
    });

    it('реактивность: dispatch меняет state → render обновляется', async () => {
        const el = await fixture<TestEl>(html`<frontend-core-counter-el></frontend-core-counter-el>`);
        getPlatformBus().dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true });
        await elementUpdated(el);
        expect(qs(shadow(el), '.v').textContent).to.equal('true');
    });

    it('пропускает повторные обновления одинаковых срезов массива', () => {
        let updates = 0;
        const controller = new SelectController(
            { addController() {}, requestUpdate() { updates += 1; } },
            state => [state.ui.sidebar.collapsed, 1],
        );
        controller.hostConnected();
        try {
            const initial = updates;
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true });
            expect(updates).to.equal(initial + 1);
            expect(controller.value).to.deep.equal([true, 1]);
            bus.dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true });
            expect(updates).to.equal(initial + 1);
            bus.dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: false });
            expect(updates).to.equal(initial + 2);
        } finally {
            controller.hostDisconnected();
        }
    });

    it('при disconnect отписывается', async () => {
        const el = await fixture<TestEl>(html`<frontend-core-counter-el></frontend-core-counter-el>`);
        const bus = getPlatformBus();
        el.remove();
        const before = qs(shadow(el), '.v').textContent;
        bus.dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: true });
        // никаких ошибок и render-цикл не дёргается
        expect(qs(shadow(el), '.v').textContent).to.equal(before);
    });
});
