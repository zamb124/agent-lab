/**
 * Сайдбар Sync: поиск и «Чаты» не должны перекрываться карточками при скролле ленты.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { bootstrapChatList } from './chat-list-fixture.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-chat-list.js';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/sync/ui/components/sync-channel-picker.js';
import '../../../../apps/sync/ui/pages/sync-shell-page.js';

function seedChannels(count: any) {
    const items: any[] = [];
    for (let i = 0; i < count; i += 1) {
        items.push({
            channel_id: `ch-scroll-${i}`,
            name: `Meeting ${i}`,
            type: 'group',
            last_message_at: `2026-08-18T12:${String(i).padStart(2, '0')}:00Z`,
            last_message_preview: 'hello',
        });
    }
    getPlatformBus().dispatch(
        channelsResource.events.LIST_LOADED,
        { items },
        { source: 'local' },
    );
    getPlatformBus().dispatch(
        companyMembersResource.events.LIST_LOADED,
        { items: [] },
        { source: 'local' },
    );
}

function hitStackHasChannelRow(x: any, y: any) {
    const stack = document.elementsFromPoint(x, y);
    for (const node of stack) {
        if (node.tagName === 'SYNC-CHANNEL-ROW') return true;
        const root = node.getRootNode();
        if (root instanceof ShadowRoot && root.host && root.host.tagName === 'SYNC-CHANNEL-ROW') {
            return true;
        }
    }
    return false;
}

describe('Sync channel list and sidebar', () => {
    beforeEach(() => {
        bootstrapChatList();
    });

    afterEach(() => fixtureCleanup());

    it('keeps both header commands inside a 320px workspace with larger text', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const root = document.documentElement;
        const previous = root.style.fontSize;
        const viewport = { width: innerWidth, height: innerHeight };
        try {
            await setViewport({ width: 320, height: 700 });
            root.style.fontSize = '125%';
            seedChannels(4);
            const view = await fixture<TestEl>(html`
                <div style="display:flex;width:100%;height:100%">
                    <sync-shell-page></sync-shell-page>
                </div>
            `);
            const shell = qs(view, 'sync-shell-page');
            await elementUpdated(shell);
            const list = qs(shadow(shell), 'sync-chat-list');
            await elementUpdated(list);
            const header = qs(shadow(list), 'page-header');
            await waitUntil(() => header.offsetWidth > 0);
            const actions = qsa(header, 'platform-button');
            expect(actions.length).to.equal(2);
            for (const action of actions) {
                const control = qs(shadow(action), 'button');
                const rect = control.getBoundingClientRect();
                expect(rect.width).to.be.greaterThanOrEqual(32);
                expect(rect.right).to.be.at.most(innerWidth);
                expect(control.getAttribute('aria-label')?.trim()).to.be.ok;
            }
            await executeServerCommand('review-screenshot', { path: '/tmp/sync-channel-header-320.png' });
        } finally {
            root.style.fontSize = previous;
            await setViewport(viewport);
        }
    });

    it('показывает повтор после таймаута, пока сокет продолжает подключаться', async () => {
        const bus = getPlatformBus();
        const list = await fixture<TestEl>(html`<sync-chat-list></sync-chat-list>`);
        const picker = await fixture<TestEl>(html`<sync-channel-picker></sync-channel-picker>`);
        bus.dispatch(CoreEvents.WS_CONNECT_REQUESTED, { url: 'ws://127.0.0.1:19000/connection/websocket' });
        bus.dispatch(channelsResource.events.LIST_FAILED, { message: 'timeout', error_code: 'ws_timeout' });
        for (const view of [list, picker]) {
            await elementUpdated(view);
            expect(shadow(view).querySelector('platform-empty-state[loading]')).to.equal(null);
            expect(shadow(view).querySelector('platform-empty-state[icon="alert-circle"] platform-button')).to.exist;
        }
    });

    it('distinguishes a pending channel list from a confirmed empty result', async () => {
        const list = await fixture<TestEl>(html`<sync-chat-list></sync-chat-list>`);
        const picker = await fixture<TestEl>(html`<sync-channel-picker></sync-channel-picker>`);
        getPlatformBus().dispatch(channelsResource.events.LIST_REQUESTED, null);
        for (const view of [list, picker]) {
            await elementUpdated(view);
            expect(shadow(view).querySelector('platform-empty-state[loading]')).to.exist;
        }
        getPlatformBus().dispatch(channelsResource.events.LIST_FAILED, { message: 'unavailable' });
        await elementUpdated(picker);
        const retry = qs(shadow(picker), 'platform-empty-state[icon="alert-circle"] platform-button');
        qs(shadow(retry), 'button').click();
        await elementUpdated(picker);
        expect(shadow(picker).querySelector('platform-empty-state[loading]')).to.exist;
        seedChannels(0);
        for (const view of [list, picker]) {
            await elementUpdated(view);
            expect(shadow(view).querySelector('platform-empty-state:not([loading])')).to.exist;
        }
    });

    it('keeps channels accessible in the collapsed navigation', async () => {
        await ensureTokensLoaded();
        seedChannels(12);
        const list = await fixture<TestEl>(html`<sync-chat-list compact style="width:56px;height:220px"></sync-chat-list>`);
        const content = qs(shadow(list), '.section-content');
        await waitUntil(() => content.scrollHeight > content.clientHeight);
        const rows = qsa(content, 'sync-channel-row');
        expect(rows).to.have.length(12);
        const first = rows[0];
        if (!first) throw new Error('Missing first channel in compact navigation');
        const shortcut = qs(shadow(first), 'button.shortcut');
        expect(shortcut.title).to.include('Meeting');
        expect(shortcut.offsetWidth).to.be.greaterThan(0);
        expect(content.scrollWidth).to.equal(content.clientWidth);
        list.compact = false;
        await elementUpdated(list);
        await elementUpdated(first);
        expect(qs(shadow(first), '.title').textContent).to.equal(shortcut.title);
    });

    it('показывает список каналов с общей шапкой на поверхности острова в обеих темах', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const viewport = { width: innerWidth, height: innerHeight };
        const original = document.documentElement.getAttribute('data-theme');
        try {
            await setViewport({ width: 1440, height: 1024 });
            const island = await fixture<TestEl>(html`
                <platform-island padding="desktop" style="height:680px">
                    <sync-channel-picker></sync-channel-picker>
                </platform-island>
            `);
            const picker = qs(island, 'sync-channel-picker');
            seedChannels(6);
            await elementUpdated(picker);
            const header = qs(shadow(picker), 'page-header');
            const title = qs(shadow(header), 'h1');
            expect(title.textContent).to.equal(syncEn.channel_picker.title);
            expect(shadow(picker).querySelectorAll('.tile')).to.have.length(6);
            for (const theme of ['dark', 'light']) {
                document.documentElement.dataset.theme = theme;
                const rect = island.getBoundingClientRect();
                expect(header.getBoundingClientRect().top - rect.top).to.equal(24);
                expect(title.getBoundingClientRect().left - rect.left).to.equal(24);
                expect(getComputedStyle(picker).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/sync-island-${theme}.png`,
                    x: rect.x, y: rect.y, width: rect.width, height: rect.height,
                });
            }
        } finally {
            if (original === null) document.documentElement.removeAttribute('data-theme');
            else document.documentElement.setAttribute('data-theme', original);
            await setViewport(viewport);
        }
    });

    it('карточки ленты не наезжают на поиск и заголовок секции', async () => {
        const shell = await fixture<TestEl>(html`
            <div style="display:flex;flex-direction:column;height:360px;width:280px;overflow:hidden;">
                <sync-chat-list mode="sidebar"></sync-chat-list>
            </div>
        `);
        const list = qs(shell!, 'sync-chat-list');
        seedChannels(24);
        await elementUpdated(list);
        await waitUntil(
            () => qsa(shadow(list), 'sync-channel-row').length >= 8,
            'channel rows rendered',
        );

        const header = q(shadow(list), '.header');
        const search = q(shadow(list), '.search-box');
        const title = q(shadow(list), '.section-title');
        const sectionContent = qs(shadow(list), '.section-content');
        expect(header).to.not.equal(null);
        expect(search).to.not.equal(null);
        expect(title).to.not.equal(null);
        expect(sectionContent).to.not.equal(null);

        const hostStyle = getComputedStyle(list);
        expect(hostStyle.overflow).to.equal('hidden');
        expect(sectionContent!.scrollHeight).to.be.greaterThan(sectionContent!.clientHeight);

        const headerTopBefore = header!.getBoundingClientRect().top;
        sectionContent!.scrollTop = 140;
        await elementUpdated(list);

        expect(header!.getBoundingClientRect().top).to.equal(headerTopBefore);

        const searchBox = search!.getBoundingClientRect();
        const titleBox = title!.getBoundingClientRect();
        expect(hitStackHasChannelRow(searchBox.left + searchBox.width / 2, searchBox.top + searchBox.height / 2)).to.equal(false);
        expect(hitStackHasChannelRow(titleBox.left + titleBox.width / 2, titleBox.top + titleBox.height / 2)).to.equal(false);
    });
});
