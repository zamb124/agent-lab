import {sendKeys} from '@web/test-runner-commands';
import {elementUpdated, expect, fixture, html} from '../../../../frontend_core/browser/helpers/render.js';
import {ensureTokensLoaded, qs, shadow, type TestEl} from '../../../../frontend_core/browser/helpers/dom.js';
import {bootstrapTestBus, resetPlatformState} from '../../../../frontend_core/browser/helpers/reset.js';
import {CoreEvents, getPlatformBus} from '@platform/lib/events/index.js';
import {syncSupportResolveOp} from '@platform/lib/events/resources/sync-support.resource.js';
import '@platform/lib/components/platform-user.js';

describe('platform-user', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [syncSupportResolveOp] });
        await ensureTokensLoaded();
    });

    it('keeps account and notifications independent in a narrow sidebar', async () => {
        const name = 'Александра Александровна '.repeat(4).trim();
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { id: 'a', name, raw: {user_id:'a'} } });
        let clicks = 0;
        const el = await fixture<TestEl>(html`
            <platform-user block style="width:232px">
                <button slot="user-toolbar" @click=${() => clicks++}>Inbox</button>
            </platform-user>`);
        const root = shadow(el);
        const profile = qs(root, '.user-button');
        const inbox = qs(el, 'button');
        expect(profile.querySelector('slot')).to.equal(null);
        expect(profile.getBoundingClientRect().right).to.be.at.most(inbox.getBoundingClientRect().left);
        expect(el.scrollWidth).to.be.at.most(el.clientWidth);
        expect(profile.getAttribute('aria-label')).to.include(name);
        inbox.focus();
        await sendKeys({press:'Enter'});
        expect(clicks).to.equal(1);
        expect(profile.getAttribute('aria-expanded')).to.equal('false');
        profile.focus();
        await sendKeys({press:'Space'});
        await elementUpdated(el);
        expect(profile.getAttribute('aria-expanded')).to.equal('true');
        const language = qs(root, 'platform-segmented-control');
        const segment = qs(shadow(language), 'button[aria-pressed="true"]');
        segment.focus();
        expect(shadow(language).activeElement).to.equal(segment);
        await sendKeys({press:'Escape'});
        await elementUpdated(el);
        expect(profile.getAttribute('aria-expanded')).to.equal('false');
        expect(root.activeElement).to.equal(profile);
    });

    it('isolates late image errors when switching accounts and keeps the avatar size', async () => {
        const login = (user_id: string, name: string) =>
            getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { id: user_id, name, raw: {user_id} } });
        login('a', 'Alice');
        const el = await fixture<TestEl>(html`<platform-user block></platform-user>`);
        const root = shadow(el);
        const previous = qs(root, '.user-avatar img');
        const size = () => qs(root, '.user-avatar').getBoundingClientRect().width;
        const width = size();
        login('b', 'Борис');
        await elementUpdated(el);
        const current = qs(root, '.user-avatar img');
        expect(current).not.to.equal(previous);
        previous.dispatchEvent(new Event('error'));
        await elementUpdated(el);
        expect(qs(root, '.user-avatar img')).to.equal(current);
        current.dispatchEvent(new Event('error'));
        await elementUpdated(el);
        expect(qs(root, '.user-avatar').textContent?.trim()).to.equal('Б');
        expect(size()).to.equal(width);
    });
});
