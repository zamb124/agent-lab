import {workItemCreateForm, workItemsResource} from '@platform/lib/events/resources/work-items.resource.js';
import {platformWs} from '@platform/lib/events/effects/ws.effect.js';
import '@platform/lib/components/platform-modal-stack.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {fixture, fixtureCleanup, html, expect, waitUntil} from '../helpers/render.js';
import {expectToolbarGeometry} from '../helpers/control-geometry.js';
import {ensureTokensLoaded, qs, searchControl, shadow, type TestEl} from '../helpers/dom.js';
import '../../../../apps/sync/ui/components/sync-guide-picker.js';

describe('Support guide picker', () => {
    const original = window.fetch;
    const originalRequest = platformWs.request;
    afterEach(() => {
        document.querySelectorAll('worktracker-work-item-create-modal, platform-modal-stack').forEach(node => node.remove());
        fixtureCleanup();
        platformWs.request = originalRequest;
        window.fetch = original;
    });

    async function mount() {
        await bootstrapLocalizedTestBus('sync',{factories:[workItemsResource,workItemCreateForm]});
        await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        const links: string[] = [];
        const node = await fixture<TestEl>(html`<sync-guide-picker
            .insert=${(link: string) => links.push(link)}></sync-guide-picker>`);
        const root = shadow(node);
        const click = (selector:string) => root.querySelector<HTMLElement>(selector)!.click();
        const calls: string[] = [];
        const catalog = {items:[
            {level:1, title:'Обсудить вопрос', location:'scenarios/sync/chat/'},
            {level:1, title:'Создать задачу', location:'scenarios/worktracker/task/'},
        ]};
        window.fetch = async (input, init) => {
            const path = String(input);
            if (!path.startsWith(`/documentation/`)) return original(input,init);
            calls.push(path);
            expect(init?.credentials).to.equal('omit');
            if (path.endsWith('search.json')) return Response.json(catalog);
            return new Response(`<link rel="canonical" href="https://example.test${path}">`);
        };
        click('.open');
        await waitUntil(() => root.querySelectorAll('.results button').length === 2);
        return {links,node,root,click,calls};
    }

    it('keeps queries local and verifies the selected page before inserting a draft link', async () => {
        await ensureTokensLoaded();
        const {links,root,click,calls} = await mount();
        const search = qs(root, 'platform-modal-search-field').getBoundingClientRect();
        const close = qs(shadow(qs(root, '.close')), 'button').getBoundingClientRect();
        expect(close.height).to.be.closeTo(search.height, 0.5);
        expect(close.width).to.equal(close.height);
        const input = searchControl(root.querySelector('platform-modal-search-field'))!;
        input.value = 'worktracker задачу';
        input.dispatchEvent(new Event('input',{bubbles:true}));
        await waitUntil(() => root.querySelectorAll('.results button').length === 1);
        expect(calls).to.deep.equal(['/documentation/search.json']);
        click('.results button');
        await waitUntil(() => !!root.querySelector('.add-link'));
        expectToolbarGeometry([...root.querySelectorAll('header platform-button')].map(btn => qs(shadow(btn), 'button')));
        expect(links).to.have.length(0);
        click('.add-link');
        await waitUntil(() => !!root.querySelector('.open'));
        expect(links).to.have.length(1);
        expect(links[0]).to.contain('Создать задачу\n');
        expect(links[0]).to.contain('/documentation/scenarios/worktracker/task/');
        expect(calls).to.have.length(2);
    });

    it('creates an independent editorial task only after review without touching the customer reply', async () => {
        const {links,root,click} = await mount();
        const actions: unknown[] = [];
        platformWs.request = ({type,payload}) => {
            actions.push({type,payload});
            return Promise.resolve({work_item_id:'editorial'});
        };
        click('.results button');
        await waitUntil(() => !!root.querySelector('.suggest'));
        click('.back');
        await waitUntil(() => !!root.querySelector('.results'));
        click('.results button');
        await waitUntil(() => !!root.querySelector('.suggest'));
        const url = root.querySelector('a')!.href;
        click('.suggest');
        const modal = () => document.querySelector('worktracker-work-item-create-modal')?.shadowRoot;
        await waitUntil(() => modal()?.querySelectorAll('platform-field').length === 2);
        expect(modal()!.textContent).to.contain('Новая задача');
        expect(actions).to.have.length(0);
        modal()!.querySelector('form')!.dispatchEvent(new SubmitEvent('submit',{cancelable:true,bubbles:true}));
        await waitUntil(() => !!actions.length);
        expect(actions).to.deep.equal([{
            type:'worktracker/work_items/create_requested', payload:{
                title:'Обновить инструкцию «Обсудить вопрос»', description:url, priority:'normal',
            },
        }]);
        await waitUntil(() => !modal());
        expect(links).to.have.length(0);
        expect(root.querySelector('.add-link')).to.exist;
    });

    it('leaves the draft alone on failure or when the operator switches conversations', async () => {
        const {links,node,root,click} = await mount();
        window.fetch = async () => new Response('',{status:403});
        click('.results button');
        await waitUntil(() => !!root.querySelector('[role=alert]'));
        let finish!: (value:Response) => void;
        window.fetch = () => new Promise(resolve => {finish = resolve;});
        click('.results button');
        node.remove();
        finish(new Response('<link rel="canonical" href="https://example.test/documentation/scenarios/sync/chat/">'));
        await new Promise(resolve => requestAnimationFrame(resolve));
        expect(links).to.have.length(0);
    });
});
