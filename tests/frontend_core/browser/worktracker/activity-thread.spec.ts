import { sendKeys, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, loadStylesheet, qs, shadow } from '../helpers/dom.js';
import { expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import type { WorktrackerActivityThread } from '../../../../apps/worktracker/ui/components/worktracker-activity-thread.js';
import '../../../../apps/worktracker/ui/components/worktracker-activity-thread.js';

describe('Worktracker comment composer', () => {
    afterEach(fixtureCleanup);

    it('keeps the editor and send action inside one focus ring while typing', async () => {
        await bootstrapLocalizedTestBus('worktracker', {});
        await ensureTokensLoaded();
        await loadStylesheet('/core/frontend/static/assets/css/reset.css');
        await setViewport({ width: 390, height: 844 });
        let submissions = 0;
        const thread = await fixture<WorktrackerActivityThread>(html`
            <worktracker-activity-thread embedded work-item-id="wi-1"
                @wt-comment-change=${(event: CustomEvent<{ value: string }>) => { thread.commentDraft = event.detail.value; }}
                @wt-comment-submit=${() => { submissions++; }}
            ></worktracker-activity-thread>
        `);
        const root = shadow(thread);
        const empty = qs(root, 'platform-empty-state');
        expect(shadow(empty).textContent).to.contain(thread.t('detail_page.no_comments'));
        expect(empty.hasAttribute('title')).to.equal(false);
        const field = shadow(qs(root, 'platform-field'));
        const frame = qs(shadow(qs(field, 'platform-field-shell')), 'fieldset');
        const input = qs<HTMLTextAreaElement>(shadow(qs(field, 'platform-field-text')), 'textarea');
        const send = qs<HTMLButtonElement>(root, 'button.wt-composer-send');
        const initial = frame.getBoundingClientRect();
        expect(send.disabled).to.equal(true);
        frame.click();
        await sendKeys({ type: 'Ready to review' });
        await waitUntil(() => !send.disabled);
        expect(thread.commentDraft).to.equal('Ready to review');
        expect(frame.matches(':focus-within')).to.equal(true);
        expect(frame.getBoundingClientRect().height).to.equal(initial.height);
        expect(input.getBoundingClientRect().top).to.be.greaterThan(initial.top + 4);
        expect(send.getBoundingClientRect().right).to.be.lessThan(initial.right);
        expect(send.getBoundingClientRect().left).to.be.at.least(input.getBoundingClientRect().right);
        await sendKeys({ press: 'Control+Enter' });
        expect(submissions).to.equal(1);
        send.click();
        expect(submissions).to.equal(2);
    });
});
