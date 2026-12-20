import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { fixture, html, expect } from '../../../../frontend_core/browser/helpers/render.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import { renderEmptyCollection } from '@platform/lib/components/platform-empty-state.js';

describe('platform-empty-state', () => {
    it('uses one pulse for all decorative rows and stops it on completion', async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        const el = await fixture<TestEl>(html`<platform-empty-state loading title="Loading"></platform-empty-state>`);
        const root = shadow(el);
        const rows = qs(root, '.rows');
        const pulses = () => rows.getAnimations({ subtree: true });
        const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
        expect(pulses()).to.have.length(reduced ? 0 : 1);
        expect(pulses()).to.have.length(rows.getAnimations().length);
        expect(qs(root, '[role="status"]').getAnimations()).to.be.empty;
        el.loading = false;
        await el.updateComplete;
        expect(pulses()).to.be.empty;
    });

    it('distinguishes pending and failed reads from a successful empty result', async () => {
        resetPlatformState();
        bootstrapTestBus();
        let retries = 0;
        const labels = { icon: 'inbox', empty: 'Empty', loading: 'Loading', failed: 'Unavailable', retry: 'Retry' };
        const show = (loading: boolean, error: string | null) => fixture<TestEl>(
            renderEmptyCollection({ loading, error }, labels, () => { retries += 1; }),
        );
        const pending = await show(true, null);
        expect(qs(shadow(pending), '[role="status"]').textContent).to.equal(labels.loading);
        expect(q(shadow(pending), '.rows')).to.exist;
        const failed = await show(false, 'offline');
        expect(qs(shadow(failed), '[role="status"]').textContent).to.equal(labels.failed);
        qs(failed, 'platform-button').click();
        expect(retries).to.equal(1);
        const empty = await show(false, null);
        expect(qs(shadow(empty), '[role="status"]').textContent).to.equal(labels.empty);
        expect(q(empty, 'platform-button')).to.equal(null);
    });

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
