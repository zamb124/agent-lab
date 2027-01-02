import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { sendKeys, setViewport } from '@web/test-runner-commands';
import { registerMailOp } from '@platform/lib/events/resources/work-items.resource.js';
import { MAIL_EVENTS } from '@platform/lib/events/reducers/mail.js';
import { installFetchMock } from '../helpers/fake-fetch.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-services-modal.js';
import '@platform/lib/components/platform-mail-modal.js';
import '@platform/lib/components/platform-mail-calendar-rail.js';

describe('platform mail-navigation', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({factories: [registerMailOp]});
        await ensureTokensLoaded();
    });

    const viewport = { width: innerWidth, height: innerHeight };
    let api: ReturnType<typeof installFetchMock>;

    beforeEach(() => {
        api = installFetchMock();
        api.respondJson('GET', '/api/team/members', { items: [] });
        api.respondJson('GET', '/api/mail/bindings/me', { items: [], can_admin: false });
        api.respondJson('GET', '/api/calendar/integrations', { items: [] });
        api.respondJson('POST', '/api/calendar/events/list', { events: [] });
    });

    afterEach(async () => {
        api.uninstall();
        await setViewport(viewport);
    });

    it('preserves the selected surface at narrow width and does not reopen the current kind', async () => {
        await setViewport({ width: 320, height: 620 });
        const el = await fixture<TestEl>(html`<platform-mail-calendar-rail inline surface="calendar"
            show-settings></platform-mail-calendar-rail>`);
        const root = shadow(el);
        const calls: unknown[] = [];
        const stop = getPlatformBus().subscribeType(CoreEvents.UI_MODAL_OPEN, event => calls.push(event.payload));
        const selected = qs(root, 'button[aria-current="page"]');
        expect(qs(selected, 'platform-icon').name).to.equal('calendar');
        selected.click();
        expect(calls).to.be.empty;
        expect(el.scrollWidth).to.be.at.most(el.clientWidth);
        qs(root, '.rail-switch button:not([aria-current])').click();
        stop();
        expect(calls).to.have.length(1);
        expect(calls[0]).to.deep.include({
            kind: 'platform.mail', props: { skipEnterMotion: true }, replaceKinds: ['platform.mail', 'platform.calendar'],
        });
    });

    it('shows only new mailbox grants and clears the open thread on revocation', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.mail', props: { openSettings: true } });
        await elementUpdated(stack);
        const modal = qs(document, 'platform-mail-modal');
        await elementUpdated(modal);
        const panel = shadow(modal);
        await waitUntil(() => !bus.getState().mail.loading && !!panel.querySelector('.settings-panel'));
        const team = { mailbox_binding_id: 'team', email_address: 'support@example.org', kind: 'role' };
        const reload = (items: typeof team[]) => bus.dispatch(MAIL_EVENTS.BINDINGS_LOADED, { items, can_admin: false });
        reload([team]);
        await elementUpdated(modal);
        const row = qs(panel, '[data-my-binding="team"]');
        expect(row.hasAttribute('data-remote-change')).to.be.true;
        const items = [{ uid: '7', subject: 'Team only', from_address: 'user@example.org', date: '2026-01-01T11:00:00Z' }];
        bus.dispatch(MAIL_EVENTS.MESSAGES_LOADED, { items });
        await elementUpdated(modal);
        expect(panel.textContent).to.contain('Team only');
        reload([]);
        await elementUpdated(modal);
        expect(panel.textContent).not.to.contain('Team only');
        expect(panel.textContent).not.to.contain(team.email_address);
        expect(qs(panel, '.settings-panel [data-list-removal]').getAttribute('role')).to.equal('status');
        reload([team]);
        await elementUpdated(modal);
        expect(panel.querySelector('.settings-panel [data-list-removal]')).to.be.null;
    });

    it('expands a thread on Space without also activating its main action', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.mail', props: {} });
        await elementUpdated(stack);
        const modal = qs(document, 'platform-mail-modal');
        await elementUpdated(modal);
        await waitUntil(() => !bus.getState().mail.loading);
        const items = ['1', '2'].map(uid => ({
            uid, subject: 'Orders', from_address: 'user@example.org', date: '2026-01-01T11:00:00Z',
        }));
        bus.dispatch(MAIL_EVENTS.MESSAGES_LOADED, { items });
        await elementUpdated(modal);
        const row = qs(shadow(modal), '.msg-row');
        const expand = qs(row, '.thread-expand');
        const actions: unknown[] = [];
        const stop = bus.subscribeType(MAIL_EVENTS.THREAD_SELECT, e => actions.push(e.payload));
        expand.focus();
        await sendKeys({ press: 'Space' });
        await elementUpdated(modal);
        expect(expand.getAttribute('aria-expanded')).to.equal('true');
        expect(actions).to.have.length(1);
        expect(modal._mobilePane).to.equal('list');
        qs(row, '.row-action').focus();
        await sendKeys({ press: 'Enter' });
        stop();
        expect(actions).to.have.length(2);
        expect(modal._mobilePane).to.equal('thread');
        bus.dispatch(MAIL_EVENTS.THREAD_LOADED, { thread: { items } });
        await elementUpdated(modal);
        const header = qs(shadow(modal), '.mail-thread-header');
        const commands = [...header.querySelectorAll('platform-button')]
            .map(btn => qs(shadow(btn), 'button')).filter(btn => btn.offsetWidth > 0);
        expectToolbarGeometry(commands);
        expect(commands.at(-1)!.getBoundingClientRect().top)
            .to.be.closeTo(commands[0]!.getBoundingClientRect().top, 0.5);
        const bar = qs(shadow(modal), '.reply-bar');
        expectToolbarGeometry([
            qs(bar, 'input'),
            ...[...bar.querySelectorAll('platform-button')].map(btn => qs(shadow(btn), 'button')),
        ]);
        modal.close();
        await waitUntil(() => !modal.isConnected);
    });

    it('limits shortcuts to the top layer and keeps the draft when closing the nested dialog', async () => {
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.mail', props: {} });
        await elementUpdated(stack);
        const modal = qs(document, 'platform-mail-modal');
        await elementUpdated(modal);
        qs(shadow(modal), '.nav-compose').click();
        await elementUpdated(modal);
        const subject = qs<HTMLInputElement>(shadow(modal), 'input.compose-input[type="text"]');
        subject.value = 'Draft';
        subject.dispatchEvent(new Event('input', { bubbles: true }));
        subject.focus();
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.services', props: {} });
        await elementUpdated(stack);
        await elementUpdated(qs(document, 'platform-services-modal'));
        await sendKeys({ press: 'c' });
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !document.querySelector('platform-services-modal'));
        expect(shadow(modal).activeElement).to.equal(subject);
        expect(subject.value).to.equal('Draft');
        expect(bus.getState().mail.compose.subject).to.equal('Draft');
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !shadow(modal).querySelector('.compose'));
        expect(modal.open).to.be.true;
        expect(bus.getState().mail.compose.subject).to.equal('Draft');
        modal.close();
        await waitUntil(() => !modal.isConnected);
    });
});
