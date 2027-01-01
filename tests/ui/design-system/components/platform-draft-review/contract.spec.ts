import { fixture, html, expect, elementUpdated } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapLocalizedTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { reviewChanges, type PlatformDraftReview } from '@platform/lib/components/platform-draft-review.js';

describe('platform-draft-review', () => {
    beforeEach(async () => { await bootstrapLocalizedTestBus('platform', {}); });
    afterEach(() => resetPlatformState());

    it('never applies an old decision to the next revision', async () => {
        const revision = { title: 'FAQ' };
        const host = await fixture<PlatformDraftReview>(html`<platform-draft-review .revision=${revision}></platform-draft-review>`);
        const changes = [{ label: 'Title', before: 'FAQ', after: 'Help' }];
        const abort = new AbortController();
        const pending = reviewChanges(revision, changes, abort.signal);
        await elementUpdated(host);
        expect(host.active).to.equal(true);
        expect(() => reviewChanges(revision, changes, abort.signal)).to.throw();
        host.revision = { title: 'New' };
        await elementUpdated(host);
        expect(await pending).to.equal('stale');
        expect(host.active).to.equal(false);
        expect(() => reviewChanges(revision, changes, abort.signal)).to.throw();
        const updated = reviewChanges(host.revision, changes, abort.signal);
        host.remove();
        expect(await updated).to.equal('stale');
        expect(revision.title).to.equal('FAQ');
    });
});
