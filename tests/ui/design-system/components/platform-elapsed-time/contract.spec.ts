import { expect, fixture, html, waitUntil } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { shadow } from '../../../../frontend_core/browser/helpers/dom.js';
import { PlatformElapsedTime } from '@platform/lib/components/platform-elapsed-time.js';

describe('platform-elapsed-time', function () {
    this.timeout(6000);
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('resumes from the original start time and stops after disconnect', async () => {
        let hidden = true;
        Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
        try {
            const element = await fixture<PlatformElapsedTime>(html`<platform-elapsed-time></platform-elapsed-time>`);
            expect(element).to.be.instanceOf(PlatformElapsedTime);
            const parent = element.parentNode;
            const clock = () => shadow(element).textContent?.trim();
            element.startedAt = Date.now() - 3_670_000;
            await element.updateComplete;
            const paused = clock();
            expect(paused).to.match(/^1:01:1\d$/);
            await new Promise(resolve => setTimeout(resolve, 1050));
            expect(clock()).to.equal(paused);
            hidden = false;
            document.dispatchEvent(new Event('visibilitychange'));
            await waitUntil(() => clock() !== paused);
            expect(element.parentNode).to.equal(parent);
            element.remove();
            const stopped = clock();
            await new Promise(resolve => setTimeout(resolve, 1050));
            expect(clock()).to.equal(stopped);
        } finally {
            Reflect.deleteProperty(document, 'hidden');
        }
    });
});
