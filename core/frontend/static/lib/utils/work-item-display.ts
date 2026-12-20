import type { WorkItemState } from '../events/wire/worktracker.gen.js';
import { isPlainRecord } from '../events/payload.js';
/** Подписи Worktracker доступны и в Desktop, где нет шины переводов SPA. */
import en from '../../../../i18n/translations/en/platform.json' with { type: 'json' };
import ru from '../../../../i18n/translations/ru/platform.json' with { type: 'json' };

export function workItemLabels(locale: string) {
    return locale === 'ru' ? ru : en;
}

export function isWorkItemState(value: unknown): value is WorkItemState {
    return typeof value === 'string' && Object.hasOwn(ru.work_item_badge.state, value)
        && Object.hasOwn(en.work_item_badge.state, value);
}

interface WorkItemAssignment {
    assignee_kind?: string;
    user_ids?: unknown[];
    claimed_by_user_id?: unknown;
}

interface WorkItemLink {
    link_kind?: string;
    entity_id?: string;
}

export interface WorkItemLite {
    work_item_id?: string;
    title?: string;
    state?: string;
    priority?: string;
    kind?: string;
    due_date?: string;
    company_id?: string;
    created_at?: string;
    updated_at?: string;
    assignment?: WorkItemAssignment;
    links?: WorkItemLink[];
    [key: string]: unknown;
}

export type LoadedWorkItem = WorkItemLite & { work_item_id: string };

export function isLoadedWorkItem(value: unknown): value is LoadedWorkItem {
    if (!isPlainRecord(value)) return false;
    return typeof value.work_item_id === 'string' && value.work_item_id.length > 0;
}

export function isIsoDateLike(value: unknown): value is string {
    return typeof value === 'string' && value.length >= 10 && /^\d{4}-\d{2}-\d{2}/.test(value);
}

export function workItemAssigneeUserId(item: WorkItemLite): string {
    const assignment = item && item.assignment;
    if (!assignment || typeof assignment !== 'object') {
        return '';
    }
    if (assignment.assignee_kind === 'users') {
        if (!Array.isArray(assignment.user_ids) || assignment.user_ids.length === 0) {
            return '';
        }
        const userId = assignment.user_ids[0];
        return typeof userId === 'string' ? userId : '';
    }
    if (assignment.assignee_kind === 'queue') {
        const claimed = assignment.claimed_by_user_id;
        return typeof claimed === 'string' ? claimed : '';
    }
    return '';
}
