import {describe, expect, it, vi} from 'vitest';
import {CoreEvents} from '@platform/lib/events/contract.js';
import {platformWs} from '@platform/lib/events/effects/ws.effect.js';
import {canClaimWorkItem, canChangeWorkItem} from '../../../apps/worktracker/ui/_helpers/work-item-detail-shared.js';
import {isOwnQuestion, isSupportAccessChange, isSupportQuestion, isSupportQueue, queueMemberUserIds, responseVersion} from '@platform/lib/utils/work-item-state.js';
import {
    workQueuesResource as queues, workQueueMembersListOp as roster, workQueueMemberAddOp, workQueueMemberRemoveOp,
} from '@platform/lib/events/resources/work-queues.resource.js';
import {buildCtx, type DispatchedRecord, testEvent} from '../helpers/bus-fixtures.js';

const user = (id: string, queue = 'q') => ({
    work_queue_id: queue, member: {actor_kind: 'user', user_id: id}, role: 'member',
});
const system = {work_queue_id: 'q', member: {actor_kind: 'system'}};
const request = (queue: string) => ({...testEvent(roster.events.REQUESTED, {work_queue_id: queue}), id: queue});
const success = (items: unknown[]) => testEvent(roster.events.SUCCEEDED, {result: {items}});
const add = (result: unknown) => testEvent(workQueueMemberAddOp.events.SUCCEEDED, {result});
const remove = (payload: unknown) => testEvent(workQueueMemberRemoveOp.events.SUCCEEDED, {request: payload});
function loaded() {
    const loading = roster.reducer(roster.slice.initial, request('q'));
    return roster.reducer(loading, success([user('a'), system]));
}

describe('Queue operators in Sync and Worktracker', () => {
    it('recognizes the managed System queue and only reacts to changes for the active user', () => {
        const queue = {company_id: 'system', work_queue_slug: 'sync-support'};
        expect(isSupportQueue(queue)).toBe(true);
        expect(isSupportQueue(undefined)).toBe(false);
        expect(isSupportQueue({...queue, company_id: 'customer'})).toBe(false);
        expect(isSupportQueue({...queue, work_queue_slug: 'demo'})).toBe(false);
        const grant = {...queue, work_queue_id: 'q', user_id: 'peer', removed: false};
        expect(isSupportAccessChange(grant, 'peer')).toBe(true);
        expect(isSupportAccessChange({...grant, removed: true}, 'peer')).toBe(true);
        expect(isSupportAccessChange(grant, 'lead')).toBe(false);
        expect(isSupportAccessChange({...grant, work_queue_slug: 'demo'}, 'peer')).toBe(false);
    });

    it('purges the lost queue before a refresh and rechecks the same scope on re-entry', async () => {
        const query = {limit: 42};
        const visible = [{work_queue_id:'keep'}, {work_queue_id:'drop'}];
        const state = queues.reducer(queues.slice.initial, testEvent(queues.events.LIST_LOADED, {items:visible}));
        expect(state.items).toEqual(visible);
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({[queues.sliceKey]: {...state, lastListQuery:{payload:query}}}), dispatched);
        const event = (removed:boolean) => testEvent('worktracker/work_queue/access_changed', {
            work_queue_id:'drop', work_queue_slug:'sync-support', user_id:'operator', removed,
        });
        expect(queues.reducer(state, event(false))).toBe(state);
        const next = queues.reducer(state, event(true));
        expect(next.items).toEqual([visible[0]]);
        expect(next.byId).toEqual({keep:visible[0]});
        expect(state.items).toEqual(visible);
        const pending = queues.reducer(next, testEvent(queues.events.LIST_REQUESTED, query));
        const late = testEvent(queues.events.LIST_LOADED, {items:visible});
        expect(queues.reducer(pending, {...late, meta:{...late.meta, causation_id:'before-removal'}})).toBe(pending);
        for (const change of [testEvent('other/event'), event(true), event(false)]) await queues.effect(change, ctx);
        expect(dispatched.map(item => [item.type,item.payload])).toEqual(Array(2).fill([queues.events.LIST_REQUESTED, query]));
    });

    it('rechecks the last roster after reconnect and signals removals missed while offline', async () => {
        const online = testEvent(CoreEvents.WS_CONNECTED);
        const load = testEvent(queues.events.LIST_REQUESTED, null);
        const current = queues.reducer(queues.slice.initial,
            testEvent(queues.events.LIST_LOADED, {items:[{work_queue_id:'removed'}]}));
        const dispatched: DispatchedRecord[] = [];
        const pending = queues.reducer(current, load);
        const ctx = (value:unknown) => buildCtx(() => ({[queues.sliceKey]:value}), dispatched);
        await queues.effect(online, buildCtx(() => null, dispatched));
        await queues.effect(online, ctx(pending));
        await queues.effect(online, ctx({...pending, loading:false, refreshing:true}));
        expect(dispatched).toEqual([]);
        await queues.effect(online, ctx({...pending, loading:false, refreshing:false}));
        expect(dispatched[0]?.type).toBe(queues.events.LIST_REQUESTED);
        const ws = vi.spyOn(platformWs, 'request').mockResolvedValue({items:[],total:0});
        try {
            await queues.effect(load, ctx(pending));
            expect(dispatched.at(-1)).toMatchObject({
                type:'worktracker/work_queues/access_lost', payload:{work_queue_id:'removed'}, meta:{causation_id:load.id},
            });
        } finally {
            ws.mockRestore();
        }
    });

    it('denies self-claim and changes during dispatch on every task surface', () => {
        const source = {link_kind:'sync_message', requester_user_id:'author'};
        const question = {queue_only:true, links:[source], assignment:{assignee_kind:'queue'}};
        for (const links of [null, [], [null], [{...source,link_kind:'work_item'}]]) {
            expect(isOwnQuestion({...question,links},'author')).toBe(false);
        }
        expect(isOwnQuestion({...question,queue_only:false},'author')).toBe(false);
        expect(isSupportQuestion(question)).toBe(true);
        expect(isSupportQuestion({...question,links:[{link_kind:'mail_thread'}]})).toBe(true);
        expect(isSupportQuestion({})).toBe(false);
        expect(isSupportQuestion({...question,links:[]})).toBe(false);
        expect(isOwnQuestion(question,'')).toBe(false);
        expect(isOwnQuestion(question,null)).toBe(false);
        expect(canClaimWorkItem(question,'author')).toBe(false);
        expect(canClaimWorkItem(question,'team')).toBe(true);
        expect(canChangeWorkItem(question,'team')).toBe(false);
        const claimed = {...question, assignment:{...question.assignment,claimed_by_user_id:'team'}};
        expect(canClaimWorkItem(claimed,'peer')).toBe(false);
        expect(canChangeWorkItem(claimed,'team')).toBe(true);
        expect(canChangeWorkItem(claimed,'peer')).toBe(false);
        for (const patch of [{state:'done'}, {reply_intent:{}}]) {
            expect(canChangeWorkItem({...claimed,...patch},'team')).toBe(false);
            expect(canClaimWorkItem({...question,...patch},'team')).toBe(false);
        }
        expect(canChangeWorkItem({},'peer')).toBe(true);
        expect(canClaimWorkItem({},'peer')).toBe(false);
    });

    it('updates the shared roster on reassignment and removal without duplicating actors', () => {
        let state = loaded();
        const owner = {...user('a'), role: 'owner'};
        for (const actor of [owner, owner, user('b'), system]) state = roster.reducer(state, add(actor));
        expect(state.lastResult?.items).toEqual([owner, user('b'), system]);
        expect(queueMemberUserIds(state.lastResult, 'q')).toEqual(['a', 'b']);
        expect(queueMemberUserIds(state.lastResult, 'q', 'owner')).toEqual(['a']);
        expect(queueMemberUserIds(state.lastResult, 'q', 'member')).toEqual(['b']);
        expect(queueMemberUserIds(state.lastResult, 'other')).toEqual([]);
        state = roster.reducer(state, remove({work_queue_id: 'q', member: owner.member}));
        expect(queueMemberUserIds(state.lastResult, 'q')).toEqual(['b']);
        state = roster.reducer(state, remove(system));
        expect(state.lastResult?.items).toEqual([user('b')]);
    });
    it('clears operators on switching queue, drops late completions and never reuses a failed roster', () => {
        const pending = roster.reducer(loaded(), request('next'));
        expect(queueMemberUserIds(pending.lastResult, 'q')).toEqual([]);
        const delayed = success([user('old')]);
        expect(roster.reducer(pending, {...delayed, meta: {...delayed.meta, causation_id: 'q'}})).toBe(pending);
        const failed = roster.reducer(pending, testEvent(roster.events.FAILED, {message: 'denied'}));
        expect(failed.lastResult).toBeNull();
        expect(roster.reducer(failed, add(user('late', 'next')))).toBe(failed);
        expect(roster.reducer(roster.slice.initial, add(user('x')))).toBe(roster.slice.initial);
    });
    it('ignores mutations for a different queue and malformed actors', () => {
        const state = loaded();
        for (const actor of [user('a', 'other'), user(' '), {...user('a'), role: 'invalid'}, null]) {
            expect(roster.reducer(state, add(actor))).toBe(state);
            expect(roster.reducer(state, remove(actor))).toBe(state);
        }
        expect(roster.reducer(state, testEvent('other/event', {}))).toBe(state);
    });
    it('rejects mixed responses before the handoff or duty picker can show them', () => {
        const pending = roster.reducer(roster.slice.initial, request('q'));
        for (const invalid of [null, {items: 0}, {items: [user('a'), user('b', 'other')]}, {items: [user('')]}]) {
            expect(() => roster.reducer(pending, testEvent(roster.events.SUCCEEDED, {result: invalid})))
                .toThrow(/requested queue/);
        }
        expect(roster.reducer(pending, success([])).lastResult).toEqual({items: []});
    });
});


it('binds completion to the displayed activity without sending private data', () => {
    expect(responseVersion(undefined)).toEqual({});
    expect(responseVersion({activity_at: 4})).toEqual({});
    expect(responseVersion({activity_at: '2026-03-01T10:00:00Z', title: 'secret'}))
        .toEqual({expected_activity_at: '2026-03-01T10:00:00Z'});
});
