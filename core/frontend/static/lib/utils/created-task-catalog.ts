import { readInstantMilliseconds } from './instant.js';
import { isWorkItemState } from './work-item-display.js';
import { HttpError, httpRequest } from '../events/http.js';
import { isPlainRecord } from '../events/payload.js';

export type TaskLookup = { before_work_item_id: string | null } | { work_item_id: string };

export interface TaskWorkspace {
    catalog: CreatedTaskCatalog;
    userId: string;
    companyId: string;
}

export class CreatedTaskCatalog {
    constructor(
        private readonly baseUrl: string,
        private readonly credentials: RequestCredentials,
        private readonly headers: () => Promise<Record<string, string>>,
        private readonly canRead: () => boolean,
    ) {}

    /** Личный список живёт только в открытом выборе, вне истории и снимков сеанса. */
    async list(userId: string, companyId: string, lookup: TaskLookup, signal: AbortSignal) {
        if (!this.canRead() || !userId || !companyId) throw new Error('worktracker: personal workspace required');
        const root = new URL(this.baseUrl, location.href);
        const url = new URL('/worktracker/api/v1/work-items', root);
        const headers = await this.headers();
        if (!this.canRead()) throw new Error('worktracker: personal workspace closed');
        const limit = 'work_item_id' in lookup ? 1 : 5;
        let page: unknown;
        try {
            page = await httpRequest({
                url: url.href, query: { created_by_me: true, limit, ...lookup },
                headers, credentials: this.credentials, signal,
            });
        } catch (error) {
            if (error instanceof HttpError && error.status === 403) return 'forbidden' as const;
            throw error;
        }
        if (!this.canRead() || !isPlainRecord(page) || !Array.isArray(page.items) || page.items.length > limit
            || page.offset !== 0 || page.limit !== limit || typeof page.total !== 'number'
            || !Number.isSafeInteger(page.total) || page.total < 0) throw new Error('worktracker: invalid work items page');
        const items = page.items.map((item: unknown) => {
            if (!isPlainRecord(item) || item.company_id !== companyId || !isPlainRecord(item.created_by)
                || item.created_by.actor_kind !== 'user' || item.created_by.user_id !== userId
                || ('work_item_id' in lookup && lookup.work_item_id !== item.work_item_id)
                || typeof item.work_item_id !== 'string' || !item.work_item_id || typeof item.title !== 'string'
                || !isWorkItemState(item.state) || typeof item.created_at !== 'string'
                || readInstantMilliseconds(item.created_at) === null) throw new Error('worktracker: invalid personal task');
            return { work_item_id: item.work_item_id, title: item.title, created_at: item.created_at, state: item.state };
        });
        return { items, total: page.total };
    }
}
