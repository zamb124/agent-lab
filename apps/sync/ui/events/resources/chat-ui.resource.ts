/**
 * UI чата Sync — UI-only state без HTTP/WS.
 *
 * Хранит локальное состояние интерфейса чата:
 *   - selectionMode / selectedMessageIds — режим выбора нескольких сообщений
 *     для пакетных действий (forward / delete);
 *   - deletingMessageIds — id сообщений, удаление которых ещё не подтверждено;
 *     пузырь остаётся на месте и показывает ожидание;
 *   - deleteErrors — текст отказа удаления по message_id;
 *   - forwardModal — { open, message } | null для модалки forward;
 *   - pinnedNavigateIndex — текущий индекс при цикле по pinned messages;
 *   - supportChatsOpen — папка поддержки в текущей компании до перезагрузки;
 *   - sidebarSearchScope — фильтр списка чатов при поиске: все каналы и личные,
 *     только групповые каналы, только личные (direct) и контакты для нового DM.
 *
 * Все мутации — через actions слайс-контроллера (`useSlice('sync/chat_ui')`).
 */

import { createSlice } from '@platform/lib/events/index.js';
import type { SyncChatUiSlice } from '../sync.types.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function eventRecord(payload: unknown): Record<string, unknown> | null {
    return isPlainRecord(payload) ? payload : null;
}

export const chatUiResource = createSlice({
    name: 'sync/chat_ui',
    extraInitial: {
        selectionMode: false,
        selectedMessageIds: Object.freeze([]),
        deletingMessageIds: Object.freeze([]),
        deleteErrors: Object.freeze({}),
        reactionPending: Object.freeze({}),
        reactionErrors: Object.freeze({}),
        forwardModal: null,
        pinnedNavigateIndex: 0,
        supportChatsOpen: false,
        inboxPosition: null,
        sidebarSearchQuery: '',
        sidebarSearchScope: 'all',
    },
    extraEvents: {
        SELECTION_TOGGLED: 'selection_toggled',
        MESSAGE_SELECTION_TOGGLED: 'message_selection_toggled',
        SELECTION_CLEARED: 'selection_cleared',
        DELETION_STARTED: 'deletion_started',
        DELETION_FINISHED: 'deletion_finished',
        DELETION_FAILED: 'deletion_failed',
        REACTION_STARTED: 'reaction_started',
        REACTION_FINISHED: 'reaction_finished',
        REACTION_FAILED: 'reaction_failed',
        FORWARD_OPENED: 'forward_opened',
        FORWARD_CLOSED: 'forward_closed',
        PINNED_INDEX_SET: 'pinned_index_set',
        SUPPORT_CHATS_TOGGLED: 'support_chats_toggled',
        INBOX_POSITION_SAVED: 'inbox_position_saved',
        SIDEBAR_SEARCH_SET: 'sidebar_search_set',
        SIDEBAR_SEARCH_SCOPE_SET: 'sidebar_search_scope_set',
    },
    actions: {
        toggleSelectionMode: 'selection_toggled',
        toggleMessageSelection: 'message_selection_toggled',
        clearSelection: 'selection_cleared',
        startDeletion: 'deletion_started',
        finishDeletion: 'deletion_finished',
        failDeletion: 'deletion_failed',
        startReaction: 'reaction_started',
        finishReaction: 'reaction_finished',
        failReaction: 'reaction_failed',
        openForward: 'forward_opened',
        closeForward: 'forward_closed',
        setPinnedIndex: 'pinned_index_set',
        toggleSupportChats: 'support_chats_toggled',
        saveInboxPosition: 'inbox_position_saved',
        setSidebarSearch: 'sidebar_search_set',
        setSidebarSearchScope: 'sidebar_search_scope_set',
    },
    extraReducer: (state: SyncChatUiSlice, event) => {
        const s = state;
        switch (event.type) {
            case 'sync/context/company_cleared': {
                return {
                    ...s,
                    selectionMode: false,
                    selectedMessageIds: Object.freeze([]),
                    deletingMessageIds: Object.freeze([]),
                    deleteErrors: Object.freeze({}),
                    reactionPending: Object.freeze({}),
                    reactionErrors: Object.freeze({}),
                    forwardModal: null,
                    pinnedNavigateIndex: 0,
                    inboxPosition: null,
                    supportChatsOpen: false,
                    sidebarSearchQuery: '',
                    sidebarSearchScope: 'all',
                };
            }
            case 'sync/chat_ui/selection_toggled': {
                const next = !s.selectionMode;
                return {
                    ...s,
                    selectionMode: next,
                    selectedMessageIds: next ? s.selectedMessageIds : Object.freeze([]),
                };
            }
            case 'sync/chat_ui/message_selection_toggled': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.messageId !== 'string' || p.messageId === '') return state;
                const cur = s.selectedMessageIds;
                const next = cur.includes(p.messageId)
                    ? cur.filter((x: unknown) => x !== p.messageId)
                    : [...cur, p.messageId];
                return { ...s, selectedMessageIds: Object.freeze(next) };
            }
            case 'sync/chat_ui/selection_cleared':
                return { ...s, selectionMode: false, selectedMessageIds: Object.freeze([]) };
            case 'sync/chat_ui/deletion_started': {
                const p = eventRecord(event.payload);
                if (p === null || !Array.isArray(p.messageIds) || p.messageIds.length === 0) return state;
                const cur = s.deletingMessageIds;
                const seen = new Set(cur);
                const merged = [...cur];
                for (const id of p.messageIds) {
                    if (typeof id === 'string' && id !== '' && !seen.has(id)) {
                        merged.push(id);
                    }
                }
                const deleteErrors = { ...s.deleteErrors };
                for (const id of p.messageIds) {
                    if (typeof id === 'string') {
                        delete deleteErrors[id];
                    }
                }
                return {
                    ...s,
                    deletingMessageIds: Object.freeze(merged),
                    deleteErrors: Object.freeze(deleteErrors),
                };
            }
            case 'sync/chat_ui/deletion_finished': {
                const p = eventRecord(event.payload);
                if (p === null || !Array.isArray(p.messageIds) || p.messageIds.length === 0) return state;
                const remove = new Set(p.messageIds);
                return {
                    ...s,
                    deletingMessageIds: Object.freeze(s.deletingMessageIds.filter((x: unknown) => !remove.has(x))),
                };
            }
            case 'sync/chat_ui/deletion_failed': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.messageId !== 'string' || p.messageId === '') return state;
                if (typeof p.message !== 'string' || p.message === '') {
                    throw new Error('sync/chat_ui: delete failure message required');
                }
                return {
                    ...s,
                    deletingMessageIds: Object.freeze(s.deletingMessageIds.filter((x: unknown) => x !== p.messageId)),
                    deleteErrors: Object.freeze({ ...s.deleteErrors, [p.messageId]: p.message }),
                };
            }
            case 'sync/chat_ui/reaction_started': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.messageId !== 'string' || p.messageId === '') return state;
                if (typeof p.emoji !== 'string' || p.emoji === '') return state;
                const reactionErrors = { ...s.reactionErrors };
                delete reactionErrors[p.messageId];
                return {
                    ...s,
                    reactionPending: Object.freeze({ ...s.reactionPending, [p.messageId]: p.emoji }),
                    reactionErrors: Object.freeze(reactionErrors),
                };
            }
            case 'sync/chat_ui/reaction_finished': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.messageId !== 'string' || p.messageId === '') return state;
                const reactionPending = { ...s.reactionPending };
                delete reactionPending[p.messageId];
                return { ...s, reactionPending: Object.freeze(reactionPending) };
            }
            case 'sync/chat_ui/reaction_failed': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.messageId !== 'string' || p.messageId === '') return state;
                if (typeof p.message !== 'string' || p.message === '') {
                    throw new Error('sync/chat_ui: reaction failure message required');
                }
                const reactionPending = { ...s.reactionPending };
                delete reactionPending[p.messageId];
                return {
                    ...s,
                    reactionPending: Object.freeze(reactionPending),
                    reactionErrors: Object.freeze({ ...s.reactionErrors, [p.messageId]: p.message }),
                };
            }
            case 'sync/chat_ui/forward_opened': {
                const p = eventRecord(event.payload);
                if (p === null || p.message == null) return state;
                return { ...s, forwardModal: Object.freeze({ open: true, message: p.message }) };
            }
            case 'sync/chat_ui/forward_closed':
                return { ...s, forwardModal: null };
            case 'sync/chat_ui/pinned_index_set': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.index !== 'number') return state;
                return { ...s, pinnedNavigateIndex: p.index };
            }
            case 'sync/chat_ui/support_chats_toggled':
                return { ...s, supportChatsOpen: !s.supportChatsOpen };
            case 'sync/chat_ui/inbox_position_saved': {
                const p = eventRecord(event.payload);
                if (p === null) return {...s, inboxPosition: null};
                const {userId, filter, offset, query, index, message} = p;
                if (typeof userId !== 'string' || typeof message !== 'string' || typeof filter !== 'string'
                    || typeof query !== 'string' || typeof offset !== 'number' || typeof index !== 'number'
                    || !Number.isSafeInteger(offset) || offset < 0 || !Number.isSafeInteger(index) || index < 0) return s;
                return {...s, inboxPosition: {userId, filter, offset, query, index, message}};
            }
            case 'sync/chat_ui/sidebar_search_set': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.query !== 'string') return state;
                return { ...s, sidebarSearchQuery: p.query };
            }
            case 'sync/chat_ui/sidebar_search_scope_set': {
                const p = eventRecord(event.payload);
                if (p === null || typeof p.scope !== 'string') return state;
                if (p.scope !== 'all' && p.scope !== 'groups' && p.scope !== 'direct') return state;
                return { ...s, sidebarSearchScope: p.scope };
            }
            default:
                return state;
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/chat_ui': typeof chatUiResource;
    }
}
