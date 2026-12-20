import { sendKeys } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated, waitUntil } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';
import '@platform/lib/components/layout/platform-bottom-sheet.js';
import '@platform/lib/components/platform-bottom-sheet-stack.js';

const kind = 'platform.contract_sheet';
registerBottomSheetKind(kind, 'platform-bottom-sheet');

describe('platform-bottom-sheet', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    for (const dismissible of [false, true]) {
        it(`keeps the native close action and drag hint consistent with dismissible=${dismissible}`, async () => {
            const stack = await fixture<TestEl>(html`<platform-bottom-sheet-stack></platform-bottom-sheet-stack>`);
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, { kind, props: { heading: 'Menu', dismissible } });
            await elementUpdated(stack);
            const sheet = qs(document, 'platform-bottom-sheet');
            await elementUpdated(sheet);
            const root = shadow(sheet);
            expect(qs(root, '[role="dialog"]').getAttribute('aria-label')).to.equal('Menu');
            const handle = qs(root, '.drag-handle');
            expect(handle.hidden).to.equal(!dismissible);
            expect(handle.hasAttribute('role')).to.be.false;
            if (!dismissible) {
                expect(root.querySelector('.close-btn')).to.be.null;
                await sendKeys({ press: 'Escape' });
                qs(root, '.scrim').click();
                await elementUpdated(stack);
                expect(sheet.open).to.be.true;
                expect(sheet.closing).to.be.false;
                stack.remove();
                expect(sheet.isConnected).to.be.false;
                return;
            }
            const close = qs<HTMLButtonElement>(root, 'button.close-btn');
            expect(close.getBoundingClientRect().width).to.be.at.least(48);
            expect(close.getBoundingClientRect().height).to.be.at.least(48);
            close.focus();
            await sendKeys({ press: 'Space' });
            await waitUntil(() => !sheet.isConnected, 'keyboard closes the sheet');
            expect(bus.getState().bottomSheets.stack).to.have.length(0);
        });
    }
});
