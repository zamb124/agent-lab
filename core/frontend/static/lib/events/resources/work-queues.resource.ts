/**
 * WorkQueue — фабрика владельца домена worktracker (worktracker SPA + HITL editor).
 */

import { CoreEvents } from '../contract.js';
import { createAsyncOp, createResourceCollection, reloadLastList, removeItem } from '../index.js';
import { isPlainRecord, isPlatformEventType } from '../payload.js';
import type { WorkQueue, WorkQueueMember, WorkQueueMembersList } from '../wire/worktracker.gen.js';

export const workQueuesResource = createResourceCollection<WorkQueue>({
    name: 'worktracker/work_queues',
    baseUrl: '/worktracker/api/v1/work-queues',
    idField: 'work_queue_id',
    latestListOnly: true,
    listFetchAllPages: true,
    onListRemoval(row, ctx, cause) {
        ctx.dispatch('worktracker/work_queues/access_lost', {work_queue_id: row.work_queue_id},
            {source: 'local', causation_id: cause});
    },
    operations: ['list', 'create', 'update'],
    transport: 'ws',
    wsTimeoutMs: 5_000,
    extraReducer: (state, event) => {
        if (!isPlatformEventType(event, 'worktracker/work_queue/access_changed') || !event.payload.removed) return state;
        return removeItem(state, event.payload.work_queue_id, 'work_queue_id');
    },
    extraEffect(event, ctx): boolean {
        if (event.type === CoreEvents.WS_CONNECTED) {
            const state = ctx.getState();
            if (!isPlainRecord(state)) return false;
            const queues = workQueuesResource.selectors.slice(state);
            return !queues.loading && !queues.refreshing && reloadLastList(ctx, workQueuesResource);
        }
        return (isPlatformEventType(event, 'worktracker/work_queue/access_changed')
            || (isPlatformEventType(event, 'worktracker/catalog/changed') && event.payload.collection === 'work_queues'))
            && reloadLastList(ctx, workQueuesResource);
    },
    toastKeys: {
        create: 'worktracker:toast.queue_created',
        update: 'worktracker:toast.queue_updated',
        update_error: 'worktracker:toast.queue_update_failed',
        create_error: 'worktracker:toast.queue_create_failed',
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'worktracker/work_queues': typeof workQueuesResource;
    }
}

export const workQueueMemberAddOp = createAsyncOp({
    name: 'worktracker/work_queue_member_add',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    commandType: 'worktracker/work_queues/member_add_requested',
    successToastKey: 'worktracker:toast.queue_member_added',
    errorToastKey: 'worktracker:toast.queue_member_add_failed',
    restMirror: { method: 'POST', path: '/worktracker/api/v1/work-queues/:work_queue_id/members' },
});

export const workQueueMemberRemoveOp = createAsyncOp({
    name: 'worktracker/work_queue_member_remove',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    commandType: 'worktracker/work_queues/member_remove_requested',
    successToastKey: 'worktracker:toast.queue_member_removed',
    errorToastKey: 'worktracker:toast.queue_member_remove_failed',
    restMirror: { method: 'POST', path: '/worktracker/api/v1/work-queues/:work_queue_id/members/remove' },
});

type QueueActor = WorkQueueMember['member'];

function isQueueActor(value: unknown): value is QueueActor {
    return isPlainRecord(value) && (value.actor_kind === 'system'
        || (value.actor_kind === 'user' && typeof value.user_id === 'string' && value.user_id.trim() !== ''));
}

function isQueueMember(row: unknown, queueId: string): row is WorkQueueMember {
    return isPlainRecord(row) && row.work_queue_id === queueId && isQueueActor(row.member)
        && (row.role === undefined || row.role === 'owner' || row.role === 'member');
}

function sameActor(left: QueueActor, right: QueueActor): boolean {
    return left.actor_kind === right.actor_kind && (left.actor_kind === 'system' || left.user_id === right.user_id);
}

export const workQueueMembersListOp = createAsyncOp<WorkQueueMembersList>({
    name: 'worktracker/work_queue_members_list',
    silent: true,
    latestResultOnly: true,
    transport: 'ws',
    wsTimeoutMs: 5_000,
    commandType: 'worktracker/work_queues/members_list_requested',
    restMirror: { method: 'GET', path: '/worktracker/api/v1/work-queues/:work_queue_id/members' },
    extraReducer: (state, event, events) => {
        if (event.type === events.REQUESTED) return {...state, lastResult: null};
        const request = state.lastRequest?.payload;
        if (!isPlainRecord(request) || typeof request.work_queue_id !== 'string') return state;
        const queueId = request.work_queue_id;
        const payload = event.payload;
        if (event.type === events.SUCCEEDED) {
            const result = state.lastResult;
            if (!result || !Array.isArray(result.items) || !result.items.every(row => isQueueMember(row, queueId))) {
                throw new Error('workQueueMembersListOp: expected members of the requested queue');
            }
            return state;
        }
        if (!state.lastResult || !isPlainRecord(payload)) return state;
        const {items} = state.lastResult;
        if (event.type === workQueueMemberAddOp.events.SUCCEEDED) {
            const added = payload.result;
            if (!isQueueMember(added, queueId)) return state;
            const rest = items.filter(row => !sameActor(row.member, added.member));
            return {...state, lastResult: {items: [...rest, added]}};
        }
        if (event.type === workQueueMemberRemoveOp.events.SUCCEEDED) {
            const removed = payload.request;
            if (!isQueueMember(removed, queueId)) return state;
            return {...state, lastResult: {items: items.filter(row => !sameActor(row.member, removed.member))}};
        }
        return state;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'worktracker/work_queue_members_list': typeof workQueueMembersListOp;
        'worktracker/work_queue_member_add': typeof workQueueMemberAddOp;
        'worktracker/work_queue_member_remove': typeof workQueueMemberRemoveOp;
    }
}
