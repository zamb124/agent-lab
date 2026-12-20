import { setViewport } from '@web/test-runner-commands';
import { expect, fixture, html } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-bottom-sheet.js';

describe('platform-bottom-sheet', () => {
    it('показывает короткое пояснение целиком и прокручивает длинное на низком экране', async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        const viewport = { width: innerWidth, height: innerHeight };
        let sheet: TestEl | undefined;
        try {
            await setViewport({ width: 740, height: 360 });
            sheet = await fixture<TestEl>(html`
                <platform-bottom-sheet open heading="Почему есть доступ">
                    <div style="height: 180px">Пояснение</div>
                </platform-bottom-sheet>
            `);
            expect(sheet.parentNode).to.equal(document.body);
            const body = qs(shadow(sheet), '.body');
            expect(body.clientHeight).to.be.greaterThan(0);
            expect(body.scrollHeight).to.equal(body.clientHeight);
            qs(sheet, 'div').style.height = '720px';
            expect(body.scrollHeight).to.be.greaterThan(body.clientHeight);
            expect(qs(shadow(sheet), '.panel').offsetHeight).to.be.lessThan(innerHeight);
        } finally {
            sheet?.remove();
            await setViewport(viewport);
        }
    });

    it('tracks one pointer without rendering and resets on pointer cancellation', async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        const sheet = await fixture<TestEl>(html`
            <platform-bottom-sheet open heading="Настройки">Содержимое</platform-bottom-sheet>
        `);
        try {
            const panel = qs(shadow(sheet), '.panel');
            const handle = qs(shadow(sheet), '.drag-handle');
            // Synthetic pointers are not registered with the browser's capture API.
            handle.setPointerCapture = () => {};
            const drag = (type: string, clientY: number, pointerId = 1) =>
                handle.dispatchEvent(new PointerEvent(type, { pointerId, clientY }));
            await Promise.all(panel.getAnimations().map(animation => animation.finished));
            await document.fonts.ready;
            const top = panel.getBoundingClientRect().top;
            drag('pointerdown', 0);
            drag('pointermove', 49);
            drag('pointermove', 120, 2);
            expect(sheet.isUpdatePending).to.equal(false);
            expect(panel.getBoundingClientRect().top).to.be.closeTo(top + 49, 0.5);
            drag('pointermove', 110);
            drag('pointercancel', 110);
            await Promise.all(panel.getAnimations().map(animation => animation.finished));
            expect(panel.style.transform).to.equal('');
            expect(panel.getBoundingClientRect().top).to.be.closeTo(top, 0.5);
            expect(sheet.open).to.equal(true);
        } finally {
            sheet.remove();
        }
    });
});
