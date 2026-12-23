/**
 * platform-notification-manager — колокольчик, счётчик, панель уведомлений.
 */

import { sendKeys } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { PWA_EVENTS } from '@platform/lib/events/effects/pwa.effect.js';
import '@platform/lib/components/platform-notification-manager.js';
import { q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

/** Inbox наполняется любым событием шины с префиксом `notify/`. */
function pushNotification(payload: any) {
    getPlatformBus().dispatch(
        `notify/${payload.scope ?? 'platform'}/${payload.kind ?? 'generic'}`,
        {
            title: payload.title ?? 'Заголовок',
            message: payload.message ?? 'Текст уведомления',
        },
        { source: 'system' },
    );
}

async function mountManager() {
    const el = await fixture<TestEl>(html`<platform-notification-manager></platform-notification-manager>`);
    await elementUpdated(el);
    return el;
}

function bellOf(el: any) {
    return qs(shadow(el), '.bell');
}

function panelOf(el: any) {
    return q(shadow(el), '.platform-notif-portal');
}

describe('platform-notification-manager', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('колокольчик виден, панель закрыта', async () => {
        const el = await mountManager();

        expect(bellOf(el)).to.exist;
        expect(panelOf(el)).to.be.null;
    });

    it('клик по колокольчику открывает панель', async () => {
        const el = await mountManager();

        bellOf(el).click();
        await elementUpdated(el);

        expect(panelOf(el)).to.exist;
    });

    it('разрешение на push запрашивается только при открытии пользователем', async () => {
        const el = await mountManager();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.PWA_PUSH_PERMISSION_REQUESTED, { permission: 'default' }, { source: 'system' });
        await elementUpdated(el);
        expect(bus.getState().pwa.pushPermission).to.equal('default');
        let requests = 0;
        const unsubscribe = bus.subscribeType(PWA_EVENTS.PUSH_PERMISSION_REQUEST_REQUESTED, () => {
            requests++;
        });
        try {
            bellOf(el).click();
            await elementUpdated(el);
            expect(panelOf(el)).to.exist;
            expect(requests).to.equal(0);

            bellOf(el).focus();
            await sendKeys({ press: 'Enter' });
            await elementUpdated(el);
            expect(panelOf(el)).to.be.null;
            expect(requests).to.equal(0);

            await sendKeys({ press: 'Enter' });
            await elementUpdated(el);
            expect(panelOf(el)).to.exist;
            expect(requests).to.equal(1);
        } finally {
            unsubscribe();
        }
    });

    it('панель показывается в top layer, а не обрезается сайдбаром', async () => {
        const el = await mountManager();

        bellOf(el).click();
        await elementUpdated(el);

        const popover = qs(shadow(el), 'platform-popover');
        expect(popover.matches(':popover-open')).to.be.true;
    });

    it('повторный клик закрывает панель', async () => {
        const el = await mountManager();

        bellOf(el).click();
        await elementUpdated(el);
        bellOf(el).click();
        await elementUpdated(el);

        expect(panelOf(el)).to.be.null;
    });

    it('пустой список показывает заглушку', async () => {
        const el = await mountManager();

        bellOf(el).click();
        await elementUpdated(el);

        expect(qs(shadow(el), '.platform-notif-portal__empty')).to.exist;
    });

    it('полученное уведомление появляется в списке и в счётчике', async () => {
        const el = await mountManager();

        pushNotification({ title: 'Новая задача' });
        await elementUpdated(el);

        expect(qs(shadow(el), '.badge').textContent.trim()).to.equal('1');

        bellOf(el).click();
        await elementUpdated(el);

        const items = qsa(shadow(el), '.platform-notif-portal__item');
        expect(items.length).to.equal(1);
        expect(items[0]!.textContent).to.contain('Новая задача');
    });

    it('Escape закрывает панель', async () => {
        const el = await mountManager();
        bellOf(el).click();
        await elementUpdated(el);

        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await elementUpdated(el);

        expect(panelOf(el)).to.be.null;
    });

    it('клик мимо закрывает панель', async () => {
        const el = await mountManager();
        bellOf(el).click();
        await elementUpdated(el);
        // Outside-dismiss вешается после rAF и игнорирует жест открытия (~320ms).
        await aTimeout(400);

        document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, composed: true }));
        await elementUpdated(el);

        expect(panelOf(el)).to.be.null;
    });
});
