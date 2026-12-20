import { expect, fixture, html } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, shadow } from '../../../../frontend_core/browser/helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { contrast } from '../../../../frontend_core/browser/helpers/contrast.js';
import '@platform/lib/components/platform-agent-plan.js';

describe('platform-agent-plan', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    for (const theme of ['light', 'dark']) {
        it(`keeps every status readable in ${theme}`, async () => {
            document.documentElement.dataset.theme = theme;
            const steps = ['pending', 'in_progress', 'need_help', 'failed', 'completed']
                .map(status => ({ status, title: status }));
            const plan = await fixture(html`<platform-agent-plan .plan=${{ steps }}></platform-agent-plan>`);
            const badges = shadow(plan).querySelectorAll('.badge');
            expect(badges.length).to.equal(steps.length);
            for (const badge of badges) {
                const { color, backgroundColor } = getComputedStyle(badge);
                expect(contrast(color, backgroundColor), badge.textContent ?? '').to.be.at.least(4.5);
            }
        });
    }
});
