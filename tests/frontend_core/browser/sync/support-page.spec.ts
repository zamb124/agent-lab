import {PLATFORM_LARA_TOGGLE_EVENT} from '@platform/lib/flow-ui/shell/preferences.js';
import {companyReturnPath} from '@platform/lib/utils/company-url.js';
import {loginReturnPath} from '@platform/lib/utils/auth-redirect.js';
import {isPlainRecord} from '@platform/lib/events/payload.js';
import {useChannel} from './channel-fixture.js';
import {shot} from '../helpers/screenshot.js';
import {setViewport} from '@web/test-runner-commands';
import {CoreEvents, getPlatformBus} from '@platform/lib/events/index.js';
import {platformWs, WsTransportError} from '@platform/lib/events/effects/ws.effect.js';
import {channelsResource} from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import {syncSupportResolveOp} from '../../../../apps/sync/ui/events/resources/support.resource.js';
import '../../../../apps/sync/ui/pages/sync-support-page.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {fixture, fixtureCleanup, html, expect, waitUntil} from '../helpers/render.js';
import {loadStylesheet, shadow, type TestEl} from '../helpers/dom.js';

describe('Support destination', function () {
    const original = platformWs.request;
    afterEach(() => {
        fixtureCleanup();
        platformWs.request = original;
    });

    const destination = {
        type: 'support', channel_id: 'p7', company_id: 'north',
        owner_company_name: 'Север', support_requester_id: 'anna',
    };

    async function open(callback: () => Promise<typeof destination>) {
        const bus = await bootstrapLocalizedTestBus('sync', {factories: [channelsResource, syncSupportResolveOp]});
        const login = (user_id: string, company_id: string) => {
            bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id, company_id}});
        };
        login('anna', 'north');
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {routeKey:'support', params:{}, search:'?private=1&from=wiki'});
        const routes: unknown[] = [];
        const requests: unknown[] = [];
        bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => { routes.push(event.payload); });
        platformWs.request = ({type, payload}) => {
            if (type === 'sync/channels/list_requested') return Promise.resolve({items:[], total:0, limit:100, offset:0});
            if (type !== 'sync/support/resolve_requested') throw new Error(type);
            requests.push(payload);
            return callback();
        };
        const target = await fixture<TestEl>(html`<sync-support-page></sync-support-page>`);
        await waitUntil(() => requests.length === 1, 'one resolve request');
        return {root: shadow(target), requests, routes, login};
    }

    for (const signedIn of [false, true]) {
        it(`returns via ${signedIn ? 'company selection' : 'login'} without leaking arbitrary query parameters`, async () => {
            const bus = await bootstrapLocalizedTestBus('sync', {factories:[channelsResource, syncSupportResolveOp]});
            if (signedIn) bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user:{user_id:'anna'}});
            else bus.dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, {});
            bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {routeKey:'support',params:{},
                search:'?private=1&from=documents&topic=upload&address=private&return_path=//unexpected.test'});
            let requests = 0;
            platformWs.request = async () => { requests++; throw new Error('No session'); };
            const page = await fixture<TestEl>(html`<sync-support-page></sync-support-page>`);
            const root = shadow(page);
            const url = new URL(root.querySelector<HTMLAnchorElement>('.resume')!.href);
            expect(url.pathname).to.equal(signedIn ? '/select-company' : '/login');
            expect(signedIn ? companyReturnPath(url) : loginReturnPath(url)).to.equal(
                '/sync/support?from=documents&topic=upload&private=1');
            expect(root.querySelector<HTMLAnchorElement>('.address')?.href).to.equal('mailto:support@linnex.io');
            expect(requests).to.equal(0);
        });
    }

    it('can retry a failed lookup without opening a different audience', async () => {
        let calls = 0;
        const {root, routes, requests} = await open(async () => {
            if (++calls === 1) throw new WsTransportError('Timeout', 'ws_timeout');
            return destination;
        });
        await waitUntil(() => !!root.querySelector('[role=alert]'));
        expect(routes.length).to.equal(0);
        root.querySelector<HTMLElement>('platform-button')!.click();
        await waitUntil(() => routes.length === 1);
        expect(requests).to.deep.equal([{private:true},{private:true}]);
    });

    for (const [label, invalid] of Object.entries({
        company: {company_id:'south'}, anonymous: {owner_company_name:''}, channel: {channel_id:''},
        requester: {support_requester_id:'olga'}, audience: {support_requester_id:''}, type: {type:'group'},
    })) {
        it(`rejects an incorrect ${label} and allows a verified retry`, async () => {
            let valid = false;
            const {root, routes, requests} = await open(() => Promise.resolve(valid ? destination : {...destination, ...invalid}));
            await waitUntil(() => !!root.querySelector('[role=alert]'), 'recovery options');
            expect(routes).to.have.length(0);
            expect(requests).to.deep.equal([{private:true}]);
            const actions = root.querySelectorAll<HTMLElement>('platform-button');
            expect(actions.length).to.equal(2);
            expect(root.querySelector<HTMLAnchorElement>('.help')?.pathname).to.equal('/support');
            expect(root.querySelector<HTMLAnchorElement>('.address')?.href).to.equal('mailto:support@linnex.io');
            valid = true;
            actions[0]!.click();
            await waitUntil(() => routes.length === 1, 'verified destination');
            expect(routes[0]).to.deep.equal({routeKey:'channel', params:{channelId:'p7'}, replace:true, search:'?from=wiki'});
            expect(requests).to.have.length(2);
        });
    }

    for (const [user, company] of [['anna','south'], ['olga','north']] as const) {
        it(`ignores a late result after switching to ${user} in ${company}`, async () => {
            let complete!: (result: typeof destination) => void;
            const delayed = new Promise<typeof destination>(resolve => { complete = resolve; });
            const {root, routes, login} = await open(() => delayed);
            login(user, company);
            complete(destination);
            await waitUntil(() => !!root.querySelector('[role=alert]'));
            expect(routes).to.have.length(0);
        });
    }
});

function holdSearch() {
    let resolve!: (value:unknown) => void;
    const promise = new Promise<unknown>(done => { resolve = done; });
    return {resolve,promise};
}

describe('Customer question history', () => {
    const channel = useChannel({channelId:'shared', locale:'ru', failure:'network', pending:'load', unread:0});
    const result = (channel_id:string, preview:string) => ({items:[{
        channel_id, root_message_id:'question', preview, created_at:'2026-03-01T10:00:00Z', support_state:'open',
    }],has_more:false});

    async function history(search: (scope: unknown) => Promise<unknown>) {
        const bus = getPlatformBus();
        const login = (company_id: string) => bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user:{user_id:'anna',company_id}});
        await loadStylesheet('/core/frontend/static/assets/css/reset.css');
        login('north');
        const company = {...channel.channel, type:'support', company_id:'north',
            owner_company_name:'Студия Север', owner_company_subdomain:'north'};
        const items = [company, {...company,channel_id:'mine',support_requester_id:'anna',support_requester_name:'Анна'},
            {...company,channel_id:'peer',support_requester_id:'peer'}, {...company,channel_id:'other',company_id:'south'}];
        const routes:unknown[] = [];
        bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => { routes.push(event.payload); });
        platformWs.request = ({type,payload}) => {
            if (type === 'sync/channels/list_requested') return Promise.resolve({items, total:items.length, offset:0,limit:200});
            if (type === 'sync/messages/list_requested' || type === 'sync/company_members/list_requested') {
                return Promise.resolve({items:[],total:0,offset:0,limit:200});
            }
            if (type === 'sync/channels/typing_requested') return Promise.resolve({});
            if (type === 'sync/support/search_requested' && isPlainRecord(payload)) return search(payload.scope);
            throw new Error(type);
        };
        const target = await fixture<TestEl>(html`
            <sync-channel-page style="width:100%;height:100dvh;" .channelId=${'shared'}></sync-channel-page>`);
        const root = shadow(target);
        await waitUntil(() => !!root.querySelector('.mine'));
        const click = (key:string) => root.querySelector<HTMLElement>(key)!.click();
        return {root,click,target,routes,login};
    }

    it('distinguishes starting a new question and replying in a thread for keyboards and screen readers', async () => {
        const {root} = await history(async () => result('shared', 'Вопрос'));
        const composer = root.querySelector('sync-message-composer')!;
        const thread = await fixture<TestEl>(html`
            <sync-message-composer .channelId=${'shared'} .threadId=${'ticket'}></sync-message-composer>`);
        const question = shadow(composer).querySelector('textarea')!;
        const answer = shadow(thread).querySelector('textarea')!;
        await waitUntil(() => question.placeholder === 'Новый вопрос…' && answer.placeholder === 'Ответ по вопросу…');
        expect(question.getAttribute('aria-label')).to.equal(question.placeholder);
        expect(answer.getAttribute('aria-label')).to.equal(answer.placeholder);
    });

    it('keeps a private draft when the guide or Lara is unavailable and exposes no chat data', async () => {
        const {target,root,routes} = await history(() => Promise.resolve(result('mine','Личная тема')));
        const page = target as TestEl & {channelId:string};
        page.channelId = 'mine';
        const header = () => shadow(root.querySelector('sync-chat-header')!);
        await waitUntil(() => header().querySelector('.title')?.textContent === 'Поддержка');
        expect(header().querySelector('.subtitle')?.textContent).to.contain('@north');
        expect(header().querySelector('.subtitle')?.textContent).to.contain('Личный вопрос');
        expect(header().textContent).not.to.contain('Анна');
        expect(root.querySelector('.support-audience platform-icon')?.getAttribute('name')).to.equal('lock');
        const textarea = () => shadow(root.querySelector('sync-message-composer')!).querySelector('textarea')!;
        textarea().value = 'Личный черновик';
        textarea().dispatchEvent(new Event('input',{bubbles:true,composed:true}));
        const menu = async () => {
            header().querySelector<HTMLButtonElement>('.overflow-anchor > button')!.click();
            await waitUntil(() => !!header().querySelector('[data-action="assistant"]'));
        };
        const before = routes.length;
        await menu();
        const guide = header().querySelector<HTMLAnchorElement>('a[data-action="guide"]')!;
        expect(guide.relList.contains('noreferrer')).to.equal(true);
        expect(guide.target).to.equal('_blank');
        expect(guide.search + guide.hash).to.equal('');
        guide.addEventListener('click', event => event.preventDefault(), {once:true});
        guide.click();
        await waitUntil(() => !header().querySelector('[data-action="guide"]'));
        await menu();
        const requests:unknown[] = [];
        window.addEventListener(PLATFORM_LARA_TOGGLE_EVENT, event => {
            if (event instanceof CustomEvent) requests.push(event.detail);
        }, {once:true});
        header().querySelector<HTMLButtonElement>('[data-action="assistant"]')!.click();
        await waitUntil(() => !header().querySelector('[data-action="assistant"]'));
        expect(requests).to.deep.equal([{open:true}]);
        expect(routes.length).to.equal(before);
        expect(textarea().value).to.equal('Личный черновик');
        expect(textarea().disabled).to.equal(false);
    });

    it('keeps the operator reply editable when public search fails and resumes with a verified Wiki guide', async () => {
        const {root} = await history(() => Promise.resolve(result('shared','Вопрос')));
        const editor = await fixture<TestEl>(html`<sync-message-composer .channelId=${'shared'}
            .threadId=${'question'} .operatorAfter=${'answer'}></sync-message-composer>`);
        const area = () => shadow(editor).querySelector('textarea')!;
        const draft = 'Помогу найти страницу';
        area().value = draft;
        area().dispatchEvent(new Event('input',{bubbles:true,composed:true}));
        const picker = () => shadow(shadow(editor).querySelector('sync-guide-picker')!);
        const click = (key:string) => picker().querySelector<HTMLElement>(key)!.click();
        const original = window.fetch;
        let online = false;
        const path = '/documentation/scenarios/wiki/publish/';
        window.fetch = async (input, init) => {
            const url = String(input);
            if (!url.startsWith('/documentation/')) return original(input,init);
            expect(init?.credentials).to.equal('omit');
            expect(init?.referrerPolicy).to.equal('no-referrer');
            if (!online) return new Response('', {status:503});
            if (url === path) return new Response(`<link rel="canonical" href="https://example.test${path}">`);
            expect(url).to.equal('/documentation/search.json');
            return Response.json({items:[{level:1,title:'Публикация',location:'scenarios/wiki/publish/'}]});
        };
        try {
            click('.open');
            await waitUntil(() => !!picker().querySelector('[role=alert]'));
            expect(area().value).to.equal(draft);
            expect(area().disabled).to.equal(false);
            online = true;
            click('.retry');
            await waitUntil(() => !!picker().querySelector('.results button'));
            click('.results button');
            await waitUntil(() => !!picker().querySelector('.add-link'));
            const link = picker().querySelector('a')!;
            expect(link.pathname).to.equal(path);
            expect(link.relList.contains('noreferrer')).to.equal(true);
            expect(area().value).to.equal(draft);
            click('.add-link');
            await waitUntil(() => area().value === `${draft}\nПубликация\n${link.href}`);
            expect(shadow(root.querySelector('sync-message-composer')!).querySelector('textarea')!.value).to.equal('');
        } finally {
            window.fetch = original;
        }
    });

    it('opens the exact private thread, skips stale searches and keeps the shared draft', async () => {
        await setViewport({width:390,height:844});
        const delayed = holdSearch();
        let mine = 0;
        const {root,click,target,routes} = await history(scope => scope === 'company'
            ? Promise.resolve(result('shared','Где скачать счёт?'))
            : ++mine === 1 ? delayed.promise : Promise.resolve(result('mine','Личная тема')));
        const composer = root.querySelector('sync-message-composer')!;
        const input = shadow(composer).querySelector('textarea')!;
        input.value = 'Draft';
        input.dispatchEvent(new Event('input',{bubbles:true,composed:true}));
        click('.mine');
        await waitUntil(() => mine === 1);
        click('.company');
        await waitUntil(() => !!root.querySelector('article'));
        delayed.resolve(result('mine','Личная тема'));
        await target.updateComplete;
        expect(root.querySelector('article')?.textContent).to.contain('Где скачать счёт?');
        expect(root.textContent).not.to.contain('Личная тема');
        const action = shadow(root.querySelector('.new-question')!).querySelector('button')!;
        expect(action.textContent).to.contain('Новый вопрос');
        expect(action.getBoundingClientRect().right).to.be.at.most(window.innerWidth);
        expect(target.scrollWidth).to.be.at.most(window.innerWidth);
        await shot(target, '/tmp/sync-support-customer-phone.png');
        click('.new-question');
        await waitUntil(() => !root.querySelector('.history'));
        expect(root.querySelector('sync-message-composer')).to.equal(composer);
        expect(input.value).to.equal('Draft');
        expect(shadow(composer).activeElement).to.equal(input);
        click('.mine');
        await waitUntil(() => !!root.querySelector('article'));
        expect(root.querySelector('article')?.textContent).to.contain('Личная тема');
        click('article .reply');
        await waitUntil(() => routes.length === 1);
        expect(routes[0]).to.deep.include({routeKey:'channel',params:{channelId:'mine'},search:'?message=question'});
    });

    it('refreshes only matching visible search results after a status change, edit or withdrawal', async () => {
        let version = 0;
        const {root,click} = await history(async () => ++version < 4
            ? result('shared', 'Revision ' + version) : {items:[],has_more:false});
        click('.company');
        const shows = (expected:number) => waitUntil(() => !!root.querySelector('article')?.textContent?.includes('Revision ' + expected));
        await shows(1);
        const bus = getPlatformBus();
        const ref = {channel_id:'shared',message_id:'question'};
        bus.dispatch('sync/message/deleted', {...ref,channel_id:'other'});
        bus.dispatch('sync/message/support_changed', {...ref, support_thread_id:'question',support_state:'done',
            support_updated_at:'2026-03-01T12:00:00Z'});
        await shows(2);
        bus.dispatch('sync/message/updated', {...ref, sender:{user_id:'anna'},contents:[],sent_at:'2026-03-01T11:00:00Z'});
        await shows(3);
        bus.dispatch('sync/message/deleted', ref);
        await waitUntil(() => !!root.querySelector('.history [role=status]') && !root.querySelector('article'));
        expect(version).to.equal(4);
    });

    it('blocks another author, private company matches and stale replies after company change', async () => {
        const pending = holdSearch();
        let requests = 0;
        const {root,click,login} = await history(scope => {
            requests++;
            return requests === 3 ? pending.promise : Promise.resolve(result(scope === 'mine' ? 'peer' : 'mine','Hidden'));
        });
        for (const [index, selector] of ['.mine','.company'].entries()) {
            click(selector);
            await waitUntil(() => requests === index + 1 && !!root.querySelector('.history [role=status]'));
            expect(root.textContent).not.to.contain('Hidden');
            expect(root.querySelector('article')).to.equal(null);
        }
        click('.mine');
        await waitUntil(() => requests === 3);
        login('south');
        pending.resolve(result('mine','Hidden'));
        await waitUntil(() => !root.querySelector('.history'));
        expect(root.textContent).not.to.contain('Hidden');
    });
});
