import { resetMouse, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { expect, fixture, fixtureCleanup, html } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, settleAnimations, shadow } from '../helpers/dom.js';
import '../../../../apps/networkle/ui/pages/settings-hub-page.js';

describe('NETWORKLE settings hub', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    afterEach(async () => {
        await resetMouse();
        fixtureCleanup();
    });

    for (const viewport of [{ width: 1440, height: 1024 }, { width: 390, height: 844 }]) {
        it(`рамка первой карточки видна при фокусе и наведении (${viewport.width}px)`, async () => {
            await setViewport(viewport);
            const page = await fixture<HTMLElement>(html`
                <networkle-settings-hub-page style="height: 80vh"></networkle-settings-hub-page>
            `);
            const scroll = qs(shadow(page), '.scroll');
            const card = qs(shadow(page), '.card');
            await sendKeys({ press: 'Tab' });
            expect(card.matches(':focus-visible')).to.equal(true);
            const style = getComputedStyle(card);
            const outline = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
            const { x, y, width, height } = card.getBoundingClientRect();
            expect(x - outline).to.be.at.least(scroll.getBoundingClientRect().left);

            await sendMouse({ type: 'move', position: [Math.floor(x + width / 2), Math.floor(y + height / 2)] });
            expect(card.matches(':hover')).to.equal(true);
            await settleAnimations(card);
            expect(card.getBoundingClientRect().top).to.be.at.least(scroll.getBoundingClientRect().top);
        });
    }
});
