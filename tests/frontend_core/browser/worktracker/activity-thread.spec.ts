import {CoreEvents} from '@platform/lib/events/index.js';
import {workItemsResource, workItemCommentOp, workItemCommentsListOp} from '@platform/lib/events/resources/work-items.resource.js';
import {platformWs, WsTransportError} from '@platform/lib/events/effects/ws.effect.js';
import {isPlainRecord} from '@platform/lib/events/payload.js';
import { sendKeys, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, loadStylesheet, qs, shadow } from '../helpers/dom.js';
import { expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import type { WorktrackerActivityThread } from '@platform/lib/components/worktracker-activity-thread.js';
import '@platform/lib/components/worktracker-activity-thread.js';

describe('Worktracker comment composer', () => {
    const original = platformWs.request;
    afterEach(() => {
        platformWs.request = original;
        fixtureCleanup();
    });

    it('keeps the editor and send action inside one focus ring while typing', async () => {
        const bus = await bootstrapLocalizedTestBus('worktracker', {factories:[workItemCommentOp, workItemCommentsListOp]});
        bus.dispatch(CoreEvents.AUTH_USER_LOADED,{user:{user_id:'agent',company_id:'system'}});
        await ensureTokensLoaded();
        await loadStylesheet('/core/frontend/static/assets/css/reset.css');
        await setViewport({ width: 390, height: 844 });
        let submissions = 0;
        platformWs.request = ({type}) => {
            if (type === 'worktracker/work_items/comments_list_requested') return Promise.resolve({items:[]});
            if (type !== 'worktracker/work_items/comment_requested') throw new Error(type);
            submissions++;
            return Promise.resolve({work_item_id:'wi-1', company_id:'system', comment_id:String(submissions),
                created_at:'2026-03-01T10:00:00Z', text:'Ready to review'});
        };
        const thread = await fixture<WorktrackerActivityThread>(html`
            <worktracker-activity-thread embedded work-item-id="wi-1"></worktracker-activity-thread>
        `);
        await waitUntil(() => !thread.loading);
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
        await waitUntil(() => submissions === 1 && !thread.commentDraft);
        await sendKeys({type:'Next note'});
        await waitUntil(() => !send.disabled);
        send.click();
        await waitUntil(() => submissions === 2 && !thread.commentDraft);
    });
});

describe('Team-only discussion', () => {
    const original = platformWs.request;
    afterEach(() => {
        platformWs.request = original;
        fixtureCleanup();
    });

    async function setup() {
        const bus = await bootstrapLocalizedTestBus('sync', {factories:[workItemsResource, workItemCommentOp, workItemCommentsListOp]});
        bus.dispatch(CoreEvents.AUTH_USER_LOADED,{user:{user_id:'agent',company_id:'system'}});
        const discussion = await fixture<WorktrackerActivityThread>(html`
            <worktracker-activity-thread team-only work-item-id="first"></worktracker-activity-thread>`);
        const view = () => discussion;
        return {discussion,view,bus};
    }

    it('clears team notes on revocation and rejects further comments without read access', async () => {
        const note = {work_item_id:'first', company_id:'system', comment_id:'note', text:'Private', created_at:'2026-03-01T09:00:00Z'};
        let allowed = true;
        platformWs.request = () => allowed ? Promise.resolve({items:[note]}) : Promise.reject(new WsTransportError('gone','not_found'));
        const {discussion,bus} = await setup();
        await waitUntil(() => discussion.comments.length === 1);
        discussion.commentDraft = 'Internal draft';
        allowed = false;
        bus.dispatch('worktracker/work_queue/access_changed', {work_queue_id:'queue', work_queue_slug:'sync-support', user_id:'agent', removed:true});
        await waitUntil(() => discussion.failure === 'load');
        bus.dispatch('worktracker/work_item/comment_created', {comment:note, work_item_id:'first'});
        expect(discussion.comments).to.have.length(0);
        expect(discussion.commentDraft).to.equal('');
        expect(shadow(discussion).textContent).not.to.contain('Private');
    });

    it('keeps unsent text after an error and only clears a confirmed Worktracker note', async () => {
        const comments: unknown[] = [];
        const attempts: unknown[] = [];
        platformWs.request = ({type,payload}) => {
            if (type === 'worktracker/work_items/comments_list_requested') return Promise.resolve({items:comments});
            if (type !== 'worktracker/work_items/comment_requested' || !isPlainRecord(payload)) throw new Error(type);
            attempts.push(payload);
            if (attempts.length === 1) return Promise.reject(new WsTransportError('offline','unavailable'));
            comments.push({...payload,comment_id:'note',company_id:'system',created_at:'2026-03-01T10:00:00Z'});
            return Promise.resolve(comments[0]);
        };
        const {view,bus} = await setup();
        await waitUntil(() => !!view() && !view().loading);
        const root = shadow(view());
        expect(root.textContent).to.contain('Только для команды поддержки');
        const field = qs(root,'platform-field');
        field.dispatchEvent(new CustomEvent('change',{detail:{value:'Internal only'}}));
        const send = qs<HTMLButtonElement>(root,'button.wt-composer-send');
        await waitUntil(() => !send.disabled);
        send.click();
        send.click();
        await waitUntil(() => !!root.querySelector('[role=alert]'));
        expect(attempts).to.deep.equal([{work_item_id:'first', files:[], text:'Internal only'}]);
        expect(view().commentDraft).to.equal('Internal only');
        expect(send.disabled).to.equal(true);
        qs<HTMLElement>(root,'[role=alert] platform-button').click();
        await waitUntil(() => !send.disabled);
        send.click();
        await waitUntil(() => !!root.querySelector('.wt-comment-text'));
        expect(view().commentDraft).to.equal('');
        expect(view().comments).to.have.length(1);
        for (const [company_id,comment_id] of [['system','note'],['other','forbidden'],['system','older']]) {
            const comment = {company_id, comment_id, work_item_id:'first', text:'one', created_at:comment_id === 'older' ? '2026-03-01T09:00:00Z' : '2026-03-01T10:00:00Z'};
            bus.dispatch('worktracker/work_item/comment_created', {comment, work_item_id:'first'});
        }
        await waitUntil(() => view().comments.length === 2);
        expect(view().comments.map(row => row.comment_id)).to.deep.equal(['older','note']);
        await view().updateComplete;
        expect(root.querySelector('[data-remote-change]')).to.equal(null);
        const text = 'Проверить накладные\nза май.';
        const incoming = {
            company_id:'system', work_item_id:'first', comment_id:'new', text, created_at:'2026-03-01T10:01:00Z',
        };
        for (const comment of [incoming, incoming, {...incoming, comment_id:'late', created_at:'2026-03-01T09:30:00Z'}]) {
            bus.dispatch('worktracker/work_item/comment_created', {comment, work_item_id:'first'});
        }
        await view().updateComplete;
        const changes = root.querySelectorAll('.wt-comment-text[data-remote-change]');
        expect(changes).to.have.length(1);
        expect(changes[0]?.textContent).to.equal(text);
        expect(view().comments).to.have.length(4);
    });

    it('rejects a late response and foreign rows after switching questions', async () => {
        let finish!: (value:unknown) => void;
        platformWs.request = ({payload}) => {
            if (!isPlainRecord(payload)) throw new Error();
            if (payload.work_item_id === 'first') return new Promise(resolve => {finish = resolve;});
            return Promise.resolve({items:[{work_item_id:'wrong',text:'foreign'}]});
        };
        const {view, discussion} = await setup();
        await waitUntil(() => !!finish && !!view());
        const first = shadow(view()).querySelector('platform-field');
        discussion.workItemId = 'second';
        await waitUntil(() => shadow(view()).querySelector('platform-field') !== first && view().failure === 'load');
        finish({items:[{work_item_id:'first',text:'late'}]});
        await new Promise(resolve => requestAnimationFrame(resolve));
        expect(view().comments).to.deep.equal([]);
        expect(view().failure).to.equal('load');
    });
});
