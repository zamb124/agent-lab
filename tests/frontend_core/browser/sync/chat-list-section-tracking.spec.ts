/**
 * Список чатов: подзаголовок секции на общем трекинге,
 * пустой список, поиск, фильтр групп и мобильный режим.
 */

import { searchControl } from '../helpers/dom.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { bootstrapChatList } from './chat-list-fixture.js';
import { seedSyncTranslations } from './fixtures.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import '../../../../apps/sync/ui/components/sync-chat-list.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT_SIDEBAR = '/tmp/sync-chat-list-sidebar.png';
const SHOT_GROUPS = '/tmp/sync-chat-list-groups.png';
const SHOT_SEARCH = '/tmp/sync-chat-list-empty-search.png';
const SHOT_PAGE = '/tmp/sync-chat-list-page.png';
const SHOT_EMPTY = '/tmp/sync-chat-list-empty.png';

const LONG_CHANNEL = 'Ночная смена поддержки клиентов и выездных бригад на этих выходных';
const LONG_MEMBER = 'Очень длинное имя участника которое не помещается в строку';

function channel(fields: {
    channel_id: string;
    type: 'group' | 'direct' | 'support';
    name: string;
    last_message_at: string;
    last_message_preview: string;
    peer?: { user_id: string; display_name: string };
}) {
    return {
        channel_id: fields.channel_id,
        namespace: 'default',
        type: fields.type,
        name: fields.name,
        is_private: false,
        created_at: '2026-11-01T10:00:00Z',
        created_by_user_id: 'u-me',
        last_message_at: fields.last_message_at,
        last_message_preview: fields.last_message_preview,
        unread_count: 0,
        peer: fields.peer ?? null,
    };
}

const CHANNELS = [
    channel({
        channel_id: 'ch-support',
        type: 'group',
        name: 'Support desk',
        last_message_at: '2026-11-20T18:00:00Z',
        last_message_preview: 'Клиент ждёт ответ',
    }),
    channel({
        channel_id: 'ch-anna',
        type: 'direct',
        name: 'dm-anna',
        last_message_at: '2026-11-20T12:00:00Z',
        last_message_preview: 'Договорились',
        peer: { user_id: 'u-anna', display_name: 'Анна Соколова' },
    }),
    channel({
        channel_id: 'ch-night',
        type: 'group',
        name: LONG_CHANNEL,
        last_message_at: '2026-11-19T09:00:00Z',
        last_message_preview: 'График на выходные',
    }),
];

const MEMBERS = [
    { user_id: 'u-anna', name: 'Анна Соколова', is_online: false, last_seen_at: '2026-11-20T12:00:00Z' },
    { user_id: 'u-ilya', name: 'Илья Петров', is_online: true, last_seen_at: null },
    { user_id: 'u-long', name: LONG_MEMBER, is_online: false, last_seen_at: null },
];

function seedLists(channels: typeof CHANNELS, members: typeof MEMBERS) {
    const bus = getPlatformBus();
    bus.dispatch(channelsResource.events.LIST_LOADED, { items: channels }, { source: 'local' });
    bus.dispatch(companyMembersResource.events.LIST_LOADED, { items: members }, { source: 'local' });
    bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'channel', params: { channelId: 'ch-support' } });
    bus.dispatch('sync/channels/channel_selected', { channelId: 'ch-anna' }, { source: 'local' });
}

function list(): HTMLElement {
    const el = document.querySelector('sync-chat-list');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('chat list required');
    }
    return el;
}

function deepText(root: ParentNode): string {
    let acc = '';
    for (const node of root.childNodes) {
        if (node instanceof HTMLElement) {
            if (node.shadowRoot !== null) acc += deepText(node.shadowRoot);
            acc += deepText(node);
        } else if (node.nodeType === Node.TEXT_NODE) {
            acc += node.textContent ?? '';
        }
    }
    return acc;
}

function text(): string {
    const root = list().shadowRoot;
    if (root === null) throw new Error('chat list shadow required');
    return deepText(root);
}

function subheader(): HTMLElement | null {
    const el = list().shadowRoot?.querySelector('.section-subheader');
    return el instanceof HTMLElement ? el : null;
}

function searchInput(): HTMLInputElement {
    const el = searchControl(list().shadowRoot?.querySelector('.search-box'));
    if (!(el instanceof HTMLInputElement)) throw new Error('chat search required');
    return el;
}

function scopeButton(label: string): HTMLButtonElement {
    const buttons = list().shadowRoot?.querySelectorAll('.search-scope-btn') ?? [];
    for (const button of buttons) {
        if (button instanceof HTMLButtonElement && button.getAttribute('aria-label') === label) return button;
    }
    throw new Error(`scope button ${label} required`);
}

function hasInitials(root: ParentNode): boolean {
    if (root.querySelector('.pastel-initials') instanceof HTMLElement) return true;
    for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot !== null && hasInitials(el.shadowRoot)) return true;
    }
    return false;
}

function images(root: ParentNode): HTMLImageElement[] {
    const found: HTMLImageElement[] = [];
    for (const el of root.querySelectorAll('*')) {
        if (el instanceof HTMLImageElement) found.push(el);
        if (el.shadowRoot !== null) found.push(...images(el.shadowRoot));
    }
    return found;
}

async function shoot(path: string, end: HTMLElement) {
    const host = list();
    const box = host.getBoundingClientRect();
    const endBox = end.getBoundingClientRect();
    const height = endBox.bottom - box.top + 12;
    if (box.width < 200 || height < 80 || box.top + height > window.innerHeight) {
        throw new Error(`chat list clip ${box.width}x${height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('sync chat list section tracking', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        bootstrapChatList();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('различает три одинаковых чата по компании и ищет по поддомену и идентификатору', async () => {
        await setViewport({width: 390, height: 844});
        await fixture<TestEl>(html`<sync-chat-list mode="page"></sync-chat-list>`);
        const addresses = ['north', 'south', 'system'];
        const support = addresses.map(addr => ({
            ...channel({
                channel_id: `ch-${addr}`, type: 'support', name: 'Поддержка',
                last_message_at: '2026-11-20T18:00:00Z', last_message_preview: '',
            }),
            owner_company_name: addr === 'system' ? 'System' : 'Компания с одним названием',
            company_id: `tenant-${addr}`,
            owner_company_subdomain: addr,
        }));
        seedLists(support, []);
        seedSyncTranslations();
        await elementUpdated(list());
        const labels = () => Array.from(list().shadowRoot?.querySelectorAll('sync-channel-row') ?? [],
            row => row.shadowRoot?.querySelector('.row-body')?.getAttribute('aria-label') ?? '');
        await waitUntil(() => labels().length === 3 && labels().every(label => label.includes('@')), 'three labelled rows');
        expect(new Set(labels()).size).to.equal(3);
        expect(list().scrollWidth).to.be.at.most(list().clientWidth);
        const input = searchInput();
        for (const [query, expected] of [['@NORTH', '@north'], ['tenant-south', '@south'], ['System', '@system']] as const) {
            input.value = query;
            input.dispatchEvent(new Event('input', {bubbles: true}));
            await waitUntil(() => labels().length === 1 && labels().some(label => label.includes(expected)), query);
        }
    });

    it('не прячет открытый канал и обычные чаты, ищет за пределами последних трёх компаний', async () => {
        await fixture<TestEl>(html`<sync-chat-list mode="page"></sync-chat-list>`);
        const companies = Array.from({length: 10}, (_, i) => ({
            ...channel({channel_id: `c-${i}`, type: 'support', name: 'Поддержка',
                last_message_at: `2026-11-20T1${i}:00:00Z`, last_message_preview: ''}),
            company_id: `tenant-${i}`, owner_company_name: 'Север', owner_company_subdomain: `north-${i}`,
        }));
        seedLists([...companies, ...CHANNELS], []);
        seedSyncTranslations();
        getPlatformBus().dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {routeKey: 'channel', params: {channelId: 'c-0'}});
        const rows = () => list().shadowRoot!.querySelectorAll('sync-channel-row').length;
        const button = () => list().shadowRoot!.querySelector<HTMLButtonElement>('.show-support');
        await waitUntil(() => rows() === 7 && text().includes('@north-0') && text().includes('@north-9'), 'active channel');
        expect(text()).to.include('Support desk');
        expect(text()).not.to.include('@north-5');
        expect(button()!.getAttribute('aria-expanded')).to.equal('false');
        expect(button()!.getAttribute('aria-label')).to.equal('All support chats · 10');
        button()!.click();
        await waitUntil(() => rows() === 13, 'all support channels');
        expect(button()!.getAttribute('aria-expanded')).to.equal('true');
        button()!.click();
        await waitUntil(() => rows() === 7, 'collapsed list');
        const input = searchInput();
        input.value = 'north';
        input.dispatchEvent(new Event('input', {bubbles:true}));
        await waitUntil(() => rows() === 10 && text().includes('@north-5'), 'full search');
        expect(button()).to.equal(null);
    });

    it('подзаголовок совпадает с секцией, список переживает поиск, фильтр и пустоту', async () => {
        const frame = await fixture<TestEl>(html`
            <div id="frame" style="width:320px;height:760px;display:flex;background:var(--bg-primary);">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <span id="accent" style="display:none;color:var(--accent);background:var(--accent-subtle);"></span>
                <span id="page-pad" style="display:none;padding:var(--island-page-inset);"></span>
                <sync-chat-list mode="sidebar"></sync-chat-list>
            </div>
        `);
        const probe = document.querySelector('#probe');
        const accent = document.querySelector('#accent');
        const pagePad = document.querySelector('#page-pad');
        const shell = document.querySelector('#frame');
        if (!(probe instanceof HTMLElement) || !(accent instanceof HTMLElement) || !(pagePad instanceof HTMLElement) || !(shell instanceof HTMLElement)) {
            throw new Error('chat list probes required');
        }
        seedLists(CHANNELS, MEMBERS);
        seedSyncTranslations();
        await elementUpdated(list());
        await waitUntil(
            () => text().includes('Support desk') && text().includes('Start a chat') && text().includes('Илья Петров'),
            'chat list rendered',
            { timeout: 4000 },
        );
        await waitUntil(
            () => {
                const root = list().shadowRoot;
                if (root === null) return false;
                const imgs = images(root);
                if (imgs.length === 0) return hasInitials(root);
                return imgs.every((img) => img.complete && img.naturalWidth > 0);
            },
            'chat avatars painted',
            { timeout: 4000 },
        );

        const title = list().shadowRoot?.querySelector('.section-title');
        const label = subheader();
        if (!(title instanceof HTMLElement) || label === null) throw new Error('chat section titles required');
        expect(title.textContent).to.equal('Chats');
        expect(label.textContent).to.equal('Start a chat');
        expect(getComputedStyle(title).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
        expect(getComputedStyle(label).fontSize).to.equal(getComputedStyle(probe).fontSize);
        expect(getComputedStyle(label).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
        expect(list().shadowRoot?.querySelector('.section-action-btn')?.getAttribute('title')).to.equal('Create channel');

        const rows = [...(list().shadowRoot?.querySelectorAll('sync-channel-row') ?? [])];
        const rowText = rows.map((row) => deepText(row.shadowRoot ?? row));
        expect(rowText[0]).to.contain('Support desk');
        expect(rowText[1]).to.contain('Анна Соколова');
        expect(rowText[2]).to.contain(LONG_CHANNEL);
        expect(rows[0]?.hasAttribute('data-selected')).to.equal(true);
        expect(rows[1]?.hasAttribute('data-selected')).to.equal(false);
        const longTitle = rows[2]?.shadowRoot?.querySelector('.title');
        if (!(longTitle instanceof HTMLElement)) throw new Error('long channel title required');
        expect(getComputedStyle(longTitle).textOverflow).to.equal('ellipsis');
        expect(longTitle.scrollWidth).to.be.greaterThan(longTitle.clientWidth);

        const memberRows = [...(list().shadowRoot?.querySelectorAll('sync-direct-member-row') ?? [])];
        const memberText = memberRows.map((row) => deepText(row.shadowRoot ?? row)).join('\n');
        expect(memberText).to.contain('Илья Петров');
        expect(memberText).to.contain(LONG_MEMBER);
        expect(memberText).to.not.contain('Анна Соколова');
        const longMember = memberRows[1]?.shadowRoot?.querySelector('.name');
        if (!(longMember instanceof HTMLElement)) throw new Error('long member name required');
        expect(longMember.scrollWidth).to.be.greaterThan(longMember.clientWidth);
        const lastMember = memberRows[memberRows.length - 1];
        if (!(lastMember instanceof HTMLElement)) throw new Error('last member required');
        await shoot(SHOT_SIDEBAR, lastMember);

        scopeButton('Search in groups and channels').click();
        await elementUpdated(list());
        await waitUntil(() => subheader() === null && text().includes('Support desk') && !text().includes('Илья Петров'), 'groups scope', { timeout: 4000 });
        const groupsButton = scopeButton('Search in groups and channels');
        const directButton = scopeButton('Search in direct messages');
        expect(groupsButton.getAttribute('aria-pressed')).to.equal('true');
        expect(directButton.getAttribute('aria-pressed')).to.equal('false');
        const accentSwatch = document.createElement('span');
        accentSwatch.style.backgroundColor = 'var(--accent-subtle)';
        document.body.appendChild(accentSwatch);
        await waitUntil(
            () => getComputedStyle(groupsButton).color === getComputedStyle(accent).color
                && getComputedStyle(groupsButton).backgroundColor === getComputedStyle(accentSwatch).backgroundColor,
            `groups button color ${getComputedStyle(groupsButton).color} background ${getComputedStyle(groupsButton).backgroundColor}`,
            { timeout: 1000 },
        );
        expect(getComputedStyle(directButton).color).to.not.equal(getComputedStyle(groupsButton).color);
        expect(text()).to.not.contain('Анна Соколова');
        const groupRows = list().shadowRoot?.querySelectorAll('sync-channel-row');
        const lastGroup = groupRows?.[groupRows.length - 1];
        if (!(lastGroup instanceof HTMLElement)) throw new Error('group row required');
        await shoot(SHOT_GROUPS, lastGroup);
        scopeButton('Search in groups and channels').click();
        await elementUpdated(list());
        await waitUntil(() => text().includes('Илья Петров'), 'scope cleared', { timeout: 4000 });

        scopeButton('Search in direct messages').click();
        await elementUpdated(list());
        await waitUntil(() => text().includes('Анна Соколова') && !text().includes('Support desk'), 'direct scope', { timeout: 4000 });
        expect(subheader()?.textContent).to.equal('Start a chat');
        scopeButton('Search in direct messages').click();
        await elementUpdated(list());
        await waitUntil(() => text().includes('Support desk'), 'direct scope cleared', { timeout: 4000 });

        await waitUntil(
            () => scopeButton('Search in groups and channels').getAttribute('aria-pressed') === 'false'
                && scopeButton('Search in direct messages').getAttribute('aria-pressed') === 'false',
            'search scope idle',
            { timeout: 1000 },
        );
        const input = searchInput();
        input.value = 'zzzz';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(list());
        await waitUntil(() => text().includes('No results') && subheader() === null, 'empty search', { timeout: 4000 });
        expect(list().shadowRoot?.querySelector('sync-channel-row')).to.equal(null);
        const emptySearch = list().shadowRoot?.querySelector('platform-empty-state');
        if (!(emptySearch instanceof HTMLElement)) throw new Error('empty search state required');
        expect(emptySearch.getAttribute('title')).to.equal('No results');
        const idleGroups = scopeButton('Search in groups and channels');
        const idleDirect = scopeButton('Search in direct messages');
        expect(idleGroups.getAttribute('aria-pressed')).to.equal('false');
        expect(idleDirect.getAttribute('aria-pressed')).to.equal('false');
        expect(idleGroups.classList.contains('is-active')).to.equal(false);
        expect(getComputedStyle(idleGroups).backgroundColor).to.equal(getComputedStyle(idleDirect).backgroundColor);
        await shoot(SHOT_SEARCH, emptySearch);
        input.value = '';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        await elementUpdated(list());
        await waitUntil(() => text().includes('Support desk'), 'search cleared', { timeout: 4000 });

        list().setAttribute('mode', 'page');
        shell.style.width = '388px';
        await setViewport({ width: 420, height: 900 });
        await elementUpdated(list());
        const header = list().shadowRoot?.querySelector('.header');
        if (!(header instanceof HTMLElement)) throw new Error('chat header required');
        expect(getComputedStyle(header).paddingLeft).to.equal(getComputedStyle(pagePad).paddingLeft);
        expect(getComputedStyle(header).paddingRight).to.equal(getComputedStyle(pagePad).paddingRight);
        expect(subheader()?.textContent).to.equal('Start a chat');
        const pageMember = list().shadowRoot?.querySelector('sync-direct-member-row:last-of-type');
        if (!(pageMember instanceof HTMLElement)) throw new Error('page member required');
        await shoot(SHOT_PAGE, pageMember);

        seedLists([], []);
        seedSyncTranslations();
        await elementUpdated(list());
        await waitUntil(() => text().includes('No chats yet.') && subheader() === null, 'empty company', { timeout: 4000 });
        expect(searchInput().value).to.equal('');
        expect(list().shadowRoot?.querySelector('sync-channel-row')).to.equal(null);
        expect(list().shadowRoot?.querySelector('sync-direct-member-row')).to.equal(null);
        const empty = list().shadowRoot?.querySelector('platform-empty-state');
        if (!(empty instanceof HTMLElement)) throw new Error('empty company state required');
        await shoot(SHOT_EMPTY, empty);
        void frame;
    });
});
