import type { ReplyDecision } from '@platform/lib/events/wire/sync.gen.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import type { ControllerFor, OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import { sortByInstant, utcNow } from '@platform/lib/utils/instant.js';
import type { LaneMessage } from './sync-day-grouping.js';
import type { SyncChannelMessagesData } from '../events/sync.types.js';

type Store = ControllerFor<'sync/messages_store'>;
type Message = Record<string, unknown>;

// Speaker changes and call controls render frequently while the immutable feed stays the same.
const conversations = new WeakMap<SyncChannelMessagesData, readonly LaneMessage[]>();

/** The conversation and the call share the root lane. Replies stay in their thread. */
export function messageLane(channel: SyncChannelMessagesData | null | undefined, threadId = ''): readonly LaneMessage[] {
    if (!channel) return [];
    const cached = !threadId && conversations.get(channel);
    if (cached) return cached;
    const items = [...channel.items, ...Object.values(channel.pendingByLocalId)]
        .filter(item => (typeof item.thread_id === 'string' ? item.thread_id : '') === threadId
            || (!!threadId && item.support_thread_id === threadId));
    if (!items.every(isLaneMessage)) throw new Error('sync: invalid message in conversation');
    // Stable time ordering keeps server ties in message_id order even after out-of-order pushes.
    items.sort((a, b) => a.message_id < b.message_id ? -1 : a.message_id > b.message_id ? 1 : 0);
    const lane = Object.freeze(sortByInstant(items, item => item.sent_at, 'asc'));
    if (!threadId) conversations.set(channel, lane);
    return lane;
}

function isLaneMessage(item: Message): item is LaneMessage {
    return typeof item.sent_at === 'string' && typeof item.message_id === 'string'
        && (item.sender === null || (isPlainRecord(item.sender) && typeof item.sender.user_id === 'string'));
}

/** Only the surface on which the user pressed retry submits the command. */
export function retryMessage(store: Store, op: OpController, item: Message) {
    const {channel_id: channelId, local_id: localId, contents} = item;
    if (typeof channelId !== 'string' || typeof localId !== 'string' || !Array.isArray(contents)
        || item._pending || !item._error) return;
    const current = store.value.byChannelId[channelId]?.pendingByLocalId[localId];
    if (!current || current._pending || !current._error) return;
    store.resendOptimistic({channelId, localId});
    return submit(op, channelId, current);
}

function submit(op: OpController, channelId: string, item: Message) {
    const body: Message = {contents: item.contents, local_id: item.local_id};
    for (const key of ['thread_id', 'parent_message_id', 'call_id']) {
        if (typeof item[key] === 'string' && item[key]) body[key] = item[key];
    }
    if (item.reply_decision) body.reply_decision = item.reply_decision;
    return op.run({channel_id: channelId, body});
}

export function sendOptimistic(
    store: Store, op: OpController, channelId: string, me: AuthUser | null,
    contents: readonly Message[], context: {thread_id?: string; parent_message_id?: unknown; call_id?: string; reply_decision?: ReplyDecision},
) {
    const localId = randomUuid();
    const item = {
        ...context, contents, local_id: localId, message_id: localId, channel_id: channelId,
        sender: me ? {user_id: me.user_id, display_name: me.name} : null,
        sent_at: utcNow(), status: 'sending',
    };
    store.addOptimistic({channelId, item});
    return submit(op, channelId, item);
}

/** CursorPage orders messages chronologically. next_cursor points to older messages. */
export function messagePagination(page: Message) {
    const oldestCursor = typeof page.next_cursor === 'string' && page.next_cursor ? page.next_cursor : null;
    return Object.freeze({oldestCursor});
}

export function historyRequest(channel: SyncChannelMessagesData | undefined, channelId: string) {
    if (!channelId || (channel?.page && !channel.page.older)) return null;
    // Refresh the visible window after reconnect, within the server's page limit.
    const limit = Math.min(200, Math.max(50, (channel?.items.length ?? 0) + 1));
    return {channel_id: channelId, limit};
}

export async function loadInitial(store: Store, op: OpController, channelId: string): Promise<boolean> {
    const request = historyRequest(store.value.byChannelId[channelId], channelId);
    if (!request) return false;
    const pending = op.run(request);
    const id = store.value.byChannelId[channelId]?.page?.id;
    const result = await pending;
    return !!result && !!id && store.value.byChannelId[channelId]?.loadedId === id;
}

export async function loadOlder(
    store: Store, op: OpController, channelId: string, scroll: Element, updated: () => Promise<unknown>,
) {
    const channel = store.value.byChannelId[channelId];
    const before = channel?.pagination.oldestCursor;
    if (!before || channel.page) return;
    const first = scroll.querySelector<HTMLElement>('[data-id]');
    const anchor = first?.dataset.id;
    const offset = first ? first.getBoundingClientRect().top + scroll.scrollTop : 0;
    const pending = op.run({channel_id: channelId, limit: 50, before});
    const id = store.value.byChannelId[channelId]?.page?.id;
    if (!await pending || !id || store.value.byChannelId[channelId]?.loadedId !== id) return;
    await updated();
    if (!scroll.isConnected || !anchor || store.value.byChannelId[channelId]?.loadedId !== id) return;
    const element = scroll.querySelector(`[data-id="${CSS.escape(anchor)}"]`);
    if (element) scroll.scrollTop += element.getBoundingClientRect().top + scroll.scrollTop - offset;
}
