import {executeServerCommand, sendKeys} from '@web/test-runner-commands';
import {elementUpdated, expect, fixture, html} from '../../../../frontend_core/browser/helpers/render.js';
import {ensureTokensLoaded, qs, shadow, type TestEl} from '../../../../frontend_core/browser/helpers/dom.js';
import {bootstrapTestBus, resetPlatformState} from '../../../../frontend_core/browser/helpers/reset.js';
import {CoreEvents, getPlatformBus} from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-user.js';
import '@platform/lib/components/platform-notification-manager.js';

describe('platform-user', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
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
        expect(root.querySelectorAll('a.support-entry[href*="/support"]')).to.have.lengthOf(1);
        expect(root.querySelector('.user-menu [data-menu-action="support"]')).to.equal(null);
        expect(root.querySelectorAll('.user-menu platform-icon[tile]')).to.have.lengthOf(9);
        expect(qs(root, '.user-menu platform-icon[tile]').getBoundingClientRect().width).to.equal(26);
        const language = qs(root, 'platform-segmented-control');
        const segment = qs(shadow(language), 'button[aria-pressed="true"]');
        segment.focus();
        expect(shadow(language).activeElement).to.equal(segment);
        await sendKeys({press:'Escape'});
        await elementUpdated(el);
        expect(profile.getAttribute('aria-expanded')).to.equal('false');
        expect(root.activeElement).to.equal(profile);
    });

    it('keeps the profile and inbox on one surface in both themes', async function () {
        this.timeout(15_000);
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {
            user: { id: 'a', name: 'Анна Белова', email: 'anna@example.org', raw: { user_id: 'a' } },
        });
        const stage = await fixture<TestEl>(html`
            <div style="width:312px;padding:16px;background:var(--bg-primary)">
                <platform-user block>
                    <platform-notification-manager slot="user-toolbar"></platform-notification-manager>
                </platform-user>
            </div>`);
        const user = qs(stage, 'platform-user');
        const manager = qs(user, 'platform-notification-manager');
        const profile = qs(shadow(user), '.user-button');
        const bell = qs(shadow(manager), 'button.bell');
        const bounds = bell.getBoundingClientRect();
        for (const title of ['Новая задача', 'Документ согласован', 'Изменения в проекте']) {
            bus.dispatch('notify/platform/generic', { title });
        }
        await elementUpdated(manager);
        await document.fonts.ready;
        const root = document.documentElement;
        const theme = root.getAttribute('data-theme');
        try {
            for (const mode of ['light', 'dark']) {
                root.dataset.theme = mode;
                await new Promise(requestAnimationFrame);
                const r = stage.getBoundingClientRect();
                const icon = bell.getBoundingClientRect();
                const profileBox = profile.getBoundingClientRect();
                expect(icon.x).to.equal(bounds.x);
                expect(profileBox.right).to.be.at.most(icon.left);
                expect(Math.abs(profileBox.y + profileBox.height / 2 - icon.y - icon.height / 2)).to.be.at.most(1);
                expect(qs(shadow(manager), '.badge').textContent).to.equal('3');
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/profile-inbox-${mode}.png`,
                    x: r.x, y: r.y, width: r.width, height: r.height,
                });
            }
        } finally {
            if (theme === null) root.removeAttribute('data-theme');
            else root.setAttribute('data-theme', theme);
        }
    });

    it('keeps the inbox reachable in the rail, with a large unread count and no second menu', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {id:'a', name:'Alice', raw:{user_id:'a'}}});
        const el = await fixture<TestEl>(html`
            <platform-user block style="width:288px">
                <platform-notification-manager slot="user-toolbar"></platform-notification-manager>
            </platform-user>`);
        const user = qs(shadow(el), '.user-button');
        const manager = qs(el, 'platform-notification-manager');
        const bell = qs(shadow(manager), 'button.bell');
        const before = bell.getBoundingClientRect();
        for (let i = 0; i < 105; i++) bus.dispatch('notify/platform/generic', { title: String(i) });
        await elementUpdated(manager);
        expect(qs(shadow(manager), '.badge').textContent).to.equal('99+');
        expect(bell.getBoundingClientRect().x).to.equal(before.x);
        expect(before.width).to.be.at.least(48);
        expect(user.getBoundingClientRect().right).to.be.at.most(before.x);
        el.style.width = '72px';
        const rail = bell.getBoundingClientRect();
        expect(rail.width).to.equal(before.width);
        expect(rail.top).to.be.at.least(user.getBoundingClientRect().bottom);
        expect(el.scrollWidth).to.be.at.most(72);
        bell.focus();
        await sendKeys({press:'Enter'});
        await elementUpdated(manager);
        expect(bell.getAttribute('aria-expanded')).to.equal('true');
        expect(user.getAttribute('aria-expanded')).to.equal('false');
        expect(qs(shadow(manager), '.platform-notif-portal__item-meta').textContent).not.to.include('platform/generic');
        expect(getComputedStyle(bell).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        expect(getComputedStyle(user).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
        await sendKeys({press:'Escape'});
        await elementUpdated(manager);
        expect(bell.getAttribute('aria-expanded')).to.equal('false');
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
