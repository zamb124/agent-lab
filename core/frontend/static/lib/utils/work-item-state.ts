import {isPlainRecord} from '../events/payload.js';
import type { WorkItemState, WorkQueue, WorkQueueAccessChanged, WorkQueueMembersList } from '../events/wire/worktracker.gen.js';

const SUPPORT_QUEUE_SLUG = 'sync-support';

export function isSupportQueue(queue: Pick<WorkQueue, 'company_id' | 'work_queue_slug'> | undefined): boolean {
    return queue?.company_id === 'system' && queue.work_queue_slug === SUPPORT_QUEUE_SLUG;
}

export function isSupportAccessChange(change: WorkQueueAccessChanged, userId: unknown): boolean {
    return change.work_queue_slug === SUPPORT_QUEUE_SLUG && change.user_id === userId;
}

export function isTerminalWorkItemState(state: unknown): state is Extract<WorkItemState, 'done' | 'cancelled' | 'failed'> {
    return state === 'done' || state === 'cancelled' || state === 'failed';
}

export function queueMemberUserIds(list: WorkQueueMembersList | null, queueId: string, role?: 'owner' | 'member'): string[] {
    if (!list) return [];
    return list.items.flatMap(row => row.work_queue_id === queueId && row.member.actor_kind === 'user'
        && (!role || row.role === role) ? [row.member.user_id] : []);
}

/** An operator can also be the customer. Request identity belongs to the immutable source. */
type QueueSource = {queue_only?:unknown; links?:unknown};

function sourceLink(item: QueueSource) {
    const source: unknown = item.queue_only && Array.isArray(item.links) && item.links[0];
    return isPlainRecord(source) ? source : null;
}

export function isSupportQuestion(item: QueueSource) {
    const source = sourceLink(item);
    return source?.link_kind === 'sync_message' || source?.link_kind === 'mail_thread';
}

export function isOwnQuestion(item: QueueSource, userId: unknown) {
    const source = sourceLink(item);
    return typeof userId === 'string' && !!userId && source?.link_kind === 'sync_message' && source.requester_user_id === userId;
}

/** A resolution only applies to the conversation position actually displayed. */
export function responseVersion(response: unknown) {
    return isPlainRecord(response) && typeof response.activity_at === 'string'
        ? {expected_activity_at: response.activity_at} : {};
}
