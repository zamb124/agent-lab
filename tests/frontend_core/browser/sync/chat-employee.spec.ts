import { setViewport } from '@web/test-runner-commands';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { serviceLogoSrc } from '@platform/lib/utils/platform-services-catalog.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapChatList } from './chat-list-fixture.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import '../../../../apps/sync/ui/components/sync-channel-row.js';
import '../../../../apps/sync/ui/components/sync-direct-member-row.js';
import '../../../../apps/sync/ui/components/sync-chat-header.js';

const portrait = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>');
const employee = {user_id: 'u-1', display_name: 'Lara', is_flow_employee: true, avatar_url: portrait};
const channel = {
    channel_id: 'chat', namespace: 'default', type: 'direct', peer: employee, is_private: true,
    created_by_user_id: 'me', created_at: '2026-04-04T11:00:00Z', last_message_preview: 'Как дела?',
    last_message_at: new Date().toISOString(), unread_count: 3,
};

describe('Sync · сотрудник Flow', () => {
    beforeEach(async () => {
        bootstrapChatList('ru');
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(channelsResource.events.LIST_LOADED, {items: [channel]}, {source: 'local'});
        bus.dispatch(companyMembersResource.events.LIST_LOADED, {
            items: [employee, {...employee, user_id: 'human', is_flow_employee: false}]
                .map(peer => ({...peer, name: peer.display_name, is_online: true})),
        }, {source: 'local'});
    });
    afterEach(() => fixtureCleanup());

    it('держит метку и время на одной строке, различает одноимённых собеседников', async () => {
        const row = await fixture<TestEl>(html`<sync-channel-row style="width:238px" .channel=${channel}></sync-channel-row>`);
        const root = shadow(row);
        expect(qs(root, '.avatar[data-employee] img').getAttribute('src')).to.equal(portrait);
        expect(qs(root, '.row-body').getAttribute('aria-label')).to.contain('ИИ-сотрудник');
        expect(root.querySelector('.presence-dot, .kind-icon-wrap')).to.equal(null);
        row.channel = {...channel, peer: {...employee, display_name: 'Специалист по коммерческим договорам'}};
        await elementUpdated(row);
        const badge = qs(root, '.employee-badge').getBoundingClientRect();
        expect(badge.width).to.be.greaterThan(0);
        expect(badge.right).to.be.at.most(qs(root, '.time').getBoundingClientRect().left);
        expect(row.scrollWidth).to.equal(row.clientWidth);
        row.compact = true;
        await elementUpdated(row);
        expect(qs(root, '.shortcut').getAttribute('aria-label')).to.contain('ИИ-сотрудник');
        expect(qs(root, '.employee-mark').getBoundingClientRect().top).to.be.at.least(qs(root, '.badge').getBoundingClientRect().bottom);
        row.channel = {...channel, peer: {...employee, is_flow_employee: false, user_id: 'human'}};
        row.compact = false;
        await elementUpdated(row);
        expect(root.querySelector('.employee-badge, [data-employee]')).to.equal(null);
        expect(root.querySelector('.presence-dot')).not.to.equal(null);
    });

    it('показывает знак Flows при отсутствии фото или ошибке, обновляет фото без пересоздания строки', async () => {
        const row = await fixture<TestEl>(html`<sync-direct-member-row .member=${employee}></sync-direct-member-row>`);
        const root = shadow(row);
        const image = () => qs(root, '.avatar img');
        const stale = image();
        stale.dispatchEvent(new Event('error'));
        await elementUpdated(row);
        expect(image().getAttribute('src')).to.equal(serviceLogoSrc('flows'));
        row.member = {...employee, avatar_url: null};
        await elementUpdated(row);
        expect(image().getAttribute('src')).to.equal(serviceLogoSrc('flows'));
        row.member = employee;
        await elementUpdated(row);
        stale.dispatchEvent(new Event('error'));
        await elementUpdated(row);
        expect(image().getAttribute('src')).to.equal(portrait);
    });

    it('на телефоне разделяет звонок и просмотр цены, сохраняет аватар и индикатор набора', async () => {
        await setViewport({width: 320, height: 640});
        const header = await fixture<TestEl>(html`<sync-chat-header .channelId=${channel.channel_id}></sync-chat-header>`);
        const root = shadow(header);
        expect(qs(root, 'button.avatar img').getAttribute('src')).to.equal(portrait);
        expect(qs(root, '.employee-full').textContent).to.equal('ИИ-сотрудник');
        expect(qs(root, '.title').getBoundingClientRect().width).to.be.greaterThan(30);
        const call = qs(root, '.price-action > button');
        const price = qs(shadow(qs(root, '.price-action platform-price-chip')), 'button');
        const box = call.getBoundingClientRect();
        expect(price.getBoundingClientRect().left).to.be.closeTo(box.right, 1);
        for (const control of [price, qs(root, '.avatar'), qs(root, '.price-action'), qs(root, '.overflow-anchor button')]) {
            const bounds = control.getBoundingClientRect();
            expect(bounds.top).to.be.closeTo(box.top, 0.5);
            expect(bounds.bottom).to.be.closeTo(box.bottom, 0.5);
        }
        expect(header.scrollWidth).to.equal(header.clientWidth);
        let calls = 0;
        call.addEventListener('click', () => { calls++; });
        price.click();
        await waitUntil(() => price.getAttribute('aria-expanded') === 'true');
        expect(calls).to.equal(0);
        getPlatformBus().dispatch('sync/channel/typing', {
            channel_id: 'chat', user: employee, typing: true,
        }, {source: 'system'});
        await waitUntil(() => qs(root, '.subtitle').textContent?.includes('печатает') === true);
    });
});
