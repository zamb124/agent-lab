import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { fixture, html, expect } from '../../../../frontend_core/browser/helpers/render.js';
import { q, qs, qsa, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/platform-empty-state.js';

describe('platform-empty-state', () => {
    it('exposes one status, hides decorative rows and withholds actions until loaded', async () => {
        resetPlatformState();
        bootstrapTestBus();
        const el = await fixture<TestEl>(html`
            <platform-empty-state compact loading icon="inbox" title="Loading">
                <span>Retry</span>
            </platform-empty-state>
        `);
        const root = shadow(el);
        expect(qs(root, '[role="status"]').textContent).to.equal('Loading');
        expect(qsa(root, '[aria-hidden="true"] .row')).to.have.length(3);
        expect(q(root, 'slot')).to.equal(null);
        expect(q(root, 'platform-icon')).to.equal(null);
        el.loading = false;
        el.title = 'Nothing here';
        await el.updateComplete;
        expect(q(root, '.rows')).to.equal(null);
        expect(q(root, 'platform-icon')).to.exist;
        expect(qs(root, '[role="status"]').textContent).to.equal('Nothing here');
        expect(qs(root, 'slot').assignedElements()).to.have.length(1);
    });
});
