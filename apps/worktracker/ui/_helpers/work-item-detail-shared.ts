/**
 * Общие хелперы для UI деталей WorkItem.
 */

import { workItemAssigneeUserId } from '@platform/lib/utils/work-item-display.js';
import { isOwnQuestion, isTerminalWorkItemState } from '@platform/lib/utils/work-item-state.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export interface WorkItemAssignment {
    assignee_kind?: string;
    claimed_by_user_id?: unknown;
    user_ids?: unknown;
    [key: string]: unknown;
}

export interface WorkItemLike {
    assignment?: WorkItemAssignment;
    queue_only?: unknown;
    links?: unknown;
    kind?: string;
    interaction_policy?: { mode?: string; can_complete?: boolean; [key: string]: unknown };
    [key: string]: unknown;
}

export function workItemPropertyValues(item: WorkItemLike) {
    const assigneeId = workItemAssigneeUserId(item);
    const status = JSON.stringify([item.state, item.board_column_id]);
    const assignment = JSON.stringify([item.assignment?.work_queue_id, assigneeId]);
    return { status, assignment, assigneeId };
}

export const WORK_ITEM_STATES = [
    'open',
    'in_progress',
    'blocked',
    'done',
    'cancelled',
    'failed',
];

export const WORK_ITEM_PRIORITIES = ['low', 'normal', 'high', 'urgent'];

export function assigneeIsQueue(item: WorkItemLike) {
    const assignment = item && item.assignment;
    return assignment && typeof assignment === 'object' && assignment.assignee_kind === 'queue';
}

export function canChangeWorkItem(item: WorkItemLike, userId: unknown) {
    return !isTerminalWorkItemState(item.state) && (!item.queue_only || (
        typeof userId === 'string' && !!userId && !item.reply_intent && !isOwnQuestion(item, userId)
        && item.assignment?.claimed_by_user_id === userId
    ));
}

export function canClaimWorkItem(item: WorkItemLike, userId: unknown) {
    if (!assigneeIsQueue(item) || isTerminalWorkItemState(item.state) || item.reply_intent
        || isOwnQuestion(item, userId)) {
        return false;
    }
    const claimed = item.assignment?.claimed_by_user_id;
    return typeof claimed !== 'string' || claimed.length === 0;
}

function readWorkItemField(value: unknown): WorkItemLike | null | undefined {
    if (value == null || typeof value !== 'object') return undefined;
    if (!isPlainRecord(value)) return null;
    const item: WorkItemLike = {};
    for (const [key, field] of Object.entries(value)) item[key] = field;
    return item;
}

export function workItemFromEventPayload(payload: unknown): WorkItemLike | null {
    if (!isPlainRecord(payload)) return null;
    for (const key of ['item', 'work_item', 'result']) {
        if (!Object.prototype.hasOwnProperty.call(payload, key)) continue;
        const item = readWorkItemField(payload[key]);
        if (item === undefined) continue;
        return item;
    }
    return null;
}

export function truncateWorkItemId(workItemId: unknown): string {
    if (typeof workItemId !== 'string' || workItemId.length === 0) {
        return '';
    }
    if (workItemId.length <= 12) {
        return workItemId;
    }
    return `${workItemId.slice(0, 8)}…`;
}

/** Задачу оператора можно завершить отдельно от ответа только в режиме диалога. */
export function workItemAllowsSilentComplete(item: WorkItemLike | null): boolean {
    if (!item) return true;
    if (item.kind !== 'operator_handoff') return true;
    const policy = item.interaction_policy;
    if (!policy || typeof policy !== 'object') return false;
    return policy.mode === 'takeover' && policy.can_complete === true;
}
